"""The agent's work inside the child session. Started by ``agent.py``.

The cloud-game browser is launched in this session; frames of its renderer viewport are
captured here with Windows Graphics Capture and sent to the host over localhost TCP.
Input is sent by the host with Playwright over the browser's DevTools port.
"""

import ctypes
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
from ctypes import wintypes

from ok.child_session import protocol, win_api

AGENT_VERSION = 1
STARTUP_CLEANUP_SECONDS = 180
LOG_MAX_BYTES = 2 * 1024 * 1024
WINDOW_WATCH_INTERVAL = 1.0
WINDOW_REFIT_MIN_INTERVAL = 1.5
WINDOW_WARN_INTERVAL = 15.0
FRAME_STATS_INTERVAL = 60.0
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_DETACHED_PROCESS = 0x00000008


class AgentLog:
    def __init__(self, project_dir):
        folder = os.path.join(project_dir, 'logs')
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, 'child_session_agent.log')
        self._lock = threading.Lock()
        try:
            if os.path.getsize(self.path) > LOG_MAX_BYTES:
                os.replace(self.path, self.path + '.1')
        except OSError:
            pass

    def __call__(self, *parts):
        line = time.strftime('%Y-%m-%d %H:%M:%S ') + ' '.join(str(p) for p in parts)
        with self._lock:
            try:
                with open(self.path, 'a', encoding='utf-8') as f:
                    f.write(line + '\n')
            except OSError:
                pass


class BrowserWindow:
    """Finds the cloud-game browser window in this session and gives WGC what it needs.

    ``width``/``height`` are the renderer viewport (the cloud-game page size), not the
    whole window: WGC crops every frame to the viewport rectangle here in the session.
    """

    def __init__(self, exit_event, log=None):
        self.app_exit_event = exit_event
        self.hwnds = None
        self.exe_names = []
        self.hwnd_class = None
        self.title = None
        self._hwnd = 0
        self.viewport = (1600, 900)
        self._vp_rect = None
        self._vp_time = 0.0
        self._log = log or (lambda *args: None)
        # Wall-clock time just before the browser was launched. Edge/Chrome inherit the
        # agent's elevation and re-launch themselves through a short-lived launcher, so
        # the Popen pid is gone within a second; the browser window belongs to a process
        # created at/after this time. Anything older is someone else's browser.
        self.launched_at = 0.0
        self.pos_valid = True
        self.scaling = 1.0
        self.frame_aspect_ratio = 0
        self.frame_width = 0
        self.frame_height = 0
        self.real_x_offset = 0
        self.real_y_offset = 0
        self.exe_full_path = None

    def configure(self, spec, viewport=None):
        spec = spec or {}
        exe = spec.get('exe') or []
        self.exe_names = [e.lower() for e in ([exe] if isinstance(exe, str) else exe)]
        self.hwnd_class = spec.get('hwnd_class')
        self.title = spec.get('title')
        self._hwnd = 0
        self._vp_rect = None
        self._vp_time = 0.0
        if viewport and len(viewport) == 2:
            self.viewport = (int(viewport[0]), int(viewport[1]))

    def _matches(self, hwnd):
        import win32gui
        import win32process
        if not win32gui.IsWindowVisible(hwnd):
            return False
        if self.hwnd_class and win32gui.GetClassName(hwnd) != self.hwnd_class:
            return False
        if self.title and self.title not in win32gui.GetWindowText(hwnd):
            return False
        if self.exe_names:
            if not self.launched_at:
                # Nothing launched by this agent yet: never pick up some other browser
                # window that happens to be open in the session.
                return False
            import psutil
            try:
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                if psutil.Process(pid).name().lower() not in self.exe_names:
                    return False
                # Only the browser launched by this agent (started at/after launched_at):
                # another Edge/Chrome window in the session must never be captured, moved
                # or refitted.
                if psutil.Process(pid).create_time() < self.launched_at - 1.0:
                    return False
            except Exception:
                return False
        return bool(self.exe_names or self.hwnd_class or self.title)

    @property
    def hwnd(self):
        import win32gui
        if self._hwnd and win32gui.IsWindow(self._hwnd) and win32gui.IsWindowVisible(self._hwnd):
            return self._hwnd
        best, best_area = 0, 0
        found = []
        win32gui.EnumWindows(lambda h, _: found.append(h), None)
        for h in found:
            if self._matches(h):
                left, top, right, bottom = win32gui.GetWindowRect(h)
                area = (right - left) * (bottom - top)
                if area > best_area:
                    best, best_area = h, area
        self._hwnd = best
        return best

    @property
    def exists(self):
        return bool(self.hwnd)

    @property
    def visible(self):
        return self.exists

    @property
    def hwnd_title(self):
        import win32gui
        hwnd = self.hwnd
        return win32gui.GetWindowText(hwnd) if hwnd else ''

    @property
    def x(self):
        return self._client_origin()[0]

    @property
    def y(self):
        return self._client_origin()[1]

    def _client_origin(self):
        import win32gui
        hwnd = self.hwnd
        if not hwnd:
            return 0, 0
        try:
            return win32gui.ClientToScreen(hwnd, (0, 0))
        except Exception:
            return 0, 0

    @property
    def width(self):
        return self.viewport[0]

    @property
    def height(self):
        return self.viewport[1]

    @property
    def window_width(self):
        left, top, right, bottom = self._client_rect()
        return right - left

    @property
    def window_height(self):
        left, top, right, bottom = self._client_rect()
        return bottom - top

    def dpi(self):
        """The window's DPI (per-monitor aware); changes when the session's display changes."""
        hwnd = self.hwnd
        if not hwnd:
            return 0
        try:
            return int(ctypes.windll.user32.GetDpiForWindow(hwnd))
        except Exception:
            return 0

    @property
    def minimized(self):
        hwnd = self.hwnd
        if not hwnd:
            return False
        try:
            import win32gui
            return bool(win32gui.IsIconic(hwnd))
        except Exception:
            return False

    @property
    def maximized(self):
        hwnd = self.hwnd
        if not hwnd:
            return False
        try:
            import win32con
            import win32gui
            return bool(win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE) & win32con.WS_MAXIMIZE)
        except Exception:
            return False

    def restore_for_resize(self):
        """Undo minimized/maximized before resizing: Windows ignores a resize while zoomed."""
        hwnd = self.hwnd
        if not hwnd:
            return False
        try:
            import win32con
            import win32gui
            maximized = bool(win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE) & win32con.WS_MAXIMIZE)
            if win32gui.IsIconic(hwnd) or maximized:
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
                time.sleep(0.2)
                return True
        except Exception:
            pass
        return False

    def _client_rect(self):
        import win32gui
        hwnd = self.hwnd
        if not hwnd:
            return 0, 0, 0, 0
        try:
            return win32gui.GetClientRect(hwnd)
        except Exception:
            return 0, 0, 0, 0

    def viewport_rect(self):
        """The renderer viewport rectangle (x, y, width, height) in screen coordinates."""
        now = time.monotonic()
        if self._vp_rect is not None and now - self._vp_time < 0.3:
            return self._vp_rect
        import win32gui
        hwnd = self.hwnd
        rects = []
        if hwnd:
            def collect(child, _):
                if win32gui.GetClassName(child) == 'Chrome_RenderWidgetHostHWND':
                    left, top, right, bottom = win32gui.GetClientRect(child)
                    if right > left and bottom > top:
                        x, y = win32gui.ClientToScreen(child, (left, top))
                        rects.append((x, y, right - left, bottom - top))
                return True
            try:
                win32gui.EnumChildWindows(hwnd, collect, None)
            except Exception:
                pass
        self._vp_rect = max(rects, key=lambda r: r[2] * r[3]) if rects else None
        self._vp_time = now
        return self._vp_rect

    def get_abs_cords(self, x, y):
        rect = self.viewport_rect()
        if rect:
            return rect[0] + x, rect[1] + y
        return x, y

    @property
    def capture_target_signature(self):
        return (self.hwnd,) + (self.viewport_rect() or (0, 0, 0, 0))

    def do_update_window_size(self):
        pass

    def update_window(self, *args, **kwargs):
        pass

    def stop(self):
        pass


class BrowserWGC:
    """Lazily builds the WGC capture for the browser window and crops to the viewport."""

    def __init__(self, window):
        self.window = window
        self._capture = None
        self._hwnd = 0
        self._lock = threading.Lock()

    def _ensure(self):
        hwnd = self.window.hwnd
        if self._capture is not None and self._hwnd == hwnd and hwnd:
            return self._capture
        if self._capture is not None:
            try:
                self._capture.close()
            except Exception:
                pass
            self._capture = None
        if not hwnd:
            return None
        from ok.device.capture_methods.windows_graphics import WindowsGraphicsCaptureMethod
        from ok.util.window import DWMWA_EXTENDED_FRAME_BOUNDS

        window = self.window

        class EdgeWGC(WindowsGraphicsCaptureMethod):
            def _viewport_in_frame(self, frame_w, frame_h):
                rect = window.viewport_rect()
                if not rect:
                    return None
                target = window.hwnd
                if not target:
                    return None
                bounds = wintypes.RECT()
                result = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    target, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(bounds), ctypes.sizeof(bounds))
                if result != 0:
                    return None
                vx, vy, vw, vh = rect
                x = vx - bounds.left
                y = vy - bounds.top
                if x < 0 or y < 0 or x + vw > frame_w or y + vh > frame_h:
                    return None
                return x, y, vw, vh

            def read_mapped_frame(self, mapinfo):
                # Crop the mapped BGRA buffer to the viewport before converting: only the
                # game area is converted and the result is already a contiguous BGR frame
                # (no full-window conversion or extra copy in the frame command).
                import cv2
                import numpy as np
                from ok.device.capture_methods.bitblt_utils import PBYTE
                fh, fw = self.last_size.Height, self.last_size.Width
                area = self._viewport_in_frame(fw, fh)
                if area is None:
                    return None
                x, y, vw, vh = area
                mapped = np.ctypeslib.as_array(ctypes.cast(mapinfo.pData, PBYTE),
                                               (fh, mapinfo.RowPitch // 4, 4))[:, :fw]
                return np.ascontiguousarray(cv2.cvtColor(mapped[y:y + vh, x:x + vw], cv2.COLOR_BGRA2BGR))

            def crop_image(self, frame):
                return frame

        self._capture = EdgeWGC(window)
        self._hwnd = hwnd
        return self._capture

    def frame(self):
        with self._lock:
            capture = self._ensure()
            if capture is None:
                return None
            try:
                return capture.do_get_frame_wait(2)
            except Exception as e:
                self.window._log(f'browser frame failed: {e!r}')
                return None

    def close(self):
        with self._lock:
            if self._capture is not None:
                try:
                    self._capture.close()
                except Exception:
                    pass
                self._capture = None
            self._hwnd = 0


class Agent:
    def __init__(self, project_dir, log):
        self.project_dir = project_dir
        self.log = log
        self.exit_event = threading.Event()
        self.window = BrowserWindow(self.exit_event, log)
        self.token = secrets.token_hex(16)
        self.session = win_api.current_session_id()
        self.is_child_session = win_api.in_child_session()[0]
        self.elevated = win_api.is_elevated()
        self._capture = BrowserWGC(self.window)
        self._browser_proc = None
        self._browser_exe = None
        config = protocol.read_json(protocol.config_file(project_dir)) or {}
        self.window.configure(config.get('window') or {}, config.get('viewport'))
        self.close_apps = [name.lower() for name in config.get('close_apps') or []]
        self._fit_lock = threading.Lock()
        self._last_dpi = 0
        self._last_screen = None
        self._frame_count = 0
        self._frame_time_sum = 0.0
        self._stats_started = time.time()

    # --- browser --------------------------------------------------------------

    def start_browser(self, req):
        exe = req.get('exe') or ''
        args = req.get('args') or []
        if not exe or not os.path.exists(exe):
            return {'error': f'browser executable not found: {exe}'}
        # 先按浏览器 exe 名清掉子会话里残留的旧进程：新 agent 没有上一轮的 pid，
        # 旧 Edge 还占着同一个 profile 时，新 Edge 会把启动交给旧实例并直接退出，
        # DevToolsActivePort 不会写出来，Playwright 就报“启动超时（未拿到调试端口）”。
        self._browser_exe = os.path.basename(exe).lower()
        self.close_browser()
        flags = _DETACHED_PROCESS | _CREATE_NEW_PROCESS_GROUP
        self.window.launched_at = time.time()
        proc = subprocess.Popen([exe, *args], close_fds=True, creationflags=flags)
        self._browser_proc = proc
        self.window._hwnd = 0
        self.window._vp_rect = None
        self._last_dpi = 0
        self._last_screen = None
        self.log(f'launched browser {exe} pid={proc.pid}')
        return {'ok': True, 'pid': proc.pid}

    def close_browser(self):
        closed = 0
        proc = self._browser_proc
        self._browser_proc = None
        try:
            if proc is not None:
                try:
                    import psutil
                    parent = psutil.Process(proc.pid)
                    for child in parent.children(recursive=True):
                        try:
                            child.kill()
                        except Exception:
                            pass
                    parent.kill()
                    closed += 1
                except Exception:
                    pass
            import psutil
            name = self._browser_exe
            if name and self.is_child_session:
                for p in psutil.process_iter(['pid', 'name']):
                    try:
                        if (p.info['name'] or '').lower() == name and win_api.process_session_id(p.info['pid']) == self.session:
                            p.kill()
                            closed += 1
                    except Exception:
                        continue
        except Exception as e:
            self.log(f'close browser failed: {e!r}')
        try:
            self._capture.close()
        except Exception:
            pass
        self.window.launched_at = 0.0
        self.window._hwnd = 0
        self.window._vp_rect = None
        if closed:
            self.log(f'closed {closed} browser process(es)')
        return {'ok': True, 'closed': closed}

    # --- windows in this session ----------------------------------------------

    def window_info(self):
        import win32gui
        hwnd = self.window.hwnd
        vp = self.window.viewport_rect()
        info = {'session': self.session, 'elevated': self.elevated, 'hwnd': hwnd, 'exists': bool(hwnd)}
        if hwnd:
            foreground = win32gui.GetForegroundWindow()
            info.update(title=win32gui.GetWindowText(hwnd),
                        width=vp[2] if vp else self.window.width,
                        height=vp[3] if vp else self.window.height,
                        foreground=foreground == hwnd,
                        minimized=self.window.minimized,
                        dpi=self.window.dpi())
        info['screen'] = [ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)]
        return info

    def bring_to_front(self):
        import win32con
        import win32gui
        hwnd = self.window.hwnd
        if not hwnd:
            return False
        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            if win32gui.GetForegroundWindow() != hwnd:
                win32gui.BringWindowToTop(hwnd)
                win32gui.SetForegroundWindow(hwnd)
            return True
        except Exception as e:
            self.log(f'bring_to_front failed: {e!r}')
            return False

    def fit_viewport(self, target_w, target_h):
        """Resize the browser window so its renderer viewport is exactly target_w x target_h."""
        with self._fit_lock:
            return self._fit_viewport_locked(int(target_w), int(target_h))

    def _fit_viewport_locked(self, target_w, target_h):
        import win32con
        import win32gui
        self.window.restore_for_resize()
        hwnd = self.window.hwnd
        if not hwnd:
            return {'ok': False}
        self.window._vp_rect = None
        self.window._vp_time = 0.0
        for _ in range(4):
            vp = self.window.viewport_rect()
            if not vp:
                return {'ok': False}
            dw = target_w - vp[2]
            dh = target_h - vp[3]
            if abs(dw) <= 1 and abs(dh) <= 1:
                break
            left, top, right, bottom = win32gui.GetWindowRect(hwnd)
            win32gui.SetWindowPos(hwnd, 0, 0, 0, right - left + dw, bottom - top + dh,
                                  win32con.SWP_NOMOVE | win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
            self.window._vp_rect = None
            self.window._vp_time = 0.0
            time.sleep(0.15)
        vp = self.window.viewport_rect()
        self.log(f'fit_viewport target={(target_w, target_h)} actual={vp}')
        return {'ok': bool(vp), 'viewport': list(vp) if vp else None}

    def frame(self):
        return self._capture.frame()

    def _log_frame_stats(self):
        now = time.time()
        elapsed = now - self._stats_started
        if elapsed < FRAME_STATS_INTERVAL:
            return
        count = self._frame_count
        total = self._frame_time_sum
        self._stats_started = now
        self._frame_count = 0
        self._frame_time_sum = 0.0
        if count:
            self.log(f'frame stats: {count} in {elapsed:.0f}s ({count / elapsed:.1f} fps), '
                     f'avg frame command {total / count * 1000:.1f} ms')

    def watch_window(self):
        """Keep the browser window fitted to the configured viewport.

        RDP reconnects, display/DPI changes or an accidental minimize change the browser
        window (and with it the viewport the host crops frames to). Without this the host
        would keep receiving wrong-sized frames or no frames until the task is restarted.
        """
        last_fit = 0.0
        last_warn = 0.0
        was_minimized = False
        was_maximized = False
        while not self.exit_event.is_set():
            try:
                self._log_frame_stats()
                hwnd = self.window.hwnd
                if hwnd:
                    dpi = self.window.dpi()
                    screen = (ctypes.windll.user32.GetSystemMetrics(0),
                              ctypes.windll.user32.GetSystemMetrics(1))
                    changed = []
                    if self._last_dpi and dpi and dpi != self._last_dpi:
                        changed.append(f'dpi {self._last_dpi}->{dpi}')
                    if self._last_screen and screen != self._last_screen:
                        changed.append(f'screen {self._last_screen[0]}x{self._last_screen[1]}'
                                       f'->{screen[0]}x{screen[1]}')
                    self._last_dpi = dpi or self._last_dpi
                    self._last_screen = screen
                    if changed:
                        self.log('display changed (' + ', '.join(changed) + '), refitting viewport')
                    if self.window.minimized:
                        if not was_minimized:
                            self.log(f'browser window minimized, restoring (hwnd={hwnd})')
                        was_minimized = True
                        self.window.restore_for_resize()
                        self.window._vp_rect = None
                    elif was_minimized:
                        was_minimized = False
                        self.log('browser window restored')
                    if self.window.maximized:
                        if not was_maximized:
                            self.log(f'browser window maximized, restoring to {self.window.viewport[0]}x'
                                     f'{self.window.viewport[1]}')
                        was_maximized = True
                        self.window.restore_for_resize()
                        self.window._vp_rect = None
                        last_fit = 0.0
                    else:
                        was_maximized = False
                    target = self.window.viewport
                    vp = self.window.viewport_rect()
                    mismatch = bool(vp) and (abs(vp[2] - target[0]) > 1 or abs(vp[3] - target[1]) > 1)
                    now = time.monotonic()
                    if (mismatch or changed) and now - last_fit >= WINDOW_REFIT_MIN_INTERVAL:
                        last_fit = now
                        if mismatch and now - last_warn >= WINDOW_WARN_INTERVAL:
                            last_warn = now
                            self.log(f'viewport {vp[2]}x{vp[3]} != target {target[0]}x{target[1]}, refitting')
                        reply = self.fit_viewport(target[0], target[1])
                        fitted = (reply or {}).get('viewport')
                        if not (fitted and abs(fitted[2] - target[0]) <= 1 and abs(fitted[3] - target[1]) <= 1):
                            last_fit = now + WINDOW_REFIT_MIN_INTERVAL * 2.5
                else:
                    was_minimized = False
                    was_maximized = False
                    self._last_dpi = 0
                    self._last_screen = None
            except Exception as e:
                now = time.monotonic()
                if now - last_warn >= WINDOW_WARN_INTERVAL:
                    last_warn = now
                    self.log(f'window watchdog failed: {e!r}')
            self.exit_event.wait(WINDOW_WATCH_INTERVAL)

    # --- background cleanup (this session only) -------------------------------

    def close_startup_apps(self):
        import psutil
        if not self.close_apps:
            return
        deadline = time.time() + STARTUP_CLEANUP_SECONDS
        closed = 0
        while time.time() < deadline and not self.exit_event.is_set():
            for proc in psutil.process_iter(['pid', 'name']):
                name = (proc.info['name'] or '').lower()
                if name in self.close_apps and win_api.process_session_id(proc.info['pid']) == self.session:
                    try:
                        proc.kill()
                        closed += 1
                        self.log(f'closed startup app {proc.info["name"]} pid={proc.info["pid"]}')
                    except Exception as e:
                        self.log(f'could not close {proc.info["name"]}: {e}')
            time.sleep(2)
        self.log(f'startup app cleanup finished, closed {closed}')

    def dismiss_system_app_errors(self):
        """Windows keeps retrying packaged system apps that cannot run in a child session;
        each failure leaves an error box that can cover the game. Close only visible dialogs
        titled with a SystemApps path."""
        import win32con
        import win32gui
        marker = '\\systemapps\\'
        while not self.exit_event.is_set():
            found = []

            def collect(h, _):
                if (win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == '#32770'
                        and marker in win32gui.GetWindowText(h).lower()):
                    found.append(h)
            try:
                win32gui.EnumWindows(collect, None)
                for h in found:
                    title = win32gui.GetWindowText(h)
                    win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
                    self.log('dismissed system app error box:', title.rsplit('\\', 1)[-1])
            except Exception as e:
                self.log('dismiss error:', repr(e))
            self.exit_event.wait(2)

    # --- commands -------------------------------------------------------------

    def handle(self, cmd, req):
        if cmd in ('hello', 'ping'):
            return {'ok': True, 'version': AGENT_VERSION, 'session': self.session, 'elevated': self.elevated}, None
        if cmd == 'configure':
            self.window.configure(req.get('window') or {}, req.get('viewport'))
            return {'ok': True}, None
        if cmd == 'window_info':
            return self.window_info(), None
        if cmd == 'start_browser':
            return self.start_browser(req), None
        if cmd == 'close_browser':
            return self.close_browser(), None
        if cmd == 'front':
            return {'ok': self.bring_to_front()}, None
        if cmd == 'fit_viewport':
            return self.fit_viewport(req.get('width', 1600), req.get('height', 900)), None
        if cmd == 'frame':
            if not self.window.hwnd:
                return {'error': 'browser window not found in the child session'}, None
            import numpy as np
            started = time.perf_counter()
            frame = self.frame()
            if frame is None:
                return {'ok': False, 'w': 0, 'h': 0}, None
            if not frame.flags['C_CONTIGUOUS']:
                frame = np.ascontiguousarray(frame)
            self._frame_count += 1
            self._frame_time_sum += time.perf_counter() - started
            return {'ok': True, 'w': frame.shape[1], 'h': frame.shape[0]}, frame
        if cmd == 'sign_out':
            threading.Timer(0.5, self.sign_out).start()
            return {'ok': True}, None
        if cmd == 'restart':
            self.restart()
            return {'ok': True}, None
        if cmd == 'quit':
            self.exit_event.set()
            return {'ok': True}, None
        return {'error': f'unknown command {cmd}'}, None

    def sign_out(self):
        self.log('signing out this child session')
        if not win_api.sign_out_current_session():
            self.log('sign-out failed')

    def restart(self):
        """Start a fresh copy in this session (it inherits elevation) once the port is free."""
        agent = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'agent.py')
        flag = ' --elevated' if self.elevated else ''
        command = (f'cmd.exe /c timeout /t 2 /nobreak >nul & start "" "{sys.executable}" "{agent}" '
                   f'--project "{self.project_dir}"{flag}')
        subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW)
        self.log('restarting')
        self.exit_event.set()

    def serve_connection(self, conn):
        reader = conn.makefile('rb')
        authed = False
        try:
            while not self.exit_event.is_set():
                line = reader.readline()
                if not line:
                    return
                req = json.loads(line)
                cmd = req.pop('cmd', None)
                if not authed:
                    if cmd != 'hello' or req.get('token') != self.token:
                        protocol.send_message(conn, {'error': 'unauthorized'})
                        return
                    authed = True
                try:
                    reply, payload = self.handle(cmd, req)
                except Exception as e:
                    self.log(f'command {cmd} failed: {e!r}')
                    reply, payload = {'error': f'{cmd} failed: {e!r}'}, None
                protocol.send_message(conn, reply, payload)
                if cmd in ('quit', 'restart'):
                    return
        except (OSError, ValueError) as e:
            self.log(f'connection closed: {e!r}')
        finally:
            conn.close()

    def serve(self):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        server.bind((protocol.HOST, 0))
        server.listen(4)
        server.settimeout(1)
        port = server.getsockname()[1]
        protocol.write_json(protocol.agent_file(self.project_dir), {
            'port': port, 'token': self.token, 'pid': os.getpid(), 'session': self.session,
            'elevated': self.elevated, 'version': AGENT_VERSION, 'started': time.time()})
        self.log(f'listening on {port}, session={self.session} elevated={self.elevated}')
        try:
            while not self.exit_event.is_set():
                try:
                    conn, _ = server.accept()
                except socket.timeout:
                    continue
                try:
                    conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                except OSError:
                    pass
                conn.settimeout(None)
                threading.Thread(target=self.serve_connection, args=(conn,), daemon=True).start()
        finally:
            server.close()
            info = protocol.read_json(protocol.agent_file(self.project_dir)) or {}
            if info.get('pid') == os.getpid():
                try:
                    os.remove(protocol.agent_file(self.project_dir))
                except OSError:
                    pass
            self._capture.close()
            self.log('agent stopped')


def _relaunch_elevated(project_dir, log) -> bool:
    agent = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'agent.py')
    params = f'"{agent}" --project "{project_dir}" --elevated'
    result = ctypes.windll.shell32.ShellExecuteW(None, 'runas', sys.executable, params, project_dir, 0)
    if result > 32:
        log('relaunched elevated (UAC prompt in the child session)')
        return True
    log(f'elevated relaunch declined or failed ({result}); continuing without admin')
    return False


def _single_instance(project_dir):
    """A per-session mutex so only one agent of a project runs in a session."""
    name = f'Local\\ok-dna-child-session-agent-{protocol.project_key(project_dir)}'
    import win32api
    import win32event
    import winerror
    handle = win32event.CreateMutex(None, False, name)
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        # Keeping this handle open would keep the old mutex alive across our retry.
        handle.Close()
        return None
    return handle


def run(project_dir, elevated_relaunch=False, any_session=False):
    log = AgentLog(project_dir)
    is_child, reason = win_api.in_child_session()
    log(f'agent start pid={os.getpid()} session={win_api.current_session_id()} child={is_child} ({reason}) '
        f'elevated={win_api.is_elevated()}')
    if not is_child and not any_session:
        log('not in a child session, exiting')
        return 0
    config = protocol.read_json(protocol.config_file(project_dir)) or {}
    if config.get('elevate', True) and not win_api.is_elevated() and not elevated_relaunch:
        if _relaunch_elevated(project_dir, log):
            return 0
    mutex = _single_instance(project_dir)
    if mutex is None:
        # A restart may still be shutting down the previous agent; try again briefly.
        time.sleep(3)
        mutex = _single_instance(project_dir)
        if mutex is None:
            log('another agent of this project is running in this session, exiting')
            return 0
    try:
        agent = Agent(project_dir, log)
        threading.Thread(target=agent.close_startup_apps, daemon=True).start()
        threading.Thread(target=agent.dismiss_system_app_errors, daemon=True).start()
        threading.Thread(target=agent.watch_window, daemon=True, name='BrowserWindowWatch').start()
        agent.serve()
    except Exception:
        log('agent failed:\n' + traceback.format_exc())
        return 1
    finally:
        mutex.Close()
    return 0
