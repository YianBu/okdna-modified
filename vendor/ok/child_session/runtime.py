"""Shared host-side runtime state of the child session for the device manager."""

import threading

_client = None
_ready = False
_lock = threading.Lock()


def client():
    """The shared AgentClient for this project."""
    global _client
    with _lock:
        if _client is None:
            from ok.child_session.client import AgentClient
            from ok.child_session import host
            _client = AgentClient(host.project_dir())
        return _client


def set_ready(ready: bool) -> None:
    """The child-session page reports whether its agent is connected and responding."""
    global _ready
    _ready = bool(ready)


def is_ready() -> bool:
    return _ready
