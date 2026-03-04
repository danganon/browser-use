"""iOS screenshot watchdog - captures screenshots via WDA."""

import base64
from typing import TYPE_CHECKING, Any, ClassVar

from bubus import BaseEvent
from pydantic import PrivateAttr

from browser_use.browser.events import ScreenshotEvent
from browser_use.browser.watchdog_base import BaseWatchdog

if TYPE_CHECKING:
	from browser_use.ios.wda_client import WDAClient


class IOSScreenshotWatchdog(BaseWatchdog):
	"""Handles screenshot requests by capturing via WDA."""

	LISTENS_TO: ClassVar[list[type[BaseEvent[Any]]]] = [ScreenshotEvent]
	EMITS: ClassVar[list[type[BaseEvent[Any]]]] = []

	_wda_client: 'WDAClient | None' = PrivateAttr(default=None)

	def set_wda_client(self, client: 'WDAClient') -> None:
		self._wda_client = client

	async def on_ScreenshotEvent(self, event: ScreenshotEvent) -> str:
		"""Capture screenshot via WDA, return base64 PNG."""
		if not self._wda_client:
			raise RuntimeError('WDA client not set on IOSScreenshotWatchdog')
		png_bytes = await self._wda_client.screenshot()
		return base64.b64encode(png_bytes).decode()
