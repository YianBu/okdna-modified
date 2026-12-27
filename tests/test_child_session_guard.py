# 子会话：页面焦点/mouseleave/pointer-lock 兜底、视口不匹配、异常重连、帧传输协议
import asyncio
import socket
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from ok import og
from ok.child_session import page_guard, protocol
from ok.child_session.browser_capture import ChildSessionBrowserCaptureMethod
from ok.device.interaction_methods.browser import BrowserInteraction


class _Page:
    def __init__(self, closed=False):
        self.closed = closed

    def is_closed(self):
        return self.closed


class _FakeClient:
    def __init__(self, frame=None):
        self.frame_result = frame
        self.calls = []

    def frame(self):
        return self.frame_result

    def try_call(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        return {'ok': True, 'viewport': [0, 0, kwargs.get('width'), kwargs.get('height')]}


def _make_capture(page=None, client=None):
    capture = object.__new__(ChildSessionBrowserCaptureMethod)
    capture.config = {'resolution': (1600, 900)}
    capture._size = (1600, 900)
    capture.exit_event = threading.Event()
    capture.page = page if page is not None else _Page()
    capture._child_attached = True
    capture._ever_attached = True
    capture._last_good_frame_at = 0.0
    capture._page_check_at = 0.0
    capture._mismatch_logged_at = 0.0
    capture._error_logged_at = 0.0
    capture._last_refit_at = 0.0
    capture._refit_pending = False
    capture._recovering = False
    capture._last_recover_at = 0.0
    capture._recover_task = None
    capture._closed = False
    capture.latest_frame = None
    capture.client = client
    capture.loop = SimpleNamespace(is_running=lambda: False)
    return capture


class TestChildSessionCapture(unittest.TestCase):
    def test_matching_frame_is_returned(self):
        frame = np.zeros((900, 1600, 3), np.uint8)
        capture = _make_capture(client=_FakeClient(frame=frame))
        result = capture.do_get_frame_wait(0)
        self.assertIs(result, frame)
        self.assertGreater(capture._last_good_frame_at, 0)
        self.assertIs(capture.latest_frame, frame)

    def test_wrong_size_frame_is_rejected_and_triggers_refit(self):
        client = _FakeClient(frame=np.zeros((720, 1280, 3), np.uint8))
        capture = _make_capture(client=client)
        self.assertIsNone(capture.do_get_frame_wait(0),
                          "视口尺寸不对的帧不能喂给按 1600x900 定框的任务")
        deadline = time.time() + 2
        while time.time() < deadline and not client.calls:
            time.sleep(0.01)
        self.assertEqual(client.calls[0], ('fit_viewport', {'width': 1600, 'height': 900}))
        self.assertEqual(capture._last_good_frame_at, 0)

    def test_closed_page_schedules_reconnect(self):
        capture = _make_capture(page=_Page(closed=True))
        calls = []
        capture._schedule_recover = lambda now: calls.append(now)
        now = time.monotonic()
        capture._last_good_frame_at = now - 5
        capture._maybe_recover(now, page_closed=True)
        self.assertEqual(len(calls), 1)

    def test_closed_page_waits_out_the_quiet_period(self):
        capture = _make_capture(page=_Page(closed=True))
        calls = []
        capture._schedule_recover = lambda now: calls.append(now)
        now = time.monotonic()
        capture._last_good_frame_at = now - 0.2
        capture._maybe_recover(now, page_closed=True)
        self.assertEqual(calls, [])
        capture._maybe_recover(now + 3, page_closed=True)
        self.assertEqual(len(calls), 1)

    def test_never_attached_does_not_reconnect(self):
        capture = _make_capture(page=_Page(closed=True))
        capture._ever_attached = False
        calls = []
        capture._schedule_recover = lambda now: calls.append(now)
        capture._maybe_recover(time.monotonic(), page_closed=True)
        self.assertEqual(calls, [])

    def test_dead_page_returns_no_frame(self):
        capture = _make_capture(page=_Page(closed=True), client=_FakeClient())
        self.assertIsNone(capture.do_get_frame_wait(0))
        self.assertFalse(capture.connected())


class _AsyncPage:
    def __init__(self, info):
        self.info = info
        self.evaluated = []
        self.closed = False

    def is_closed(self):
        return self.closed

    async def evaluate(self, expr, arg=None):
        self.evaluated.append(expr)
        if expr is page_guard.INFO_JS:
            return dict(self.info) if self.info is not None else None
        return True


class _FakeCapture:
    is_child_session = True

    def __init__(self, page):
        self.page = page
        self.focus_calls = 0

    def run_in_loop(self, coro):
        return asyncio.run(coro)

    async def _enable_page_focus(self):
        self.focus_calls += 1


class TestChildGuardTick(unittest.TestCase):
    def _interaction(self, page):
        interaction = object.__new__(BrowserInteraction)
        interaction.capture = _FakeCapture(page)
        calls = []

        async def fake_reacquire():
            calls.append('reacquire')

        interaction._reacquire_pointer_lock_async = fake_reacquire
        return interaction, calls

    def _running(self):
        return patch.object(og, 'executor', SimpleNamespace(current_task=object()), create=True)

    def test_involuntary_unlock_reacquires_pointer_lock(self):
        page = _AsyncPage({'active': True, 'hasFocus': True, 'involuntaryUnlockAt': 123})
        interaction, calls = self._interaction(page)
        with self._running():
            interaction._child_session_guard_tick()
        self.assertIn(page_guard.CLEAR_INVOLUNTARY_JS, page.evaluated)
        self.assertEqual(calls, ['reacquire'])
        self.assertEqual(interaction.capture.focus_calls, 0)

    def test_lost_focus_restores_focus_emulation(self):
        page = _AsyncPage({'active': True, 'hasFocus': False, 'involuntaryUnlockAt': 0})
        interaction, calls = self._interaction(page)
        with self._running():
            interaction._child_session_guard_tick()
        self.assertEqual(interaction.capture.focus_calls, 1)
        self.assertEqual(calls, [])

    def test_idle_does_not_repair_anything(self):
        page = _AsyncPage({'active': False, 'hasFocus': False, 'involuntaryUnlockAt': 123})
        interaction, calls = self._interaction(page)
        with patch.object(og, 'executor', SimpleNamespace(current_task=None), create=True):
            interaction._child_session_guard_tick()
        self.assertIn(page_guard.INFO_JS, page.evaluated)
        self.assertNotIn(page_guard.CLEAR_INVOLUNTARY_JS, page.evaluated)
        self.assertEqual(interaction.capture.focus_calls, 0)
        self.assertEqual(calls, [])

    def test_missing_guard_is_installed_again(self):
        page = _AsyncPage(None)
        interaction, _calls = self._interaction(page)
        with self._running():
            interaction._child_session_guard_tick()
        self.assertIn(page_guard.INSTALL_JS, page.evaluated)

    def test_guard_script_covers_gates(self):
        self.assertIn('__okChildSessionGuard', page_guard.INSTALL_JS)
        self.assertIn('mouseleave', page_guard.INSTALL_JS)
        self.assertIn('exitPointerLock', page_guard.INSTALL_JS)
        self.assertIn('pointerlockchange', page_guard.INSTALL_JS)
        self.assertIn('__okChildSessionGuard', page_guard.INFO_JS)


class TestChildSessionProtocol(unittest.TestCase):
    def _roundtrip(self, payload):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)

        def _send():
            with server:
                protocol.send_message(server, {'ok': True, 'w': 4, 'h': 2}, payload)

        thread = threading.Thread(target=_send)
        thread.start()
        reader = client.makefile('rb')
        try:
            reply, data = protocol.read_message(reader)
        finally:
            reader.close()
        thread.join(5)
        return reply, data

    def test_frame_payload_roundtrip(self):
        frame = np.arange(4 * 2 * 3, dtype=np.uint8).reshape(2, 4, 3)
        reply, data = self._roundtrip(frame)
        self.assertEqual(reply['len'], frame.nbytes)
        self.assertEqual(bytes(data), frame.tobytes())
        array = np.frombuffer(data, np.uint8).reshape(2, 4, 3)
        self.assertTrue(array.flags.writeable)
        np.testing.assert_array_equal(array, frame)

    def test_empty_payload(self):
        reply, data = self._roundtrip(None)
        self.assertNotIn('len', reply)
        self.assertEqual(data, b'')


if __name__ == '__main__':
    unittest.main()
