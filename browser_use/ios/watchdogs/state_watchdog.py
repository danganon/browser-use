"""iOS state watchdog - builds BrowserStateSummary from WDA data."""

import base64
from typing import TYPE_CHECKING, Any, ClassVar

from bubus import BaseEvent
from pydantic import PrivateAttr

from browser_use.browser.events import BrowserStateRequestEvent
from browser_use.browser.views import BrowserStateSummary, PageInfo, TabInfo
from browser_use.browser.watchdog_base import BaseWatchdog
from browser_use.dom.views import EnhancedDOMTreeNode, SerializedDOMState
from browser_use.ios.accessibility_tree import build_dom_tree, build_simplified_tree, parse_ios_source_xml

if TYPE_CHECKING:
	from browser_use.ios.wda_client import WDAClient


class IOSStateWatchdog(BaseWatchdog):
	"""Builds the full BrowserStateSummary from WDA data."""

	LISTENS_TO: ClassVar[list[type[BaseEvent[Any]]]] = [BrowserStateRequestEvent]
	EMITS: ClassVar[list[type[BaseEvent[Any]]]] = []

	_wda_client: 'WDAClient | None' = PrivateAttr(default=None)
	_selector_map: dict[int, EnhancedDOMTreeNode] | None = PrivateAttr(default=None)
	_current_dom_state: SerializedDOMState | None = PrivateAttr(default=None)

	def set_wda_client(self, client: 'WDAClient') -> None:
		self._wda_client = client

	@property
	def selector_map(self) -> dict[int, EnhancedDOMTreeNode] | None:
		return self._selector_map

	async def on_BrowserStateRequestEvent(self, event: BrowserStateRequestEvent) -> BrowserStateSummary:
		"""Build complete browser state from WDA data."""
		if not self._wda_client:
			raise RuntimeError('WDA client not set on IOSStateWatchdog')

		wda = self._wda_client

		# 1. Get UI hierarchy
		xml_source = await wda.source()
		root_element = parse_ios_source_xml(xml_source)
		dom_root, selector_map = build_dom_tree(root_element)
		self._selector_map = selector_map

		# Update cached selector map on browser session
		self.browser_session._cached_selector_map = selector_map

		# 2. Build SerializedDOMState
		simplified_root = build_simplified_tree(dom_root, selector_map)
		dom_state = SerializedDOMState(
			_root=simplified_root,
			selector_map=selector_map,
		)
		self._current_dom_state = dom_state

		# 3. Screenshot
		screenshot_b64 = None
		if event.include_screenshot:
			png_bytes = await wda.screenshot()
			screenshot_b64 = base64.b64encode(png_bytes).decode()

		# 4. Window/page info
		win_size = await wda.window_size()
		page_info = PageInfo(
			viewport_width=win_size['width'],
			viewport_height=win_size['height'],
			page_width=win_size['width'],
			page_height=win_size['height'],
			scroll_x=0,
			scroll_y=0,
			pixels_above=0,
			pixels_below=0,
			pixels_left=0,
			pixels_right=0,
		)

		# 5. App info
		app_info = await wda.get_active_app_info()
		url = app_info.get('bundleId', 'unknown://app')
		title = app_info.get('name', 'iOS App')

		# 6. Build TabInfo (single "tab" = the active app)
		target_id = self.browser_session.agent_focus_target_id or 'ios-main'
		tabs = [TabInfo(url=url, title=title, target_id=target_id)]

		return BrowserStateSummary(
			dom_state=dom_state,
			url=url,
			title=title,
			tabs=tabs,
			screenshot=screenshot_b64,
			page_info=page_info,
		)
