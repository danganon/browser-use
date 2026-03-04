"""iOS device session profile configuration."""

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
