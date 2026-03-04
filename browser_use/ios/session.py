"""iOS device session via WebDriverAgent."""

import asyncio
import base64
import logging
from typing import Any, cast

from bubus import EventBus
from pydantic import Field, PrivateAttr

from browser_use.browser.events import BrowserStateRequestEvent, ScreenshotEvent
from browser_use.browser.profile import BrowserProfile
from browser_use.browser.session import BrowserSession
from browser_use.browser.views import BrowserStateSummary
from browser_use.dom.views import EnhancedDOMTreeNode
from browser_use.ios.profile import IOSProfile
from browser_use.ios.wda_client import WDAClient


class IOSSession(BrowserSession):
	"""iOS device session via WebDriverAgent.

	Subclasses BrowserSession for type compatibility with Agent,
	but routes everything through WDA instead of CDP.
	"""

	# Override model_config to allow extra fields for ios_profile
	model_config = BrowserSession.model_config.copy()
	model_config['extra'] = 'allow'

	# iOS-specific config
	ios_profile: IOSProfile = Field(default_factory=IOSProfile)

	# WDA client (replaces CDP)
	_wda_client: WDAClient | None = PrivateAttr(default=None)
	_wda_session_id: str | None = PrivateAttr(default=None)
	_is_connected: bool = PrivateAttr(default=False)

	# iOS watchdog refs
	_ios_action_watchdog: Any = PrivateAttr(default=None)
	_ios_screenshot_watchdog: Any = PrivateAttr(default=None)
	_ios_state_watchdog: Any = PrivateAttr(default=None)

	def __init__(self, ios_profile: IOSProfile | None = None, **kwargs: Any) -> None:
		"""Initialize IOSSession with iOS profile."""
		# Provide minimal BrowserProfile defaults so parent doesn't fail
		if 'browser_profile' not in kwargs:
			kwargs['browser_profile'] = BrowserProfile()
		# Set cdp_url to avoid local browser launch logic
		if 'cdp_url' not in kwargs and kwargs.get('browser_profile') is not None:
			kwargs.setdefault('cdp_url', 'ios://wda')

		# Call grandparent (BaseModel) init directly to avoid BrowserSession's
		# complex __init__ that tries to merge profile params
		from pydantic import BaseModel
		from uuid_extensions import uuid7str

		profile = ios_profile or IOSProfile()

		# Build a minimal BrowserProfile
		bp = kwargs.get('browser_profile', BrowserProfile())

		BaseModel.__init__(
			self,
			id=kwargs.get('id', str(uuid7str())),
			browser_profile=bp,
			ios_profile=profile,
		)

	def model_post_init(self, __context: Any) -> None:
		"""Skip BrowserSession's CDP event registration, set up iOS handlers."""
		# Initialize locks that BrowserSession expects
		self._connection_lock = asyncio.Lock()
		self._reconnect_event = asyncio.Event()
		self._reconnect_event.set()

		# Set a synthetic target ID for iOS
		self.agent_focus_target_id = 'ios-main'

	# Properties for Agent compatibility

	@property
	def is_cdp_connected(self) -> bool:
		"""WDA connection state (used by circuit breaker in BaseWatchdog)."""
		return self._is_connected

	@property
	def is_reconnecting(self) -> bool:
		return False

	@property
	def cdp_url(self) -> str | None:
		return self.ios_profile.wda_url

	@property
	def is_local(self) -> bool:
		return False

	@property
	def cloud_browser(self) -> bool:
		return False

	@property
	def demo_mode(self) -> None:
		return None

	@property
	def logger(self) -> Any:
		return logging.getLogger(f'browser_use.ios.{self.id[-4:]}')

	@property
	def downloaded_files(self) -> list[str]:
		return []

	# Lifecycle

	async def start(self) -> None:
		"""Connect to WDA, create session, launch app if bundle_id specified."""
		self.logger.info(f'Connecting to WDA at {self.ios_profile.wda_url}...')

		self._wda_client = WDAClient(self.ios_profile.wda_url)

		# Check WDA status
		status = await self._wda_client.status()
		self.logger.info(f'WDA status: {status.get("value", {}).get("state", "unknown")}')

		# Create WDA session
		capabilities: dict[str, Any] = {}
		if self.ios_profile.bundle_id:
			capabilities['bundleId'] = self.ios_profile.bundle_id
		if self.ios_profile.device_udid:
			capabilities['udid'] = self.ios_profile.device_udid

		self._wda_session_id = await self._wda_client.create_session(capabilities)
		self._is_connected = True

		# Attach iOS watchdogs
		await self._attach_ios_watchdogs()

		# Launch app if specified
		if self.ios_profile.bundle_id:
			await self._wda_client.launch_app(self.ios_profile.bundle_id)

		self.logger.info('iOS session started successfully')

	async def stop(self) -> None:
		"""Delete WDA session, close client."""
		self._is_connected = False
		if self._wda_client:
			await self._wda_client.delete_session()
			await self._wda_client.close()
			self._wda_client = None
		self._wda_session_id = None
		self.logger.info('iOS session stopped')

	async def kill(self) -> None:
		"""Kill is the same as stop for iOS."""
		await self.stop()

	# State

	async def get_browser_state_summary(
		self,
		include_screenshot: bool = True,
		cached: bool = False,
		include_recent_events: bool = False,
	) -> BrowserStateSummary:
		"""Dispatch BrowserStateRequestEvent → IOSStateWatchdog handles it."""
		if cached and self._cached_browser_state_summary is not None:
			return self._cached_browser_state_summary

		event = cast(
			BrowserStateRequestEvent,
			self.event_bus.dispatch(
				BrowserStateRequestEvent(
					include_dom=True,
					include_screenshot=include_screenshot,
					include_recent_events=include_recent_events,
				)
			),
		)

		result = await event.event_result(raise_if_none=True, raise_if_any=True)
		assert result is not None and result.dom_state is not None
		self._cached_browser_state_summary = result
		return result

	def get_element_by_index(self, index: int) -> EnhancedDOMTreeNode | None:
		"""Get element from cached selector map by index."""
		return self._cached_selector_map.get(index)

	async def get_current_page_url(self) -> str:
		"""Return bundle ID or Safari URL."""
		if self._wda_client and self._is_connected:
			try:
				app_info = await self._wda_client.get_active_app_info()
				return app_info.get('bundleId', 'unknown://app')
			except Exception:
				pass
		return 'unknown://app'

	async def get_current_page_title(self) -> str:
		"""Return active app name."""
		if self._wda_client and self._is_connected:
			try:
				app_info = await self._wda_client.get_active_app_info()
				return app_info.get('name', 'iOS App')
			except Exception:
				pass
		return 'iOS App'

	async def take_screenshot(self, full_page: bool = False) -> str:
		"""Dispatch ScreenshotEvent and return base64 PNG."""
		event = cast(
			ScreenshotEvent,
			self.event_bus.dispatch(ScreenshotEvent(full_page=full_page)),
		)
		result = await event.event_result(raise_if_none=True, raise_if_any=True)
		return result

	async def cookies(self) -> list:
		"""Not applicable for native apps."""
		return []

	async def get_tabs(self) -> list:
		"""iOS has no tabs concept - return single entry."""
		from browser_use.browser.views import TabInfo

		url = await self.get_current_page_url()
		title = await self.get_current_page_title()
		return [TabInfo(url=url, title=title, target_id=self.agent_focus_target_id or 'ios-main')]

	async def get_state_as_text(self) -> str:
		"""Get the browser state as text."""
		state = await self.get_browser_state_summary()
		assert state.dom_state is not None
		return state.dom_state.llm_representation()

	# Watchdog setup

	async def _attach_ios_watchdogs(self) -> None:
		"""Attach iOS-specific watchdogs to the event bus."""
		from browser_use.ios.watchdogs.action_watchdog import IOSActionWatchdog
		from browser_use.ios.watchdogs.screenshot_watchdog import IOSScreenshotWatchdog
		from browser_use.ios.watchdogs.state_watchdog import IOSStateWatchdog

		assert self._wda_client is not None

		# Screenshot watchdog
		self._ios_screenshot_watchdog = IOSScreenshotWatchdog(
			event_bus=self.event_bus,
			browser_session=self,
		)
		self._ios_screenshot_watchdog.set_wda_client(self._wda_client)
		self._ios_screenshot_watchdog.attach_to_session()

		# State watchdog
		self._ios_state_watchdog = IOSStateWatchdog(
			event_bus=self.event_bus,
			browser_session=self,
		)
		self._ios_state_watchdog.set_wda_client(self._wda_client)
		self._ios_state_watchdog.attach_to_session()

		# Action watchdog
		self._ios_action_watchdog = IOSActionWatchdog(
			event_bus=self.event_bus,
			browser_session=self,
		)
		self._ios_action_watchdog.set_wda_client(
			self._wda_client,
			wait_between_actions=self.ios_profile.wait_between_actions,
		)
		# Enable post-action verification if a bundle_id is configured
		if self.ios_profile.bundle_id:
			self._ios_action_watchdog.set_expected_bundle_id(self.ios_profile.bundle_id)
		self._ios_action_watchdog.attach_to_session()

		self._watchdogs_attached = True
		self.logger.info('iOS watchdogs attached')

	# Override methods that don't apply to iOS

	async def attach_all_watchdogs(self) -> None:
		"""No-op for iOS - watchdogs are attached in start()."""
		if not self._watchdogs_attached:
			await self._attach_ios_watchdogs()

	async def reset(self) -> None:
		"""Reset cached state."""
		self._cached_browser_state_summary = None
		self._cached_selector_map = {}
