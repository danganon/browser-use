"""iOS-specific action models and tool registration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel

from browser_use.agent.views import ActionResult
from browser_use.ios.events import (
	IOSLaunchAppEvent,
	IOSLongPressEvent,
	IOSPressButtonEvent,
	IOSSwipeEvent,
	IOSTerminateAppEvent,
)

if TYPE_CHECKING:
	from browser_use.ios.session import IOSSession
	from browser_use.tools.service import Tools


# Pydantic action models for LLM

class SwipeAction(BaseModel):
	"""Swipe from one point to another on the screen."""

	start_x: float
	start_y: float
	end_x: float
	end_y: float
	duration: float = 0.5


class LongPressAction(BaseModel):
	"""Long press at specific coordinates."""

	coordinate_x: float
	coordinate_y: float
	duration: float = 1.0


class LaunchAppAction(BaseModel):
	"""Launch an app by its bundle ID."""

	bundle_id: str


class TerminateAppAction(BaseModel):
	"""Terminate a running app by its bundle ID."""

	bundle_id: str


class PressButtonAction(BaseModel):
	"""Press a hardware button on the device."""

	button: str  # "home", "volumeUp", "volumeDown", "power"


def register_ios_actions(tools: Tools, browser_session: IOSSession) -> None:
	"""Register iOS-specific actions on a Tools instance."""

	@tools.registry.action(
		'Swipe from one point to another on the iOS screen. Useful for custom gestures.',
		param_model=SwipeAction,
	)
	async def swipe(params: SwipeAction, browser_session=browser_session):
		event = browser_session.event_bus.dispatch(
			IOSSwipeEvent(
				start_x=params.start_x,
				start_y=params.start_y,
				end_x=params.end_x,
				end_y=params.end_y,
				duration=params.duration,
			)
		)
		await event
		await event.event_result(raise_if_any=True, raise_if_none=False)
		return ActionResult(extracted_content='Swipe performed')

	@tools.registry.action(
		'Long press at specific coordinates on the iOS screen.',
		param_model=LongPressAction,
	)
	async def long_press(params: LongPressAction, browser_session=browser_session):
		event = browser_session.event_bus.dispatch(
			IOSLongPressEvent(
				coordinate_x=params.coordinate_x,
				coordinate_y=params.coordinate_y,
				duration=params.duration,
			)
		)
		await event
		await event.event_result(raise_if_any=True, raise_if_none=False)
		return ActionResult(extracted_content='Long press performed')

	@tools.registry.action(
		'Launch an iOS app by its bundle ID (e.g. "com.apple.mobilesafari").',
		param_model=LaunchAppAction,
	)
	async def launch_app(params: LaunchAppAction, browser_session=browser_session):
		event = browser_session.event_bus.dispatch(
			IOSLaunchAppEvent(bundle_id=params.bundle_id)
		)
		await event
		await event.event_result(raise_if_any=True, raise_if_none=False)
		return ActionResult(extracted_content=f'Launched app: {params.bundle_id}')

	@tools.registry.action(
		'Terminate a running iOS app by its bundle ID.',
		param_model=TerminateAppAction,
	)
	async def terminate_app(params: TerminateAppAction, browser_session=browser_session):
		event = browser_session.event_bus.dispatch(
			IOSTerminateAppEvent(bundle_id=params.bundle_id)
		)
		await event
		await event.event_result(raise_if_any=True, raise_if_none=False)
		return ActionResult(extracted_content=f'Terminated app: {params.bundle_id}')

	@tools.registry.action(
		'Press a hardware button on the iOS device (home, volumeUp, volumeDown, power).',
		param_model=PressButtonAction,
	)
	async def press_button(params: PressButtonAction, browser_session=browser_session):
		event = browser_session.event_bus.dispatch(
			IOSPressButtonEvent(button=params.button)
		)
		await event
		await event.event_result(raise_if_any=True, raise_if_none=False)
		return ActionResult(extracted_content=f'Pressed button: {params.button}')
