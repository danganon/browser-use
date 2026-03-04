"""iOS-specific events for the event bus system."""

from bubus import BaseEvent


class IOSSwipeEvent(BaseEvent[None]):
	"""Swipe gesture on iOS device."""

	start_x: float
	start_y: float
	end_x: float
	end_y: float
	duration: float = 0.5
	event_timeout: float | None = 10.0


class IOSLongPressEvent(BaseEvent[dict | None]):
	"""Long press gesture on iOS device."""

	coordinate_x: float
	coordinate_y: float
	duration: float = 1.0
	event_timeout: float | None = 10.0


class IOSLaunchAppEvent(BaseEvent[None]):
	"""Launch an app by bundle ID."""

	bundle_id: str
	event_timeout: float | None = 15.0


class IOSTerminateAppEvent(BaseEvent[None]):
	"""Terminate an app by bundle ID."""

	bundle_id: str
	event_timeout: float | None = 10.0


class IOSPressButtonEvent(BaseEvent[None]):
	"""Press a hardware button."""

	button: str  # "home", "volumeUp", "volumeDown", "power"
	event_timeout: float | None = 5.0
