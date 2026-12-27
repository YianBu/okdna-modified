"""Cloud-game browser running inside the child session.

The host keeps the app UI and the tasks; the browser (Edge/Chrome) is launched by the
child-session agent, Playwright connects to it over its DevTools port on localhost, and
frames come from the agent's Windows Graphics Capture of the browser window cropped to
the page viewport.
"""

import asyncio
import os
import threading
import time

from ok.child_session import page_guard
from ok.child_session.protocol import AgentError
from ok.device.capture_methods.browser import BrowserCaptureMethod
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

# Reconnect the child-session browser when no good frame arrived for this long (the page
# and CDP link are gone, or the agent reports the browser window missing).
RECOVER_AFTER_SECONDS = 12.0
RECOVER_PAGE_CLOSED_SECONDS = 1.5
RECOVER_COOLDOWN_SECONDS = 20.0
REFIT_COOLDOWN_SECONDS = 2.0
MISMATCH_LOG_INTERVAL = 10.0
FRAME_ERROR_LOG_INTERVAL = 10.0

_BROWSER_PATHS = {
    'msedge': [
        r'Microsoft\Edge\Application\msedge.exe',
    ],
    'chrome': [
        r'Google\Chrome\Application\chrome.exe',
    ],
    'chromium': [
        r'Chromium\Application\chrome.exe',
    ],
}


def find_browser_exe(channels):
    """Resolve an installed Chromium browser executable from the configured channels."""
    roots = [
        os.environ.get('PROGRAMFILES(X86)'),
        os.environ.get('PROGRAMFILES'),
        os.environ.get('LOCALAPPDATA'),
    ]
    for channel in channels or ['msedge', 'chrome', 'chromium']:
        for rel in _BROWSER_PATHS.get(channel, []):
            for root in roots:
                if not root:
                    continue
                path = os.path.join(root, rel)
                if os.path.exists(path):
                    return path
    return None


class ChildSessionBrowserCaptureMethod(BrowserCaptureMethod):
    """BrowserCaptureMethod variant whose browser, window and frames live in the child session."""

    is_child_session = True

    def __init__(self, config, exit_event, global_config=None, client=None):
        super().__init__(config, exit_event, global_config=global_config)
        self.client = client
        self._child_attached = False
        self.hwnd = 0
        self.x_offset = 0
        self.y_offset = 0
        self._ever_attached = False
        self._last_good_frame_at = 0.0
        self._page_check_at = 0.0
        self._mismatch_logged_at = 0.0
        self._error_logged_at = 0.0
        self._last_refit_at = 0.0
        self._refit_pending = False
        self._recovering = False
        self._last_recover_at = 0.0
        self._recover_task = None
        self._closed = False

    # --- launch / attach ------------------------------------------------------

    def start_browser(self):
        if self._recovering or self._closed:
            return
        if self.page is not None and not self.page.is_closed():
            if self._child_attached:
                return
            self.run_in_loop(self._attach_browser_window_async())
            return
        self.run_in_loop(self._start_browser_async())

    async def _start_browser_async(self):
        from playwright.async_api import async_playwright

        if self.exit_event.is_set():
            return
        width, height = self._size
        exe = find_browser_exe(self.config.get('channels'))
        if not exe:
            raise Exception('未找到可用的浏览器（Edge/Chrome）')
        profile = os.path.join(os.getcwd(), 'cache', 'child_session_browser')
        os.makedirs(profile, exist_ok=True)
        devtools_file = os.path.join(profile, 'DevToolsActivePort')
        try:
            os.remove(devtools_file)
        except OSError:
            pass
        args = [
            f'--user-data-dir={profile}',
            '--remote-debugging-port=0',
            f'--window-size={width},{height + 140}',
            '--force-device-scale-factor=1',
            '--high-dpi-support=1',
            '--disable-infobars',
            '--disable-background-timer-throttling',
            '--disable-backgrounding-occluded-windows',
            '--disable-renderer-backgrounding',
            '--disable-features=CalculateNativeWinOcclusion',
            '--no-first-run',
            '--no-default-browser-check',
        ]
        args.extend(self.config.get('args', []))
        url = self.config.get('url')
        if url:
            args.append(url)

        loop = asyncio.get_running_loop()
        reply = await loop.run_in_executor(
            None, lambda: self.client.call('start_browser', exe=exe, args=args))
        logger.info(f'child session browser launch: {reply}')

        port = None
        deadline = time.time() + 40
        while time.time() < deadline and not self.exit_event.is_set():
            if os.path.exists(devtools_file):
                try:
                    with open(devtools_file, 'r', encoding='utf-8', errors='ignore') as f:
                        lines = f.read().splitlines()
                    if lines and lines[0].strip().isdigit():
                        port = int(lines[0].strip())
                        break
                except OSError:
                    pass
            await asyncio.sleep(0.2)
        if not port:
            raise Exception('子会话浏览器启动超时（未拿到调试端口）')

        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.connect_over_cdp(
            f'http://127.0.0.1:{port}', timeout=20000)
        context = self.browser.contexts[0] if self.browser.contexts else None
        if context is None:
            context = await self.browser.new_context(
                viewport={'width': width, 'height': height}, device_scale_factor=1)

        self.page = None
        pages = list(context.pages)
        if url:
            for p in pages:
                try:
                    if p.url.rstrip('/') == url.rstrip('/'):
                        self.page = p
                        logger.info(f'reusing child-session page with URL: {p.url}')
                        break
                except Exception:
                    pass
        if self.page is None:
            self.page = pages[0] if pages else await context.new_page()
            if url and 'about:blank' in (self.page.url or ''):
                try:
                    await self.page.goto(url, wait_until='domcontentloaded', timeout=15000)
                except Exception as error:
                    logger.warning(f'child session page.goto failed, continuing: {error}')

        try:
            reply = await loop.run_in_executor(
                None, lambda: self.client.call('fit_viewport', width=width, height=height))
            logger.info(f'child session fit_viewport: {reply}')
        except Exception as error:
            logger.warning(f'child session fit_viewport failed: {error}')

        await self._attach_browser_window_async()

    async def _attach_browser_window_async(self):
        try:
            await self.page.bring_to_front()
        except Exception as error:
            logger.debug(f'child session bring_to_front failed: {error}')
        await self._enable_page_focus()
        await self._install_page_guard()
        self._child_attached = True
        self._ever_attached = True
        logger.info(f'child session browser attached, viewport {self._size}')

    async def _install_page_guard(self):
        try:
            await self.page.evaluate(page_guard.INSTALL_JS)
        except Exception as error:
            logger.debug(f'child session page guard install failed: {error}')

    # --- frames / state -------------------------------------------------------

    def _target_size(self):
        resolution = (self.config or {}).get('resolution')
        if resolution and len(resolution) == 2:
            return int(resolution[0]), int(resolution[1])
        return self._size

    def _page_state(self):
        """'alive' or 'closed'; a dead CDP connection counts as closed."""
        page = self.page
        if page is None:
            return 'closed'
        try:
            return 'closed' if page.is_closed() else 'alive'
        except Exception:
            return 'closed'

    def _page_alive(self, now):
        if self.page is None:
            return False
        if now - self._page_check_at < 1.0:
            return True
        self._page_check_at = now
        return self._page_state() == 'alive'

    def _log_frame_error(self, message, now):
        if now - self._error_logged_at >= FRAME_ERROR_LOG_INTERVAL:
            self._error_logged_at = now
            logger.debug(f'child session frame failed: {message}')

    def _maybe_recover(self, now, page_closed=False):
        """Relaunch the child-session browser when it stopped delivering frames.

        A live page only needs patience: Windows Graphics Capture restarts itself after
        10 s without frames. A closed page or a dead CDP link will never come back on
        its own, so launch the browser again through the agent and re-attach.
        """
        if self._recovering or self.exit_event.is_set() or not self._ever_attached:
            return
        if now - self._last_recover_at < RECOVER_COOLDOWN_SECONDS:
            return
        if page_closed:
            quiet = now - self._last_good_frame_at if self._last_good_frame_at else RECOVER_PAGE_CLOSED_SECONDS
            if quiet >= RECOVER_PAGE_CLOSED_SECONDS:
                self._schedule_recover(now)
            return
        quiet = now - self._last_good_frame_at if self._last_good_frame_at else RECOVER_AFTER_SECONDS
        if quiet < RECOVER_AFTER_SECONDS:
            return
        if self._page_state() == 'alive' and quiet < RECOVER_AFTER_SECONDS * 2:
            return
        self._schedule_recover(now)

    def _schedule_recover(self, now):
        if self._closed or self.exit_event.is_set():
            return
        self._recovering = True
        self._last_recover_at = now
        self._child_attached = False
        logger.warning('child session browser is not delivering frames; reconnecting')

        async def _recover():
            try:
                try:
                    await self._close_async()
                except Exception as e:
                    logger.debug(f'child session recover close failed: {e}')
                if self._closed or self.exit_event.is_set():
                    return
                await self._start_browser_async()
                if self._closed or self.exit_event.is_set():
                    try:
                        await self._close_async()
                    except Exception:
                        pass
                    return
                logger.info('child session browser reconnected')
            except Exception as e:
                logger.warning(f'child session browser reconnect failed: {e}')
            finally:
                self._recovering = False

        def _start():
            if self._closed:
                self._recovering = False
                return
            self._recover_task = self.loop.create_task(_recover())

        try:
            if self.loop.is_running():
                self.loop.call_soon_threadsafe(_start)
            else:
                self._recovering = False
        except Exception as e:
            self._recovering = False
            logger.warning(f'child session reconnect schedule failed: {e}')

    def close(self):
        """Stop the capture: cancel an in-flight reconnect so it cannot race the close."""
        self._closed = True
        self._recovering = False
        task = self._recover_task
        self._recover_task = None
        if task is not None and not task.done() and self.loop.is_running():
            try:
                self.loop.call_soon_threadsafe(task.cancel)
            except Exception:
                pass
        super().close()

    def _on_viewport_mismatch(self, width, height, target_w, target_h, now):
        if now - self._mismatch_logged_at >= MISMATCH_LOG_INTERVAL:
            self._mismatch_logged_at = now
            logger.warning(f'child session frame is {width}x{height}, expected {target_w}x{target_h}; '
                           f'refitting the browser viewport')
        if self._refit_pending or now - self._last_refit_at < REFIT_COOLDOWN_SECONDS:
            return
        self._refit_pending = True
        self._last_refit_at = now

        def _refit():
            try:
                reply = self.client.try_call('fit_viewport', width=target_w, height=target_h)
                if reply is not None:
                    logger.info(f'child session viewport refit: {reply}')
            except Exception as e:
                logger.debug(f'child session viewport refit failed: {e}')
            finally:
                self._refit_pending = False

        threading.Thread(target=_refit, daemon=True, name='ChildSessionViewportRefit').start()

    def do_get_frame_wait(self, timeout):
        if self.exit_event.is_set():
            logger.info('ChildSessionBrowserCaptureMethod exit_event is set')
            self.close()
            return None
        now = time.monotonic()
        if not self._page_alive(now):
            self._maybe_recover(now, page_closed=True)
            return None
        if not self._child_attached:
            self._maybe_recover(now)
            return None
        try:
            frame = self.client.frame()
        except AgentError as e:
            message = str(e)
            self._log_frame_error(message, now)
            # The agent looked for the browser window and there is none: the browser
            # exited or crashed (or a restarted agent never launched it), so relaunch
            # it without waiting for the full stale-frame timeout.
            self._maybe_recover(now, page_closed='browser window not found' in message)
            return None
        if frame is None:
            return None
        height, width = frame.shape[:2]
        target_w, target_h = self._target_size()
        if width != target_w or height != target_h:
            # Never feed wrong-sized frames to the tasks (templates assume the configured
            # resolution); the agent watchdog and this refit both restore the viewport.
            self._on_viewport_mismatch(width, height, target_w, target_h, now)
            return None
        self._last_good_frame_at = time.monotonic()
        self.latest_frame = frame
        return frame

    def connected(self):
        return bool(self._page_alive(time.monotonic())
                    and self._child_attached and self.client is not None)

    def get_abs_cords(self, x, y):
        return x, y

    # --- close ----------------------------------------------------------------

    async def _close_async(self):
        try:
            self.client.try_call('close_browser')
        except Exception as e:
            logger.debug(f'child session close_browser failed: {e}')
        try:
            if self.browser is not None:
                await self.browser.close()
        except Exception as e:
            logger.debug(f'child session browser close failed: {e}')
        try:
            if self.playwright is not None:
                await self.playwright.stop()
        except Exception as e:
            logger.debug(f'child session playwright stop failed: {e}')
        self.page = None
        self.browser = None
        self.playwright = None
        self._child_attached = False
