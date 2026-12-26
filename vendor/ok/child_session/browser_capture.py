"""Cloud-game browser running inside the child session.

The host keeps the app UI and the tasks; the browser (Edge/Chrome) is launched by the
child-session agent, Playwright connects to it over its DevTools port on localhost, and
frames come from the agent's Windows Graphics Capture of the browser window cropped to
the page viewport.
"""

import asyncio
import os
import time

from ok.child_session.protocol import AgentError
from ok.device.capture_methods.browser import BrowserCaptureMethod
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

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

    # --- launch / attach ------------------------------------------------------

    def start_browser(self):
        if self.page is not None and not self.page.is_closed():
            if self._child_attached:
                return
            self.run_in_loop(self._attach_browser_window_async())
            return
        self.run_in_loop(self._start_browser_async())

    async def _start_browser_async(self):
        from playwright.async_api import async_playwright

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
        self._child_attached = True
        logger.info(f'child session browser attached, viewport {self._size}')

    # --- frames / state -------------------------------------------------------

    def do_get_frame_wait(self, timeout):
        if self.exit_event.is_set():
            logger.info('ChildSessionBrowserCaptureMethod exit_event is set')
            self.close()
            return None
        if self.page is None:
            return None
        if not self._child_attached:
            return None
        try:
            frame = self.client.frame()
        except AgentError as e:
            logger.debug(f'child session frame failed: {e}')
            return None
        if frame is not None:
            self.latest_frame = frame
        return frame

    def connected(self):
        return bool(self.page is not None and not self.page.is_closed()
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
