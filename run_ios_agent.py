#!/usr/bin/env python3
"""Standalone runner for browser-use iOS agent.

Usage:
    python run_ios_agent.py --task "Open Settings and check WiFi"
    python run_ios_agent.py --bundle-id com.etoro.openbook --task "Check portfolio"
    python run_ios_agent.py --wda-url http://192.168.1.5:8100 --task "Open Safari"

Environment variables (alternative to CLI flags):
    IOS_WDA_URL             WDA endpoint (default: http://localhost:8100)
    IOS_BUNDLE_ID           App to launch on start
    IOS_DEVICE_UDID         Device UUID
    IOS_WAIT_BETWEEN_ACTIONS  Seconds between actions (default: 0.5)
    OPENAI_API_KEY / ANTHROPIC_API_KEY / GOOGLE_API_KEY  LLM provider key
"""

import argparse
import asyncio
import logging
import sys


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='Run browser-use agent on a real iOS device via WDA')
    parser.add_argument('--task', required=True, help='Task for the agent to perform')
    parser.add_argument('--bundle-id', default=None, help='iOS app bundle ID to launch (e.g. com.apple.mobilesafari)')
    parser.add_argument('--wda-url', default=None, help='WDA endpoint URL (default: http://localhost:8100)')
    parser.add_argument('--device-udid', default=None, help='iOS device UDID')
    parser.add_argument('--max-steps', type=int, default=25, help='Maximum agent steps (default: 25)')
    parser.add_argument('--model', default=None, help='LLM model name (auto-detected from API keys if omitted)')
    parser.add_argument('--wait-between-actions', type=float, default=None, help='Seconds between actions (default: 0.5)')
    parser.add_argument('--verbose', action='store_true', help='Enable debug logging')
    return parser.parse_args()


async def main() -> int:
    args = parse_args()

    # Logging
    level = logging.DEBUG if args.verbose else logging.INFO
    logging.basicConfig(level=level, format='%(asctime)s %(name)s %(levelname)s %(message)s')

    from browser_use.ios.profile import IOSProfile
    from browser_use.ios.session import IOSSession
    from browser_use.skill_cli.commands.agent import get_llm

    # Build IOSProfile from env + CLI overrides
    profile = IOSProfile.from_env()
    if args.bundle_id:
        profile.bundle_id = args.bundle_id
    if args.wda_url:
        profile.wda_url = args.wda_url
    if args.device_udid:
        profile.device_udid = args.device_udid
    if args.wait_between_actions is not None:
        profile.wait_between_actions = args.wait_between_actions

    # Resolve LLM
    llm = get_llm(model=args.model)
    if llm is None:
        print('ERROR: No LLM configured. Set OPENAI_API_KEY, ANTHROPIC_API_KEY, or GOOGLE_API_KEY.', file=sys.stderr)
        return 1

    # Create session + agent
    session = IOSSession(ios_profile=profile)
    await session.start()

    try:
        from browser_use.agent.service import Agent

        agent = Agent(
            task=args.task,
            llm=llm,
            browser_session=session,
        )

        print(f'Running iOS agent  task="{args.task}"  app={profile.bundle_id or "(current)"}  wda={profile.wda_url}')
        history = await agent.run(max_steps=args.max_steps)

        final = history.final_result() if history else None
        if final:
            print(f'\n--- Result ---\n{final}')
        else:
            print('\nAgent finished without a final result.')

        return 0 if (history and history.is_done()) else 1
    finally:
        await session.stop()


if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
