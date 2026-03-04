"""iOS device session profile configuration."""

import os

from pydantic import BaseModel, ConfigDict


class IOSProfile(BaseModel):
	"""Configuration for iOS device session via WebDriverAgent."""

	model_config = ConfigDict(extra='forbid', validate_assignment=False)

	wda_url: str = 'http://localhost:8100'
	bundle_id: str | None = None
	device_udid: str | None = None
	wait_between_actions: float = 0.5
	screen_scale: float = 2.0

	# Reuse relevant fields from BrowserProfile
	allowed_domains: list[str] | None = None
	prohibited_domains: list[str] | None = None
	demo_mode: bool = False
	highlight_elements: bool = False

	@classmethod
	def from_env(cls) -> 'IOSProfile':
		"""Build IOSProfile from IOS_* environment variables."""
		kwargs: dict = {}
		if os.environ.get('IOS_WDA_URL'):
			kwargs['wda_url'] = os.environ['IOS_WDA_URL']
		if os.environ.get('IOS_DEVICE_UDID'):
			kwargs['device_udid'] = os.environ['IOS_DEVICE_UDID']
		if os.environ.get('IOS_BUNDLE_ID'):
			kwargs['bundle_id'] = os.environ['IOS_BUNDLE_ID']
		if os.environ.get('IOS_WAIT_BETWEEN_ACTIONS'):
			kwargs['wait_between_actions'] = float(os.environ['IOS_WAIT_BETWEEN_ACTIONS'])
		return cls(**kwargs)
