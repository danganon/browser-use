"""iOS action watchdog - translates user action events to WDA calls."""

import asyncio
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


class IOSActionWatchdog(BaseWatchdog):
	"""Handles all user action events by translating them to WDA calls."""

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

	def set_wda_client(self, client: 'WDAClient', wait_between_actions: float = 0.5) -> None:
		self._wda_client = client
		self._wait_between_actions = wait_between_actions

	def _get_wda(self) -> 'WDAClient':
		if not self._wda_client:
			raise RuntimeError('WDA client not set on IOSActionWatchdog')
		return self._wda_client

	async def _post_action_wait(self) -> None:
		"""Wait after an action to let the UI settle."""
		if self._wait_between_actions > 0:
			await asyncio.sleep(self._wait_between_actions)

	async def on_ClickElementEvent(self, event: ClickElementEvent) -> dict | None:
		"""Tap element by using its absolute position coordinates."""
		wda = self._get_wda()
		node = event.node
		if node.absolute_position:
			cx = node.absolute_position.x + node.absolute_position.width / 2
			cy = node.absolute_position.y + node.absolute_position.height / 2
			await wda.tap(cx, cy)
		else:
			self.logger.warning(f'Element has no position, cannot tap: {node.node_name}')
		await self._post_action_wait()
		return None

	async def on_ClickCoordinateEvent(self, event: ClickCoordinateEvent) -> dict:
		"""Tap at specific coordinates."""
		wda = self._get_wda()
		await wda.tap(event.coordinate_x, event.coordinate_y)
		await self._post_action_wait()
		return {}

	async def on_TypeTextEvent(self, event: TypeTextEvent) -> dict | None:
		"""Tap element to focus, then type via WDA."""
		wda = self._get_wda()
		node = event.node

		# 1. Tap to focus the element
		if node.absolute_position:
			cx = node.absolute_position.x + node.absolute_position.width / 2
			cy = node.absolute_position.y + node.absolute_position.height / 2
			await wda.tap(cx, cy)
			await asyncio.sleep(0.3)  # Brief wait for keyboard to appear

		# 2. Clear if requested
		if event.clear:
			# Select all and delete
			await wda.send_keys('\ue009a')  # Ctrl+A equivalent
			await asyncio.sleep(0.1)
			await wda.send_keys('\ue017')  # Delete key
			await asyncio.sleep(0.1)

		# 3. Type the text
		await wda.send_keys(event.text)
		await self._post_action_wait()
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
			await wda.swipe(center_x, center_y + scroll_distance // 2, center_x, center_y - scroll_distance // 2)
		elif event.direction == 'up':
			await wda.swipe(center_x, center_y - scroll_distance // 2, center_x, center_y + scroll_distance // 2)
		elif event.direction == 'right':
			await wda.swipe(center_x + scroll_distance // 2, center_y, center_x - scroll_distance // 2, center_y)
		elif event.direction == 'left':
			await wda.swipe(center_x - scroll_distance // 2, center_y, center_x + scroll_distance // 2, center_y)

		await self._post_action_wait()

	async def on_NavigateToUrlEvent(self, event: NavigateToUrlEvent) -> None:
		"""Open URL in Safari via WDA."""
		wda = self._get_wda()
		await wda.go_to_url(event.url)
		await self._post_action_wait()

	async def on_GoBackEvent(self, event: GoBackEvent) -> None:
		"""Swipe from left edge to go back (iOS gesture)."""
		wda = self._get_wda()
		win_size = await wda.window_size()
		h = win_size['height']
		# Swipe from left edge to center
		await wda.swipe(5, h / 2, win_size['width'] / 2, h / 2, duration=0.3)
		await self._post_action_wait()

	async def on_GoForwardEvent(self, event: GoForwardEvent) -> None:
		"""Swipe from right edge to go forward (iOS gesture)."""
		wda = self._get_wda()
		win_size = await wda.window_size()
		w = win_size['width']
		h = win_size['height']
		await wda.swipe(w - 5, h / 2, w / 2, h / 2, duration=0.3)
		await self._post_action_wait()

	async def on_RefreshEvent(self, event: RefreshEvent) -> None:
		"""Pull down to refresh (iOS gesture)."""
		wda = self._get_wda()
		win_size = await wda.window_size()
		w = win_size['width']
		# Pull down from top
		await wda.swipe(w / 2, 100, w / 2, 400, duration=0.5)
		await self._post_action_wait()

	async def on_SendKeysEvent(self, event: SendKeysEvent) -> None:
		"""Send keyboard keys via WDA."""
		wda = self._get_wda()
		await wda.send_keys(event.keys)
		await self._post_action_wait()

	# iOS-specific handlers

	async def on_IOSSwipeEvent(self, event: IOSSwipeEvent) -> None:
		"""Custom swipe gesture."""
		wda = self._get_wda()
		await wda.swipe(event.start_x, event.start_y, event.end_x, event.end_y, event.duration)
		await self._post_action_wait()

	async def on_IOSLongPressEvent(self, event: IOSLongPressEvent) -> dict | None:
		"""Long press at coordinates."""
		wda = self._get_wda()
		await wda.long_press(event.coordinate_x, event.coordinate_y, event.duration)
		await self._post_action_wait()
		return None

	async def on_IOSLaunchAppEvent(self, event: IOSLaunchAppEvent) -> None:
		"""Launch an app."""
		wda = self._get_wda()
		await wda.launch_app(event.bundle_id)
		await self._post_action_wait()

	async def on_IOSTerminateAppEvent(self, event: IOSTerminateAppEvent) -> None:
		"""Terminate an app."""
		wda = self._get_wda()
		await wda.terminate_app(event.bundle_id)
		await self._post_action_wait()

	async def on_IOSPressButtonEvent(self, event: IOSPressButtonEvent) -> None:
		"""Press a hardware button."""
		wda = self._get_wda()
		await wda.press_button(event.button)
		await self._post_action_wait()
