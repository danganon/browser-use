"""iOS action watchdog - translates user action events to WDA calls."""

import asyncio
import inspect
import logging
from typing import TYPE_CHECKING, Any, ClassVar

from bubus import BaseEvent
from pydantic import PrivateAttr

from browser_use.browser.events import (
	ClickCoordinateEvent,
	ClickElementEvent,
	GoBackEvent,
	GoForwardEvent,
	NavigateToUrlEvent,
	RefreshEvent,
	ScrollEvent,
	SendKeysEvent,
	TypeTextEvent,
)
from browser_use.browser.watchdog_base import BaseWatchdog
from browser_use.ios.events import (
	IOSLaunchAppEvent,
	IOSLongPressEvent,
	IOSPressButtonEvent,
	IOSSwipeEvent,
	IOSTerminateAppEvent,
)

if TYPE_CHECKING:
	from browser_use.ios.wda_client import WDAClient


# WaitEvent is not in browser events by default; define a fallback
try:
	from browser_use.browser.events import WaitEvent
except ImportError:
	WaitEvent = None  # type: ignore[misc, assignment]


# Default safe zone: tap coordinates are clamped to avoid the bottom tab bar
# and the top status bar.  Values are in points (logical pixels).
_DEFAULT_SAFE_TOP = 44  # below the status bar
_DEFAULT_SAFE_BOTTOM_MARGIN = 83  # height of standard iOS tab bar

# Maximum retries for a single action before fail-fast
_MAX_ACTION_RETRIES = 2


class IOSActionError(RuntimeError):
	"""Raised when an iOS action fails after retries with a reason code."""

	def __init__(self, reason: str, action: str, details: str = ''):
		self.reason = reason
		self.action = action
		self.details = details
		super().__init__(f'{action} failed: {reason}' + (f' ({details})' if details else ''))


class IOSActionWatchdog(BaseWatchdog):
	"""Handles all user action events by translating them to WDA calls.

	Stabilization features:
	  - Tab-bar safe zone: taps are clamped away from the bottom tab bar
	    and top status bar to prevent accidental navigation.
	  - Post-action verification: after tap/type the watchdog re-fetches
	    the active app bundle-id to confirm the expected app is still in
	    the foreground.  If the app changed, a warning is logged.
	  - Retry cap: WDA HTTP errors are retried up to _MAX_ACTION_RETRIES
	    times.  On exhaustion an IOSActionError with a reason code is raised.
	"""

	LISTENS_TO: ClassVar[list[type[BaseEvent[Any]]]] = [
		ClickElementEvent,
		ClickCoordinateEvent,
		TypeTextEvent,
		ScrollEvent,
		SendKeysEvent,
		GoBackEvent,
		GoForwardEvent,
		RefreshEvent,
		NavigateToUrlEvent,
		IOSSwipeEvent,
		IOSLongPressEvent,
		IOSLaunchAppEvent,
		IOSTerminateAppEvent,
		IOSPressButtonEvent,
	]
	EMITS: ClassVar[list[type[BaseEvent[Any]]]] = []

	_wda_client: 'WDAClient | None' = PrivateAttr(default=None)
	_wait_between_actions: float = PrivateAttr(default=0.5)
	_expected_bundle_id: str | None = PrivateAttr(default=None)
	_safe_top: float = PrivateAttr(default=_DEFAULT_SAFE_TOP)
	_safe_bottom_margin: float = PrivateAttr(default=_DEFAULT_SAFE_BOTTOM_MARGIN)

	def set_wda_client(self, client: 'WDAClient', wait_between_actions: float = 0.5) -> None:
		self._wda_client = client
		self._wait_between_actions = wait_between_actions

	def set_expected_bundle_id(self, bundle_id: str | None) -> None:
		"""Set expected foreground app for post-action verification."""
		self._expected_bundle_id = bundle_id

	def set_safe_zone(self, top: float = _DEFAULT_SAFE_TOP, bottom_margin: float = _DEFAULT_SAFE_BOTTOM_MARGIN) -> None:
		"""Override the tap safe zone (in points)."""
		self._safe_top = top
		self._safe_bottom_margin = bottom_margin

	def _get_wda(self) -> 'WDAClient':
		if not self._wda_client:
			raise RuntimeError('WDA client not set on IOSActionWatchdog')
		return self._wda_client

	def attach_to_session(self) -> None:
		"""Override to include iOS event classes that BaseWatchdog can't discover."""
		from browser_use.browser import events as browser_events
		from browser_use.ios import events as ios_events

		# Build combined event class registry (browser + iOS events)
		event_classes: dict[str, type[BaseEvent]] = {}
		for mod in (browser_events, ios_events):
			for name in dir(mod):
				obj = getattr(mod, name)
				if inspect.isclass(obj) and issubclass(obj, BaseEvent) and obj is not BaseEvent:
					event_classes[name] = obj

		# Discover and register handlers
		registered_events: set[type[BaseEvent]] = set()
		for method_name in dir(self):
			if method_name.startswith('on_') and callable(getattr(self, method_name)):
				event_name = method_name[3:]
				if event_name in event_classes:
					event_class = event_classes[event_name]
					handler = getattr(self, method_name)
					self.attach_handler_to_session(self.browser_session, event_class, handler)
					registered_events.add(event_class)

		if self.LISTENS_TO:
			missing = set(self.LISTENS_TO) - registered_events
			if missing:
				self.logger.warning(
					f'[{self.__class__.__name__}] Missing handlers for: {[e.__name__ for e in missing]}'
				)

	# ── helpers ────────────────────────────────────────────────

	async def _post_action_wait(self) -> None:
		"""Wait after an action to let the UI settle."""
		if self._wait_between_actions > 0:
			await asyncio.sleep(self._wait_between_actions)

	async def _clamp_tap_coords(self, x: float, y: float) -> tuple[float, float]:
		"""Clamp tap coordinates into the safe zone (avoid tab bar / status bar)."""
		wda = self._get_wda()
		win = await wda.window_size()
		screen_h = win['height']
		screen_w = win['width']
		x = max(0.0, min(x, float(screen_w)))
		y = max(self._safe_top, min(y, float(screen_h) - self._safe_bottom_margin))
		return x, y

	async def _verify_foreground_app(self, action_name: str) -> None:
		"""Check that the expected app is still in the foreground after an action."""
		if not self._expected_bundle_id:
			return
		try:
			wda = self._get_wda()
			info = await wda.get_active_app_info()
			current = info.get('bundleId', '')
			if current and current != self._expected_bundle_id:
				self.logger.warning(
					f'App context changed after {action_name}: '
					f'expected {self._expected_bundle_id}, got {current}'
				)
		except Exception as exc:
			self.logger.debug(f'Foreground app check failed: {exc}')

	async def _retry_action(self, action_name: str, coro_factory, *args: Any, **kwargs: Any) -> Any:
		"""Execute an async action with retry + fail-fast on exhaustion."""
		last_exc: Exception | None = None
		for attempt in range(_MAX_ACTION_RETRIES + 1):
			try:
				return await coro_factory(*args, **kwargs)
			except Exception as exc:
				last_exc = exc
				if attempt < _MAX_ACTION_RETRIES:
					self.logger.warning(f'{action_name} attempt {attempt + 1} failed: {exc}, retrying...')
					await asyncio.sleep(0.3)
				else:
					raise IOSActionError(
						reason='max_retries_exceeded',
						action=action_name,
						details=str(last_exc),
					) from last_exc

	# ── event handlers ────────────────────────────────────────

	async def on_ClickElementEvent(self, event: ClickElementEvent) -> dict | None:
		"""Tap element by using its absolute position coordinates."""
		wda = self._get_wda()
		node = event.node
		if node.absolute_position:
			cx = node.absolute_position.x + node.absolute_position.width / 2
			cy = node.absolute_position.y + node.absolute_position.height / 2
			cx, cy = await self._clamp_tap_coords(cx, cy)
			await self._retry_action('click_element', wda.tap, cx, cy)
		else:
			self.logger.warning(f'Element has no position, cannot tap: {node.node_name}')
		await self._post_action_wait()
		await self._verify_foreground_app('click_element')
		return None

	async def on_ClickCoordinateEvent(self, event: ClickCoordinateEvent) -> dict:
		"""Tap at specific coordinates."""
		wda = self._get_wda()
		x, y = await self._clamp_tap_coords(event.coordinate_x, event.coordinate_y)
		await self._retry_action('click_coordinate', wda.tap, x, y)
		await self._post_action_wait()
		await self._verify_foreground_app('click_coordinate')
		return {}

	async def on_TypeTextEvent(self, event: TypeTextEvent) -> dict | None:
		"""Tap element to focus, then type via WDA."""
		wda = self._get_wda()
		node = event.node

		# 1. Tap to focus the element
		if node.absolute_position:
			cx = node.absolute_position.x + node.absolute_position.width / 2
			cy = node.absolute_position.y + node.absolute_position.height / 2
			cx, cy = await self._clamp_tap_coords(cx, cy)
			await self._retry_action('type_text_focus', wda.tap, cx, cy)
			await asyncio.sleep(0.3)  # Brief wait for keyboard to appear

		# 2. Clear if requested
		if event.clear:
			# Select all and delete
			await wda.send_keys('\ue009a')  # Ctrl+A equivalent
			await asyncio.sleep(0.1)
			await wda.send_keys('\ue017')  # Delete key
			await asyncio.sleep(0.1)

		# 3. Type the text
		await self._retry_action('type_text_keys', wda.send_keys, event.text)
		await self._post_action_wait()
		await self._verify_foreground_app('type_text')
		return None

	async def on_ScrollEvent(self, event: ScrollEvent) -> None:
		"""Swipe gesture to scroll."""
		wda = self._get_wda()
		win_size = await wda.window_size()
		w = win_size['width']
		h = win_size['height']

		# Start from center of screen
		center_x = w / 2
		center_y = h / 2

		# Calculate swipe direction (swipe opposite to scroll direction)
		scroll_distance = min(event.amount, h // 2)
		if event.direction == 'down':
			await self._retry_action('scroll_down', wda.swipe, center_x, center_y + scroll_distance // 2, center_x, center_y - scroll_distance // 2)
		elif event.direction == 'up':
			await self._retry_action('scroll_up', wda.swipe, center_x, center_y - scroll_distance // 2, center_x, center_y + scroll_distance // 2)
		elif event.direction == 'right':
			await self._retry_action('scroll_right', wda.swipe, center_x + scroll_distance // 2, center_y, center_x - scroll_distance // 2, center_y)
		elif event.direction == 'left':
			await self._retry_action('scroll_left', wda.swipe, center_x - scroll_distance // 2, center_y, center_x + scroll_distance // 2, center_y)

		await self._post_action_wait()

	async def on_NavigateToUrlEvent(self, event: NavigateToUrlEvent) -> None:
		"""Open URL in Safari via WDA."""
		wda = self._get_wda()
		await self._retry_action('navigate_to_url', wda.go_to_url, event.url)
		await self._post_action_wait()

	async def on_GoBackEvent(self, event: GoBackEvent) -> None:
		"""Swipe from left edge to go back (iOS gesture)."""
		wda = self._get_wda()
		win_size = await wda.window_size()
		h = win_size['height']
		# Swipe from left edge to center
		await self._retry_action('go_back', wda.swipe, 5, h / 2, win_size['width'] / 2, h / 2, 0.3)
		await self._post_action_wait()

	async def on_GoForwardEvent(self, event: GoForwardEvent) -> None:
		"""Swipe from right edge to go forward (iOS gesture)."""
		wda = self._get_wda()
		win_size = await wda.window_size()
		w = win_size['width']
		h = win_size['height']
		await self._retry_action('go_forward', wda.swipe, w - 5, h / 2, w / 2, h / 2, 0.3)
		await self._post_action_wait()

	async def on_RefreshEvent(self, event: RefreshEvent) -> None:
		"""Pull down to refresh (iOS gesture)."""
		wda = self._get_wda()
		win_size = await wda.window_size()
		w = win_size['width']
		# Pull down from top
		await self._retry_action('refresh', wda.swipe, w / 2, 100, w / 2, 400, 0.5)
		await self._post_action_wait()

	async def on_SendKeysEvent(self, event: SendKeysEvent) -> None:
		"""Send keyboard keys via WDA."""
		wda = self._get_wda()
		await self._retry_action('send_keys', wda.send_keys, event.keys)
		await self._post_action_wait()

	# iOS-specific handlers

	async def on_IOSSwipeEvent(self, event: IOSSwipeEvent) -> None:
		"""Custom swipe gesture."""
		wda = self._get_wda()
		await self._retry_action('ios_swipe', wda.swipe, event.start_x, event.start_y, event.end_x, event.end_y, event.duration)
		await self._post_action_wait()

	async def on_IOSLongPressEvent(self, event: IOSLongPressEvent) -> dict | None:
		"""Long press at coordinates."""
		wda = self._get_wda()
		await self._retry_action('ios_long_press', wda.long_press, event.coordinate_x, event.coordinate_y, event.duration)
		await self._post_action_wait()
		return None

	async def on_IOSLaunchAppEvent(self, event: IOSLaunchAppEvent) -> None:
		"""Launch an app."""
		wda = self._get_wda()
		await self._retry_action('ios_launch_app', wda.launch_app, event.bundle_id)
		self._expected_bundle_id = event.bundle_id
		await self._post_action_wait()

	async def on_IOSTerminateAppEvent(self, event: IOSTerminateAppEvent) -> None:
		"""Terminate an app."""
		wda = self._get_wda()
		await self._retry_action('ios_terminate_app', wda.terminate_app, event.bundle_id)
		await self._post_action_wait()

	async def on_IOSPressButtonEvent(self, event: IOSPressButtonEvent) -> None:
		"""Press a hardware button."""
		wda = self._get_wda()
		await self._retry_action('ios_press_button', wda.press_button, event.button)
		await self._post_action_wait()
