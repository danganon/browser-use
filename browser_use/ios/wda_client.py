"""Async HTTP client for WebDriverAgent (WDA) on iOS devices."""

import logging

import aiohttp

logger = logging.getLogger(__name__)


class WDAError(Exception):
	"""Error from WDA HTTP API."""

	def __init__(self, message: str, status: int | None = None, response: dict | None = None):
		self.status = status
		self.response = response
		super().__init__(message)


class WDAClient:
	"""Thin async wrapper over WebDriverAgent's HTTP/JSON API."""

	def __init__(self, base_url: str):
		self.base_url = base_url.rstrip('/')
		self._session: aiohttp.ClientSession | None = None
		self._wda_session_id: str | None = None

	async def _ensure_http_session(self) -> aiohttp.ClientSession:
		if self._session is None or self._session.closed:
			self._session = aiohttp.ClientSession()
		return self._session

	async def _request(self, method: str, path: str, json: dict | None = None) -> dict:
		"""Make an HTTP request to WDA."""
		session = await self._ensure_http_session()
		url = f'{self.base_url}{path}'
		try:
			async with session.request(method, url, json=json) as resp:
				body = await resp.json(content_type=None)
				if resp.status >= 400:
					raise WDAError(
						f'WDA request failed: {method} {path} -> {resp.status}: {body}',
						status=resp.status,
						response=body,
					)
				return body
		except aiohttp.ClientError as e:
			raise WDAError(f'WDA connection error: {method} {path} -> {e}') from e

	# Session lifecycle

	async def create_session(self, capabilities: dict | None = None) -> str:
		"""Create a new WDA session. Returns session_id."""
		caps = capabilities or {}
		body = await self._request('POST', '/session', json={'capabilities': caps})
		self._wda_session_id = body.get('sessionId') or body.get('value', {}).get('sessionId')
		if not self._wda_session_id:
			raise WDAError(f'Failed to get session ID from WDA response: {body}')
		logger.info(f'WDA session created: {self._wda_session_id}')
		return self._wda_session_id

	async def delete_session(self) -> None:
		"""Delete the current WDA session."""
		if self._wda_session_id:
			try:
				await self._request('DELETE', f'/session/{self._wda_session_id}')
			except WDAError:
				pass  # Session may already be gone
			self._wda_session_id = None

	async def status(self) -> dict:
		"""Get WDA server status."""
		return await self._request('GET', '/status')

	def _session_path(self, path: str = '') -> str:
		"""Build session-scoped URL path."""
		if not self._wda_session_id:
			raise WDAError('No active WDA session')
		return f'/session/{self._wda_session_id}{path}'

	# Screenshots & source

	async def screenshot(self) -> bytes:
		"""Capture screenshot as raw PNG bytes."""
		import base64

		body = await self._request('GET', self._session_path('/screenshot'))
		b64_data = body.get('value', '')
		return base64.b64decode(b64_data)

	async def source(self, format: str = 'xml') -> str:
		"""Get the UI hierarchy source (XML or JSON)."""
		body = await self._request('GET', self._session_path(f'/source?format={format}'))
		return body.get('value', '')

	# Element interaction

	async def find_element(self, using: str, value: str) -> str:
		"""Find a single element. Returns element_id."""
		body = await self._request(
			'POST',
			self._session_path('/element'),
			json={'using': using, 'value': value},
		)
		element = body.get('value', {})
		# WDA returns element ID under ELEMENT key or as a direct value
		return element.get('ELEMENT') or next(iter(element.values()), '')

	async def find_elements(self, using: str, value: str) -> list[str]:
		"""Find multiple elements. Returns list of element_ids."""
		body = await self._request(
			'POST',
			self._session_path('/elements'),
			json={'using': using, 'value': value},
		)
		elements = body.get('value', [])
		return [e.get('ELEMENT') or next(iter(e.values()), '') for e in elements]

	async def element_attribute(self, element_id: str, attr: str) -> str | None:
		"""Get an element attribute."""
		body = await self._request('GET', self._session_path(f'/element/{element_id}/attribute/{attr}'))
		return body.get('value')

	async def click_element(self, element_id: str) -> None:
		"""Click/tap an element."""
		await self._request('POST', self._session_path(f'/element/{element_id}/click'))

	async def send_keys_to_element(self, element_id: str, text: str) -> None:
		"""Type text into an element."""
		await self._request(
			'POST',
			self._session_path(f'/element/{element_id}/value'),
			json={'value': list(text)},
		)

	async def clear_element(self, element_id: str) -> None:
		"""Clear an element's text."""
		await self._request('POST', self._session_path(f'/element/{element_id}/clear'))

	# Touch actions

	async def tap(self, x: float, y: float) -> None:
		"""Tap at coordinates using W3C Actions API (most compatible)."""
		await self._request(
			'POST',
			self._session_path('/actions'),
			json={
				'actions': [{
					'type': 'pointer',
					'id': 'finger1',
					'parameters': {'pointerType': 'touch'},
					'actions': [
						{'type': 'pointerMove', 'duration': 0, 'x': int(x), 'y': int(y)},
						{'type': 'pointerDown', 'button': 0},
						{'type': 'pause', 'duration': 50},
						{'type': 'pointerUp', 'button': 0},
					],
				}],
			},
		)

	async def double_tap(self, x: float, y: float) -> None:
		"""Double tap at coordinates using W3C Actions API."""
		await self._request(
			'POST',
			self._session_path('/actions'),
			json={
				'actions': [{
					'type': 'pointer',
					'id': 'finger1',
					'parameters': {'pointerType': 'touch'},
					'actions': [
						{'type': 'pointerMove', 'duration': 0, 'x': int(x), 'y': int(y)},
						{'type': 'pointerDown', 'button': 0},
						{'type': 'pause', 'duration': 30},
						{'type': 'pointerUp', 'button': 0},
						{'type': 'pause', 'duration': 50},
						{'type': 'pointerDown', 'button': 0},
						{'type': 'pause', 'duration': 30},
						{'type': 'pointerUp', 'button': 0},
					],
				}],
			},
		)

	async def long_press(self, x: float, y: float, duration: float = 1.0) -> None:
		"""Long press at coordinates."""
		await self._request(
			'POST',
			self._session_path('/wda/touchAndHold'),
			json={'x': x, 'y': y, 'duration': duration},
		)

	async def swipe(self, start_x: float, start_y: float, end_x: float, end_y: float, duration: float = 0.5) -> None:
		"""Swipe from one point to another."""
		await self._request(
			'POST',
			self._session_path('/wda/dragfromtoforduration'),
			json={
				'fromX': start_x,
				'fromY': start_y,
				'toX': end_x,
				'toY': end_y,
				'duration': duration,
			},
		)

	# Device info

	async def window_size(self) -> dict[str, int]:
		"""Get window size. Returns {"width": int, "height": int}."""
		body = await self._request('GET', self._session_path('/window/size'))
		return body.get('value', {'width': 390, 'height': 844})

	async def get_active_app_info(self) -> dict:
		"""Get info about the active application."""
		body = await self._request('GET', self._session_path('/wda/activeAppInfo'))
		return body.get('value', {})

	# Keyboard

	async def send_keys(self, text: str) -> None:
		"""Send keys to the active element."""
		await self._request(
			'POST',
			self._session_path('/wda/keys'),
			json={'value': list(text)},
		)

	async def press_button(self, name: str) -> None:
		"""Press a device button (home, volumeUp, volumeDown, etc.)."""
		await self._request(
			'POST',
			self._session_path('/wda/pressButton'),
			json={'name': name},
		)

	# App lifecycle

	async def launch_app(self, bundle_id: str) -> None:
		"""Launch an app by bundle ID."""
		await self._request(
			'POST',
			self._session_path('/wda/apps/launch'),
			json={'bundleId': bundle_id},
		)

	async def activate_app(self, bundle_id: str) -> None:
		"""Bring an app to foreground."""
		await self._request(
			'POST',
			self._session_path('/wda/apps/activate'),
			json={'bundleId': bundle_id},
		)

	async def terminate_app(self, bundle_id: str) -> None:
		"""Terminate an app."""
		await self._request(
			'POST',
			self._session_path('/wda/apps/terminate'),
			json={'bundleId': bundle_id},
		)

	# Navigation (Safari)

	async def go_to_url(self, url: str) -> None:
		"""Navigate to URL via Safari."""
		await self._request(
			'POST',
			self._session_path('/url'),
			json={'url': url},
		)

	# Cleanup

	async def close(self) -> None:
		"""Close the HTTP session."""
		if self._session and not self._session.closed:
			await self._session.close()
			self._session = None
