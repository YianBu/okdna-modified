"""Run the cloud-game browser inside a Windows child session (a nested RDP session
of the same user), so the browser, capture and input stay inside that session and
never touch the user's own mouse or keyboard.

A small agent process (``agent.py``) runs inside the child session; the host
ok-dna talks to it over localhost TCP (frames, window info, browser launch) and
drives the browser page with Playwright over its DevTools port.
"""

CONFIG_KEY = 'child_session'
METHOD_NAME = 'ChildSession'
