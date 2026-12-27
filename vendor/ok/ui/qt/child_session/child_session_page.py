"""The 子会话 (child session) page: run the cloud-game browser in a nested Windows
session, so the game, screen capture and input never touch the user's own mouse and
keyboard.

Port of ok-script's child-session page adapted for the cloud-game browser: the agent
launches Edge/Chrome inside the child session, the host connects Playwright over its
DevTools port and receives frames from the agent.
"""

import threading
import time

import shiboken6
from PySide6.QtCore import QEvent, QRect, QTimer, Signal
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLineEdit, QVBoxLayout, QWidget

from ok.child_session import credentials, host, launcher, runtime, win_api
from ok.ui.qt.child_session.rdp_view import RdpView
from ok.ui.qt.kit.buttons import Button
from ok.ui.qt.kit.cards import SettingGroup, SettingRow
from ok.ui.qt.kit.dialogs import Dialog, confirm
from ok.ui.qt.kit.feedback import Pill, show_toast
from ok.ui.qt.kit.labels import Label
from ok.ui.qt.kit.switch import Switch
from ok.ui.qt.kit.theme import theme
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

REFRESH_MS = 2000
AGENT_TIMEOUT_MS = 150_000
STATE_NOT_STARTED = '未启动'


class AspectView(QWidget):
    """Keeps the session view at the session's aspect ratio, centred in the space it gets."""

    def __init__(self, view: QWidget, width: int, height: int, parent=None):
        super().__init__(parent)
        self.view = view
        self.ratio = width / height if height else 16 / 9
        view.setParent(self)
        self.setMinimumSize(320, 180)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width, height = self.width(), self.height()
        if width / max(height, 1) > self.ratio:
            fit_width, fit_height = round(height * self.ratio), height
        else:
            fit_width, fit_height = width, round(width / self.ratio)
        self.view.setGeometry(QRect((width - fit_width) // 2, (height - fit_height) // 2, fit_width, fit_height))


class ChildSessionPage(QWidget):
    name = '子会话'
    icon = 'monitor'
    add_after_default_tabs = True
    add_after_log = True
    section = 'run'

    status_ready = Signal(dict)
    _launch_failure_ready = Signal(int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('child_session_page')
        try:
            from src.config import config as app_config
        except Exception:
            app_config = {}
        self.child_config = app_config.get('child_session') or {}
        self.browser_config = app_config.get('browser') or {}
        self.resolution = self.child_config.get('resolution', host.DEFAULT_RESOLUTION)
        self.project = host.project_dir()
        self.settings = host.settings()
        self._used_saved_password = False
        self._tried_passwordless = False
        self._logged_in = False
        self._starting = False
        self._asking_password = False
        self._error_toast = None
        self._agent_launch_error = None
        self._refreshing = False
        self._auto_start_attempted = False
        self._agent_ready = False
        self._agent_lost_count = 0
        self._last_agent_relaunch = 0.0
        self._auto_reconnect_attempts = 0
        self._disposed = False
        self._status = {}
        self._startup_guard = None
        self._autostart_pending = False
        self._agent_responded = False
        self._launch_generation = 0
        self._launcher_generation = None
        self._stopping = False
        self.agent_timeout = QTimer(self)
        self.agent_timeout.setSingleShot(True)
        self.agent_timeout.timeout.connect(self._on_agent_timeout)

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 16)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(10)
        header.addWidget(Label('子会话', 'display', self))
        self.state_pill = Pill(STATE_NOT_STARTED, 'neutral', self)
        header.addWidget(self.state_pill)
        header.addStretch(1)
        self.start_button = Button('启动', 'play', 'primary', parent=self)
        self.start_button.clicked.connect(self.toggle_session)
        header.addWidget(self.start_button)
        root.addLayout(header)

        root.addWidget(Label('在独立的 Windows 子会话里运行云游戏浏览器，任务不会占用你自己的鼠标和键盘。'
                             '子会话启动后，云游戏会自动改在子会话里运行。', 'secondary', self, word_wrap=True))
        self.info_label = Label('', 'body', self, word_wrap=True)
        root.addWidget(self.info_label)

        self.view = RdpView()
        self.view.set_view_only(False)
        self.view.connected.connect(self._on_connected)
        self.view.login_complete.connect(self._on_login_complete)
        self.view.disconnected.connect(self._on_disconnected)
        self.view.logon_error.connect(self._on_logon_error)
        self.aspect_view = AspectView(self.view, *self.resolution, parent=self)
        root.addWidget(self.aspect_view, 1)

        bar = QHBoxLayout()
        self.settings_button = Button('设置', 'gear', 'subtle', size='small', parent=self)
        self.settings_button.clicked.connect(self._toggle_settings)
        bar.addWidget(self.settings_button)
        bar.addStretch(1)
        bar.addWidget(Label('仅观看', 'secondary', self))
        self.view_only_switch = Switch(bool(self.settings.get('view_only', True)), self)
        self.view_only_switch.toggled.connect(self._set_view_only)
        bar.addWidget(self.view_only_switch)
        root.addLayout(bar)

        self.settings_group = SettingGroup()
        self.enable_button = Button('启用', parent=self)
        self.enable_button.clicked.connect(self.enable_child_sessions)
        self.windows_row = self.settings_group.add_row(
            SettingRow('Windows 子会话', '-', self.enable_button))
        self.forget_button = Button('忘记', 'trash', 'subtle', parent=self)
        self.forget_button.clicked.connect(self.forget_password)
        self.password_row = self.settings_group.add_row(SettingRow('已保存的密码', '-', self.forget_button))
        self.elevate_switch = Switch(bool(self.settings.get('elevate', True)), self)
        self.elevate_switch.toggled.connect(lambda on: self._set_setting('elevate', on))
        self.settings_group.add_row(SettingRow(
            '代理以管理员运行', '游戏需要管理员权限时勾选；在子会话里启动不需要再点 UAC。', self.elevate_switch))
        self.auto_start_switch = Switch(bool(self.settings.get('auto_start', True)), self)
        self.auto_start_switch.toggled.connect(lambda on: self._set_setting('auto_start', on))
        self.settings_group.add_row(SettingRow(
            '启动时自动连接', '程序启动时自动登录并启动子会话，不用再手动点「启动」。', self.auto_start_switch))
        self.close_apps_edit = QLineEdit(', '.join(self.settings.get('close_apps') or []), self)
        self.close_apps_edit.editingFinished.connect(self._save_close_apps)
        self.settings_group.add_row(SettingRow(
            '子会话内关闭', '只在子会话里关闭的开机启动程序，逗号分隔。', self.close_apps_edit, control_width=280))
        self.settings_group.setVisible(bool(self.settings.get('settings_open', False)))
        root.addWidget(self.settings_group)

        theme.install(self)
        self.status_ready.connect(self._apply_status)
        self._launch_failure_ready.connect(self._on_agent_launch_failed)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(REFRESH_MS)
        try:
            host.sync_agent_config(self.browser_config)
        except Exception as e:
            logger.error('could not write the child session agent config', e)
        self.refresh()
        # 程序启动后默认自动连接/启动子会话，不用再手动点「启动」。
        QTimer.singleShot(2000, self._auto_start_if_enabled)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._sign_out_on_close)

    def _auto_start_if_enabled(self):
        if self._disposed or self._auto_start_attempted:
            return
        if not self.settings.get('auto_start', True):
            return
        try:
            if self.view.is_connected or self._starting:
                return
            if not win_api.is_enabled():
                logger.info('child session auto start skipped: Windows child session is not enabled')
                return
            self._auto_start_attempted = True
            logger.info('child session auto start')
            self.start_session()
        except Exception as e:
            logger.warning('child session auto start failed', e)

    def _sign_out_on_close(self):
        """关闭 ok-dna（含托盘退出）时一并注销子会话，停掉里面的云游戏浏览器。"""
        if self._disposed or getattr(self, '_signing_out', False):
            return
        self._signing_out = True
        try:
            if not win_api.is_enabled():
                return
            session = win_api.child_session_id()
            agent_alive = runtime.client().try_call('ping') is not None
            if session is None and not agent_alive:
                return
            if host.sign_out_child_session(runtime.client()):
                logger.info('child session signed out on app close')
            runtime.set_ready(False)
        except Exception as e:
            logger.warning(f'child session sign out on close failed: {e}')

    # --- settings -------------------------------------------------------------

    def _set_setting(self, key, value):
        self.settings[key] = value
        host.sync_agent_config(self.browser_config)

    def _save_close_apps(self):
        names = [name.strip() for name in self.close_apps_edit.text().split(',') if name.strip()]
        self._set_setting('close_apps', names)

    def _toggle_settings(self):
        visible = not self.settings_group.isVisible()
        self.settings_group.setVisible(visible)
        self.settings['settings_open'] = visible

    def _set_view_only(self, on):
        self.settings['view_only'] = on
        self._apply_view_only()

    def _apply_view_only(self):
        """View only blocks the host mouse and keyboard, but only once the agent runs:
        until then the user may need to click the agent's UAC prompt in the session."""
        self.view.set_view_only(self.view_only_switch.isChecked() and self._agent_ready)

    # --- status ---------------------------------------------------------------

    def refresh(self):
        if self._disposed:
            return
        if self._refreshing:
            return
        self._refreshing = True
        threading.Thread(target=self._collect_status, args=(self._launch_generation,),
                         daemon=True, name='ChildSessionStatus').start()

    def _collect_status(self, generation: int):
        status = {'generation': generation}
        try:
            status['enabled'] = win_api.is_enabled()
            session = win_api.child_session_id()
            status['session'] = session
            status['state'] = win_api.session_state(session) if session is not None else None
            saved = credentials.load()
            status['saved_user'] = saved[0] if saved else None
            status['agent'] = runtime.client().try_call('window_info')
        except Exception as e:
            logger.error('child session status failed', e)
        finally:
            self.status_ready.emit(status)

    def _set_runtime_ready(self, ready: bool):
        ready = bool(ready)
        if ready == runtime.is_ready():
            return
        runtime.set_ready(ready)
        self._restart_device()

    def _restart_device(self):
        """Re-create the browser capture so the cloud game follows the child session state."""
        try:
            from ok import og
            executor = getattr(og, 'executor', None)
            if executor is not None and getattr(executor, 'current_task', None) is not None:
                return
            device_manager = getattr(og, 'device_manager', None)
            if device_manager is not None:
                device_manager.start()
        except Exception as e:
            logger.warning(f'child session device restart failed: {e}')

    def _apply_status(self, status):
        self._refreshing = False
        if self._disposed or status.get('generation', self._launch_generation) != self._launch_generation:
            return
        self._status = status
        info = status.get('agent')
        session = status.get('session')
        if info:
            self._agent_lost_count = 0
        elif self.view.is_connected and self._logged_in and not self._stopping and not self._disposed:
            # 子会话还连着、任务可能正在跑，代理却不响应了（异常退出/被结束）：
            # 隔几次轮询确认后自动把代理重新拉进子会话，不用人工重新点「启动」。
            self._agent_lost_count += 1
            now = time.monotonic()
            if self._agent_lost_count >= 3 and now - self._last_agent_relaunch >= 15:
                logger.warning('child session agent stopped responding; relaunching it')
                self._last_agent_relaunch = now
                self._launch_generation += 1
                self._agent_responded = False
                self._launcher_generation = None
                self._agent_launch_error = None
                self._start_agent_launcher()
        self._agent_ready = bool(info) and (info.get('elevated') or not self.settings.get('elevate', True))
        self._set_runtime_ready(bool(info))
        self._apply_view_only()

        running = self.view.is_connected or self._starting
        self.start_button.setText('停止' if running else '启动')
        self.start_button.set_icon('stop' if running else 'play')
        self.start_button.set_variant('danger' if running else 'primary')
        if self._starting and not self.view.is_connected:
            self.state_pill.setText('启动中')
            self.state_pill.set_tone('accent')
        elif self.view.is_connected and info:
            self._on_agent_response()
            self.state_pill.setText('运行中')
            self.state_pill.set_tone('success')
        elif self.view.is_connected and self._agent_launch_error is None:
            self.state_pill.setText('启动中')
            self.state_pill.set_tone('accent')
        else:
            self.state_pill.setText(STATE_NOT_STARTED)
            self.state_pill.set_tone('neutral')

        parts = []
        if session is not None:
            parts.append(f'会话 {session}')
        if info:
            parts.append('代理：' + ('管理员' if info.get('elevated') else '普通权限'))
            if info.get('exists'):
                parts.append(f'云游戏窗口：{(info.get("title") or "").strip()} {info.get("width")}x{info.get("height")}')
            else:
                parts.append('云游戏：未启动')
        elif session is not None and self._agent_launch_error is None:
            parts.append('代理：启动中...')
        if not status.get('enabled', True):
            parts.append('Windows 子会话未开启，请在设置里启用。')
        self.info_label.setText(' · '.join(parts) or '点「启动」登录子会话。')

        enabled = status.get('enabled')
        self.windows_row.description_label.setText('已启用' if enabled else '未启用（需要管理员权限启用一次）')
        self.enable_button.setVisible(not enabled)
        saved_user = status.get('saved_user')
        self.password_row.description_label.setText(
            f'已为 {saved_user} 保存' if saved_user else '未保存（自动登录）')
        self.forget_button.setEnabled(bool(saved_user))

    # --- actions --------------------------------------------------------------

    def enable_child_sessions(self):
        if not win_api.is_elevated():
            show_toast(self, '启用子会话需要管理员权限，请以管理员身份重新启动本程序后再试。', tone='warning')
            return
        if win_api.enable(True):
            show_toast(self, '已启用 Windows 子会话。', tone='success')
        else:
            show_toast(self, 'Windows 拒绝启用子会话。', tone='danger')
        self.refresh()

    def _clear_error_toast(self):
        toast = self._error_toast
        self._error_toast = None
        if toast is not None and shiboken6.isValid(toast):
            try:
                toast.close()
            except RuntimeError:
                pass

    def forget_password(self):
        credentials.forget()
        self._clear_error_toast()
        self.refresh()

    def _ask_password(self):
        """Ask for the password once; the user name is detected. Returns (user, password) or None."""
        user_name = win_api.sign_in_name()
        dialog = Dialog(self, '子会话登录',
                        '请输入你的 Windows 账户密码（不是 PIN）。微软账户请填微软账户密码。'
                        '密码会保存在 Windows 凭据管理器里。',
                        ok_text='登录')
        user = QLineEdit(user_name, dialog.panel)
        user.setReadOnly(True)
        password = QLineEdit(dialog.panel)
        password.setEchoMode(QLineEdit.EchoMode.Password)
        password.setPlaceholderText('密码')
        dialog.body.addWidget(user)
        dialog.body.addWidget(password)
        QTimer.singleShot(0, password.setFocus)
        try:
            if not dialog.exec():
                return None
            if not password.text() and win_api.blank_password_remote_logon_blocked():
                self._show_blank_password_blocked()
                return None
            credentials.save(user_name, password.text())
            return user_name, password.text()
        finally:
            dialog.deleteLater()

    def _show_blank_password_blocked(self):
        self._clear_error_toast()
        self._error_toast = show_toast(
            self, '这个 Windows 账户没有密码，Windows 不允许空密码账户登录子会话。请给账户设置密码后再启动。',
            tone='danger', duration=0)

    def _on_agent_response(self):
        self.agent_timeout.stop()
        self._agent_responded = True
        self._remove_pending_autostart()
        if self._agent_launch_error is not None:
            self._clear_error_toast()
            self._agent_launch_error = None

    def _on_agent_timeout(self):
        self._release_startup_guard()
        if self._starting and not self.view.is_connected:
            self._starting = False
            self._stopping = True
            self.view.disconnect_session()
        if self._agent_launch_error is None:
            self._on_agent_launch_failed(self._launch_generation, '等待子会话代理超时')

    def _prepare_autostart(self):
        try:
            host.install_autostart(self.project)
            self._autostart_pending = True
        except Exception as e:
            logger.warning(f'could not install child-session agent autostart fallback: {e}')

    def _remove_pending_autostart(self):
        if not self._autostart_pending:
            return
        try:
            if host.remove_autostart(self.project):
                self._autostart_pending = False
        except Exception as e:
            logger.warning(f'could not remove child-session autostart shortcut: {e}')

    def _release_startup_guard(self):
        self.agent_timeout.stop()
        self._remove_pending_autostart()
        guard = self._startup_guard
        self._startup_guard = None
        if guard is not None:
            guard.restore()

    def _start_agent_launcher(self):
        generation = self._launch_generation
        if self._disposed or self._launcher_generation == generation or self._agent_responded:
            return
        self._launcher_generation = generation
        self.agent_timeout.start(AGENT_TIMEOUT_MS)
        elevate = bool(self.settings.get('elevate', True))
        threading.Thread(target=self._launch_agent_worker, args=(generation, elevate),
                         daemon=True, name='ChildSessionAgentLaunch').start()

    def _agent_launch_is_current(self, generation: int) -> bool:
        return not self._disposed and generation == self._launch_generation

    def _wait_for_child_session_id(self, generation: int):
        deadline = time.monotonic() + 20.0
        while time.monotonic() < deadline:
            if not self._agent_launch_is_current(generation):
                return None
            session_id = win_api.child_session_id()
            if session_id is not None:
                return session_id
            time.sleep(0.4)
        return None

    def _report_agent_launch_failure(self, generation: int, message: str):
        if self._agent_launch_is_current(generation):
            self._launch_failure_ready.emit(generation, message)

    def _launch_agent_worker(self, generation: int, elevate: bool):
        try:
            session_id = self._wait_for_child_session_id(generation)
            if session_id is None:
                self._report_agent_launch_failure(generation, '等待子会话超时')
                return
            if runtime.client().try_call('ping') is not None:
                logger.info(f'child session {session_id} agent already running')
                return
            if not self._agent_launch_is_current(generation) or self._agent_responded:
                return
            ok, msg = launcher.launch_agent_in_session(session_id, self.project, elevate=elevate)
            if ok:
                logger.info(f'child session agent launch: {msg}')
            else:
                logger.warning(f'child session agent launch failed: {msg}')
                self._report_agent_launch_failure(generation, msg)
        except Exception as e:
            logger.error('child session agent launch worker failed', e)
            self._report_agent_launch_failure(generation, str(e))

    def _on_agent_launch_failed(self, generation: int, message: str):
        if not self._agent_launch_is_current(generation) or self._agent_responded or self._agent_launch_error is not None:
            return
        self._agent_launch_error = message
        self.refresh()
        self._clear_error_toast()
        self._error_toast = show_toast(
            self, f'启动子会话代理失败：{message}', tone='warning', duration=8000)

    def start_session(self, ask_password: bool = False):
        """Sign in the child session (or reuse one), launch the agent directly, and show it."""
        if self._disposed or self.view.is_connected or self._starting or self._asking_password:
            return
        window = self.window()
        if window is None or window is self:
            logger.warning('child session start ignored: the page is not in a window yet')
            return
        if not win_api.is_enabled():
            show_toast(self, 'Windows 子会话未启用，请先在设置里启用。', tone='warning')
            self.settings_group.setVisible(True)
            return
        self._clear_error_toast()
        self._agent_launch_error = None
        self._agent_responded = False
        host.sync_agent_config(self.browser_config)
        saved = credentials.load_for_connect()
        if saved is not None and not saved[1] and win_api.blank_password_remote_logon_blocked():
            credentials.forget()
            self._show_blank_password_blocked()
            self.refresh()
            return
        if saved is None and ask_password:
            self._asking_password = True
            try:
                saved = self._ask_password()
            finally:
                self._asking_password = False
            if saved is None or self._disposed:
                return
        self._stopping = False
        self._used_saved_password = saved is not None
        self._tried_passwordless = saved is None
        self._logged_in = False
        self._starting = True
        self._launch_generation += 1
        self._release_startup_guard()
        self._startup_guard = host.StartupAppsLogonGuard()
        logger.info(f'child session start requested (saved_credentials={saved is not None})')
        try:
            user_name, password = saved if saved is not None else (None, None)
            self._prepare_autostart()
            self.agent_timeout.start(AGENT_TIMEOUT_MS)
            self.view.connect_session(*self.resolution, user_name, password)
        except Exception as e:
            self._starting = False
            self._launch_generation += 1
            self._stopping = True
            self._release_startup_guard()
            logger.error('child session start failed', e)
            show_toast(self, f'启动子会话画面失败：{e}', tone='danger')
        self.refresh()

    def stop_session(self):
        """Sign out the child session; this closes the browser running in it."""
        info = self._status.get('agent') or {}
        if info.get('exists') and not confirm(
                self, '停止子会话？', '会关闭子会话里的云游戏。程序退出时子会话也会停止。',
                ok_text='停止', danger=True):
            return
        self._starting = False
        self._stopping = True
        self._launch_generation += 1
        self._release_startup_guard()
        self.view.disconnect_session()
        runtime.set_ready(False)
        if not host.sign_out_child_session(runtime.client()) and win_api.child_session_id() is not None:
            show_toast(self, 'Windows 拒绝注销子会话。', tone='danger')
        logger.info('child session stopped')
        self._restart_device()
        self.refresh()

    def toggle_session(self):
        if self.view.is_connected or self._starting:
            self.stop_session()
        else:
            self.start_session()

    # --- viewer events --------------------------------------------------------

    def _on_connected(self):
        if self._disposed or self._stopping:
            self.view.disconnect_session()
            return
        self._start_agent_launcher()
        self.refresh()

    def _on_login_complete(self):
        if self._disposed or self._stopping or not self.view.is_connected:
            return
        self._starting = False
        self._logged_in = True
        self._auto_reconnect_attempts = 0
        self._agent_lost_count = 0
        self._start_agent_launcher()
        self.refresh()

    def _schedule_auto_reconnect(self):
        """子会话画面在已登录运行中意外断开（RDP 服务重启、会话被踢）时自动重连。"""
        if self._auto_reconnect_attempts >= 5:
            logger.warning('child session viewer repeatedly disconnected; giving up auto reconnect')
            return
        self._auto_reconnect_attempts += 1
        delay = min(3000 * self._auto_reconnect_attempts, 15000)
        logger.info(f'child session viewer dropped; reconnecting in {delay / 1000:g}s '
                    f'(attempt {self._auto_reconnect_attempts})')
        QTimer.singleShot(delay, self._auto_reconnect_if_needed)

    def _auto_reconnect_if_needed(self):
        if self._disposed or self._stopping or getattr(self, '_signing_out', False):
            return
        if self.view.is_connected or self._starting or self._asking_password:
            return
        if not win_api.is_enabled():
            return
        logger.info('child session viewer auto reconnect')
        self.start_session()

    def _on_logon_error(self, code):
        logger.warning(f'child session logon error {code}')

    def _on_disconnected(self, reason):
        was_logged_in = self._logged_in and not self._stopping
        self._launch_generation += 1
        self._agent_responded = False
        self._agent_launch_error = None
        self._release_startup_guard()
        if self._starting and not self._logged_in:
            if self._used_saved_password:
                self._clear_error_toast()
                self._error_toast = show_toast(
                    self, f'登录失败（代码 {reason}）。如果密码改过，请忘记已保存的密码后重新连接。',
                    tone='danger', duration=0,
                    action=('忘记密码', self.forget_password))
            elif self._tried_passwordless:
                self._clear_error_toast()
                self._error_toast = show_toast(
                    self, f'自动登录失败（代码 {reason}），请输入 Windows 账户密码登录。',
                    tone='warning', duration=0,
                    action=('输入密码', lambda: self.start_session(ask_password=True)))
        self._starting = False
        self._logged_in = False
        runtime.set_ready(False)
        self._restart_device()
        self.refresh()
        if (was_logged_in and not self._disposed
                and not getattr(self, '_signing_out', False)):
            self._schedule_auto_reconnect()

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        self.timer.stop()
        self.agent_timeout.stop()
        self._release_startup_guard()
        runtime.set_ready(False)
        try:
            self.view.dispose()
        except Exception:
            pass
