"""运行时悬浮窗：任务运行时把主窗口收进托盘，屏幕上只留一个小悬浮窗。

主窗口（KitWindow）的几何会被 ok_config 记住，还有 Mica 背景和懒加载页面，直接缩
成小条会破坏它原本的位置尺寸；所以这里另起一个独立的无边框置顶小窗，只读
``task.info`` 和 executor 状态，不碰主窗口布局。和幽灵模式开关一样，用
monkey-patch 挂到 MainWindow / RunBar 上，由 src/globals.py 随应用启动安装。

默认行为：
- 有一次性任务在跑（或排队 / 等启动）→ 显示悬浮窗并隐藏主窗口；
- 任务停止 / 结束 → 隐藏悬浮窗并恢复主窗口；
- 点「主界面」→ 恢复主窗口并定位到当前任务，本轮任务内不再自动收起；
- 运行栏的「悬浮窗 开/关」可整体关闭该功能；开关、展开状态、窗口位置都存在
  configs/floating_hud.json。
"""

import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QVBoxLayout, QWidget)

from ok import Logger, og
from ok.ui.qt.Communicate import communicate
from ok.util.config import Config

logger = Logger.get_logger(__name__)

TICK_MS = 300
WIDTH = 460
MAX_INFO_ROWS = 6
INFO_EXCLUDE = ('Log', 'Warning', 'Error')
DEFAULT_CONFIG = {'enabled': True, 'expanded': False, 'x': -1, 'y': -1}
TONE_COLORS = {
    'running': '#22c55e',
    'paused': '#f59e0b',
    'pending': '#3b82f6',
    'error': '#ef4444',
}
MESSAGE_COLORS = {'error': '#dc2626', 'warning': '#b45309', 'log': '#444444'}

_controller = None


def _tr(text):
    app = getattr(og, 'app', None)
    if app is not None:
        try:
            return app.tr(text)
        except Exception:
            pass
    return text


def _set_font(widget, pixel_size, bold=False):
    font = widget.font()
    font.setPixelSize(pixel_size)
    if bold:
        font.setWeight(QFont.Weight.DemiBold)
    widget.setFont(font)


def _browser_config():
    config = getattr(og, 'config', None) or {}
    browser = config.get('browser')
    return browser if isinstance(browser, dict) else None


def _ghost_is_on():
    browser = _browser_config()
    try:
        from src.ghost_mode import ghost_enabled
        return bool(ghost_enabled(browser))
    except Exception:
        return bool((browser or {}).get('ghost_mode'))


def _active_task(executor, start_controller):
    """返回 (当前任务, 是否在等待启动游戏)；没有活动任务时返回 (None, False)。

    只认一次性任务（onetime_tasks）：触发类任务跑起来时不该收起主窗口。
    """
    if executor is None:
        return None, False
    onetime = getattr(executor, 'onetime_tasks', None) or []
    current = getattr(executor, 'current_task', None)
    if (current is not None and current in onetime
            and (getattr(current, 'enabled', False) or getattr(current, 'paused', False))):
        return current, False
    is_pending = getattr(start_controller, 'is_task_pending', None)
    if callable(is_pending):
        for task in onetime:
            try:
                if is_pending(task):
                    return task, True
            except Exception:
                pass
    for task in onetime:
        if getattr(task, 'enabled', False):
            return task, False
    return None, False


def _build_snapshot(task, pending, executor):
    info = dict(getattr(task, 'info', None) or {})
    enabled = bool(getattr(task, 'enabled', False))
    paused = enabled and bool(getattr(task, 'paused', False))
    running = enabled and bool(getattr(task, 'running', False))
    started = getattr(task, 'start_time', 0) or 0
    error = info.get('Error')
    warning = info.get('Warning')
    log = info.get('Log')

    if paused:
        tone = 'paused'
    elif error:
        tone = 'error'
    elif running:
        tone = 'running'
    else:
        tone = 'pending'

    elapsed = ''
    if pending:
        elapsed = _tr('等待启动…')
    elif started:
        from ok.ui.qt.shell.run_bar import format_elapsed
        elapsed = format_elapsed(time.time() - started)

    # 日志/信息值是运行时数据，不做翻译：app.tr 会把每个新字符串记进待翻译集合，
    # 长跑时每帧都塞新日志只会白白占用内存。
    if error:
        message = (str(error), 'error')
    elif warning:
        message = (str(warning), 'warning')
    elif log:
        message = (str(log), 'log')
    else:
        message = None

    rows = []
    for key, value in info.items():
        if key in INFO_EXCLUDE:
            continue
        rows.append((_tr(str(key)), str(value)))

    queued = 0
    for other in getattr(executor, 'onetime_task_queue', None) or []:
        if other is not task and getattr(other, 'enabled', False):
            queued += 1

    return {
        'name': _tr(getattr(task, 'name', '') or ''),
        'elapsed': elapsed,
        'tone': tone,
        'paused': paused,
        'can_pause': enabled and not pending,
        'rows': rows,
        'message': message,
        'queued': queued,
    }


class FloatingHudWindow(QWidget):
    """无边框置顶小窗：状态点 + 任务名 + 耗时 + 暂停/停止/幽灵/详情/主界面。"""

    pause_clicked = Signal()
    stop_clicked = Signal()
    ghost_clicked = Signal()
    expand_clicked = Signal()

    def __init__(self, config):
        super().__init__(None)
        self.config = config
        self._drag_offset = None
        self._expanded = bool(config.get('expanded', False))
        self._ghost_on = None
        self._tone = None
        self._rows = None
        self._message = None
        self._name = None
        self._elapsed = None
        self._paused = None
        self._queued = None
        self._can_pause = None
        self._has_details = False
        self._details_shown = False

        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setObjectName('dnaFloatingHud')
        self.setFixedWidth(WIDTH)
        self._build_ui()
        self._apply_style()

    def paintEvent(self, _event):
        # 半透明窗口上靠 QSS 画顶层圆角底色在 Windows 上不稳定，直接自绘白底。
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setBrush(QColor(255, 255, 255, 245))
        painter.setPen(QPen(QColor(0, 0, 0, 45), 1))
        painter.drawRoundedRect(rect, 10, 10)
        painter.end()

    # --- layout ---------------------------------------------------------------

    def _make_button(self, text, tooltip, slot):
        button = QPushButton(_tr(text), self)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setToolTip(_tr(tooltip))
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        _set_font(button, 12)
        button.clicked.connect(slot)
        return button

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 7, 8, 8)
        root.setSpacing(4)

        header = QHBoxLayout()
        header.setSpacing(6)
        self.dot = QLabel(self)
        self.dot.setFixedSize(10, 10)
        self.task_label = QLabel(self)
        self.task_label.setObjectName('hudTask')
        _set_font(self.task_label, 13, bold=True)
        self.task_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.elapsed_label = QLabel(self)
        self.elapsed_label.setObjectName('hudElapsed')
        _set_font(self.elapsed_label, 12)

        self.pause_button = self._make_button('暂停', '暂停任务', self.pause_clicked.emit)
        self.stop_button = self._make_button('停止', '停止任务', self.stop_clicked.emit)
        self.ghost_button = self._make_button(
            '幽灵 关', '幽灵模式：把云游戏窗口移到屏幕外，桌面看不到但抓帧和点击继续（约 2 秒内生效）',
            self.ghost_clicked.emit)
        self.detail_button = self._make_button('详情', '展开/收起任务信息', self._toggle_details)
        self.expand_button = self._make_button('主界面', '收起悬浮窗，显示主窗口', self.expand_clicked.emit)

        header.addWidget(self.dot)
        header.addWidget(self.task_label, 1)
        header.addWidget(self.elapsed_label)
        header.addWidget(self.pause_button)
        header.addWidget(self.stop_button)
        header.addWidget(self.ghost_button)
        header.addWidget(self.detail_button)
        header.addWidget(self.expand_button)
        root.addLayout(header)

        self.details = QWidget(self)
        details_layout = QVBoxLayout(self.details)
        details_layout.setContentsMargins(16, 2, 2, 0)
        details_layout.setSpacing(2)
        self.info_layout = QVBoxLayout()
        self.info_layout.setContentsMargins(0, 0, 0, 0)
        self.info_layout.setSpacing(2)
        details_layout.addLayout(self.info_layout)
        self.message_label = QLabel(self.details)
        self.message_label.setObjectName('hudMessage')
        _set_font(self.message_label, 12)
        self.message_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        details_layout.addWidget(self.message_label)
        self.details.setVisible(False)
        root.addWidget(self.details)

    def _apply_style(self):
        self.setStyleSheet("""
            QLabel#hudTask { color: #111111; }
            QLabel#hudElapsed { color: #555555; }
            QLabel#hudInfoKey { color: #666666; }
            QLabel#hudInfoValue { color: #111111; }
            QLabel#hudMessage { color: #444444; }
            QPushButton {
                color: #111111;
                background-color: rgba(0, 0, 0, 18);
                border: none;
                border-radius: 6px;
                padding: 3px 8px;
            }
            QPushButton:hover { background-color: rgba(0, 0, 0, 38); }
            QPushButton:pressed { background-color: rgba(0, 0, 0, 60); }
            QPushButton[ghost_on="true"] { background-color: #fde68a; color: #92400e; }
            QPushButton[ghost_on="true"]:hover { background-color: #fcd34d; }
            QPushButton:disabled { color: rgba(0, 0, 0, 90); background-color: rgba(0, 0, 0, 10); }
        """)

    # --- state ----------------------------------------------------------------

    def set_ghost_enabled(self, enabled):
        """刷新幽灵模式按钮；运行栏和悬浮窗任一处切换后，两边都靠轮询同步过来。"""
        enabled = bool(enabled)
        if self._ghost_on is enabled:
            return
        self._ghost_on = enabled
        self.ghost_button.setText(_tr('幽灵 开') if enabled else _tr('幽灵 关'))
        self.ghost_button.setProperty('ghost_on', enabled)
        self.ghost_button.style().unpolish(self.ghost_button)
        self.ghost_button.style().polish(self.ghost_button)

    def update_state(self, state):
        """按快照刷新界面；只重绘发生变化的部件，避免每次计时刷新都重建控件。"""
        layout_changed = False

        if state['name'] != self._name or state['queued'] != self._queued:
            self._name = state['name']
            self._queued = state['queued']
            text = state['name']
            if state['queued'] > 0:
                text = f"{text}  +{state['queued']}"
            self.task_label.setToolTip(state['name'])
            self.task_label.setText(self._elide(text, self.task_label, 140))
            layout_changed = True

        if state['elapsed'] != self._elapsed:
            self._elapsed = state['elapsed']
            self.elapsed_label.setText(state['elapsed'])
            layout_changed = True

        if state['tone'] != self._tone:
            self._tone = state['tone']
            color = TONE_COLORS.get(state['tone'], TONE_COLORS['pending'])
            self.dot.setStyleSheet(f'background-color: {color}; border-radius: 5px;')

        if state['paused'] != self._paused or state['can_pause'] != self._can_pause:
            self._paused = state['paused']
            self._can_pause = state['can_pause']
            self.pause_button.setVisible(bool(state['can_pause']))
            if state['paused']:
                self.pause_button.setText(_tr('继续'))
                self.pause_button.setToolTip(_tr('继续任务'))
            else:
                self.pause_button.setText(_tr('暂停'))
                self.pause_button.setToolTip(_tr('暂停任务'))
            layout_changed = True

        rows = state['rows']
        if rows != self._rows:
            self._rows = rows
            self._rebuild_info(rows)
            layout_changed = True

        if state['message'] != self._message:
            self._message = state['message']
            if state['message'] is not None:
                text, tone = state['message']
                self.message_label.setToolTip(text)
                self.message_label.setStyleSheet(f"color: {MESSAGE_COLORS.get(tone, '#444444')};")
                self.message_label.setText(self._elide(text, self.message_label, WIDTH - 50))
            else:
                self.message_label.setText('')
            layout_changed = True

        has_details = bool(rows) or state['message'] is not None
        if has_details != self._has_details:
            self._has_details = has_details
            self.detail_button.setEnabled(has_details)
            layout_changed = True
        details_visible = self._expanded and self._has_details
        if self._details_shown != details_visible:
            self._details_shown = details_visible
            self.details.setVisible(details_visible)
            layout_changed = True

        if layout_changed and self.isVisible():
            self.adjustSize()
            self._clamp_to_screen()

    def _rebuild_info(self, rows):
        while self.info_layout.count():
            item = self.info_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        content_width = WIDTH - 12 - 8 - 16 - 2
        for key, value in rows[:MAX_INFO_ROWS]:
            row = QWidget(self.details)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(8)
            key_label = QLabel(self._elide(key, row, 170), row)
            key_label.setObjectName('hudInfoKey')
            _set_font(key_label, 12)
            key_label.setToolTip(key)
            value_label = QLabel(row)
            value_label.setObjectName('hudInfoValue')
            _set_font(value_label, 12, bold=True)
            value_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            metrics = QFontMetrics(value_label.font())
            key_width = QFontMetrics(key_label.font()).horizontalAdvance(key_label.text())
            value_width = max(40, content_width - key_width - 8)
            value_label.setText(metrics.elidedText(value, Qt.TextElideMode.ElideRight, value_width))
            value_label.setToolTip(value)
            row_layout.addWidget(key_label)
            row_layout.addWidget(value_label, 1)
            self.info_layout.addWidget(row)
        extra = len(rows) - MAX_INFO_ROWS
        if extra > 0:
            more = QLabel(_tr('… 另有 {count} 项').format(count=extra), self.details)
            more.setObjectName('hudInfoKey')
            _set_font(more, 12)
            self.info_layout.addWidget(more)

    @staticmethod
    def _elide(text, widget, width):
        metrics = QFontMetrics(widget.font())
        return metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(20, int(width)))

    def _toggle_details(self):
        self._expanded = not self._expanded
        self.config['expanded'] = self._expanded
        self.detail_button.setText(_tr('收起') if self._expanded else _tr('详情'))
        self._details_shown = self._expanded and self._has_details
        self.details.setVisible(self._details_shown)
        if self.isVisible():
            self.adjustSize()
            self._clamp_to_screen()

    # --- position & dragging ---------------------------------------------------

    def _config_int(self, key):
        try:
            return int(self.config.get(key, -1))
        except (TypeError, ValueError):
            return -1

    def _clamp_to_screen(self):
        x, y = self._clamped_point(self.x(), self.y())
        if (x, y) != (self.x(), self.y()):
            self.move(x, y)

    def _clamped_point(self, x, y):
        width, height = self.width(), self.height()
        screen = QGuiApplication.screenAt(QPoint(x + width // 2, y + height // 2))
        if screen is None:
            screen = QGuiApplication.primaryScreen()
        if screen is None:
            return x, y
        area = screen.availableGeometry()
        x = max(area.left(), min(x, area.right() - width + 1))
        y = max(area.top(), min(y, area.bottom() - height + 1))
        return x, y

    def show_hud(self):
        self.adjustSize()
        x = self._config_int('x')
        y = self._config_int('y')
        if x >= 0 and y >= 0:
            # 上次的位置可能已经不在这块屏幕上了（换了显示器 / 分辨率），落回默认位置
            center = QPoint(x + self.width() // 2, y + self.height() // 2)
            if QGuiApplication.screenAt(center) is None:
                x = y = -1
        if x < 0 or y < 0:
            screen = QGuiApplication.primaryScreen()
            area = screen.availableGeometry()
            x = area.right() - self.width() - 15
            y = area.top() + 15
        x, y = self._clamped_point(x, y)
        self.move(x, y)
        self.show()
        self.raise_()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = None
            self._clamp_to_screen()
            self.config['x'] = self.x()
            self.config['y'] = self.y()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._has_details:
            self._toggle_details()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class FloatingHudController:
    """驱动悬浮窗：跟踪当前任务、自动收起/恢复主窗口、转发按钮操作。"""

    def __init__(self, main_window, config=None):
        self.main_window = main_window
        self.config = config or Config('floating_hud', dict(DEFAULT_CONFIG))
        app = QApplication.instance()
        if app is not None:
            # 主窗口 hide() 后不能因为“最后一个窗口被隐藏”而退出应用
            app.setQuitOnLastWindowClosed(False)
        self.window = FloatingHudWindow(self.config)
        self.window.pause_clicked.connect(self._toggle_pause)
        self.window.stop_clicked.connect(self._stop_task)
        self.window.ghost_clicked.connect(self._toggle_ghost)
        self.window.expand_clicked.connect(self._expand)
        self._suppressed = False
        self._main_hidden = False
        self._closed = False
        self._fail_count = 0
        try:
            communicate.quit.connect(self.dispose)
        except Exception:
            pass
        self.timer = QTimer(main_window)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    @property
    def enabled(self):
        return bool(self.config.get('enabled', True))

    def set_enabled(self, value):
        value = bool(value)
        self.config['enabled'] = value
        if not value:
            self._hide_hud()
            self._restore_main()
        else:
            self._suppressed = False
            self._tick()

    def _current(self):
        executor = getattr(og, 'executor', None)
        controller = getattr(getattr(og, 'app', None), 'start_controller', None)
        return _active_task(executor, controller)

    def _hide_hud(self):
        try:
            if self.window.isVisible():
                self.window.hide()
        except RuntimeError:
            pass

    def _restore_main(self):
        main = self.main_window
        if self._main_hidden and main is not None:
            try:
                main.bring_to_front()
            except Exception as e:
                logger.warning(f'恢复主窗口失败: {e}')
        self._main_hidden = False

    def _tick(self):
        if self._closed:
            return
        try:
            self._do_tick()
            self._fail_count = 0
        except RuntimeError as e:
            # 主窗口销毁后定时器/控件会抛 RuntimeError，此时安静退出即可
            if 'already deleted' in str(e) or 'wrapped C/C++ object' in str(e):
                self.dispose()
                return
            self._count_failure(e)
        except Exception as e:
            self._count_failure(e)

    def _count_failure(self, error):
        self._fail_count += 1
        if self._fail_count == 1 or self._fail_count % 100 == 0:
            logger.warning(f'悬浮窗刷新失败（连续第 {self._fail_count} 次）: {error}')

    def _do_tick(self):
        main = self.main_window
        if main is None:
            return
        exit_event = getattr(main, 'exit_event', None)
        if exit_event is not None and exit_event.is_set():
            self.dispose()
            return
        if not self.enabled:
            self._hide_hud()
            self._restore_main()
            return
        self.window.set_ghost_enabled(_ghost_is_on())
        executor = getattr(og, 'executor', None)
        controller = getattr(getattr(og, 'app', None), 'start_controller', None)
        task, pending = _active_task(executor, controller)
        if task is None:
            self._suppressed = False
            self._hide_hud()
            self._restore_main()
            return
        if self._suppressed:
            self._hide_hud()
            return
        self.window.update_state(_build_snapshot(task, pending, executor))
        main_visible = main.isVisible()
        if not self.window.isVisible():
            if main_visible:
                main.hide()
                self._main_hidden = True
            self.window.show_hud()
        elif main_visible and not self._main_hidden:
            # 用户自己从托盘重新打开了主窗口：收起悬浮窗，本轮不再自动隐藏
            self._suppressed = True
            self._hide_hud()

    def _toggle_pause(self):
        task, pending = self._current()
        if task is None or pending or not getattr(task, 'enabled', False):
            return
        try:
            if task.paused:
                task.unpause()
            else:
                task.pause()
        except Exception as e:
            logger.warning(f'悬浮窗暂停/继续失败: {e}')
        QTimer.singleShot(0, self._tick)

    def _toggle_ghost(self):
        """和运行栏的幽灵模式开关改同一份状态；只在内存里改，重启回到默认值。"""
        browser = _browser_config()
        value = not _ghost_is_on()
        try:
            from src.ghost_mode import set_ghost_enabled
            set_ghost_enabled(value)
        except Exception as e:
            logger.warning(f'悬浮窗切换幽灵模式失败: {e}')
            return
        if browser is not None:
            browser['ghost_mode'] = value
        self.window.set_ghost_enabled(value)
        logger.info(f"悬浮窗切换幽灵模式：{'开启' if value else '关闭'}，约 2 秒内生效")
        QTimer.singleShot(0, self._tick)

    def _stop_task(self):
        task, _pending = self._current()
        if task is None:
            return
        try:
            from ok.ui.qt.tasks.tasks_page import stop_task
            stop_task(task)
        except Exception as e:
            logger.warning(f'悬浮窗停止任务失败: {e}')
        QTimer.singleShot(0, self._tick)

    def _expand(self):
        task, _pending = self._current()
        self._suppressed = True
        self._hide_hud()
        main = self.main_window
        if main is None:
            return
        try:
            if task is not None:
                main.show_task(task)
        except Exception as e:
            logger.warning(f'展开主窗口时定位任务失败: {e}')
        self._main_hidden = False
        try:
            main.bring_to_front()
        except Exception as e:
            logger.warning(f'恢复主窗口失败: {e}')

    def dispose(self, *_args):
        if self._closed:
            return
        self._closed = True
        global _controller
        if _controller is self:
            _controller = None
        try:
            communicate.quit.disconnect(self.dispose)
        except Exception:
            pass
        try:
            self.timer.stop()
        except Exception:
            pass
        try:
            self.window.close()
            self.window.deleteLater()
        except Exception:
            pass


# --- installation ---------------------------------------------------------------

def _hud_enabled():
    if _controller is not None:
        return _controller.enabled
    return True


def _paint(button):
    enabled = _hud_enabled()
    if getattr(button, '_hud_on', None) is enabled:
        return
    button._hud_on = enabled
    button.setText(_tr('悬浮窗 开') if enabled else _tr('悬浮窗 关'))
    button.setProperty('variant', 'tonal' if enabled else 'secondary')
    button.style().unpolish(button)
    button.style().polish(button)


def attach_hud_toggle(run_bar):
    """把「悬浮窗」开关插到运行栏（幽灵模式开关右边）。"""
    from ok.ui.qt.kit.buttons import Button

    layout = run_bar.layout()
    if layout is None:
        return None
    button = Button(_tr('悬浮窗 开'), variant='tonal', size='small', parent=run_bar)
    button.setToolTip(_tr('任务运行时把主窗口收进托盘，只留一个小悬浮窗显示任务状态和暂停/停止按钮'))

    def _toggle():
        controller = _controller
        if controller is None:
            logger.info('悬浮窗尚未就绪')
            return
        value = not controller.enabled
        controller.set_enabled(value)
        _paint(button)
        logger.info(f"悬浮窗{'已开启' if value else '已关闭'}")

    button.clicked.connect(_toggle)
    layout.insertWidget(3, button)
    run_bar.hud_button = button
    _paint(button)
    return button


def install_floating_hud():
    """给 MainWindow / RunBar 打补丁；重复调用安全。"""
    global _controller
    from ok.ui.qt.MainWindow import MainWindow
    from ok.ui.qt.shell.run_bar import RunBar

    app = QApplication.instance()
    if app is not None:
        app.setQuitOnLastWindowClosed(False)

    if not getattr(MainWindow, '_dna_floating_hud_installed', False):
        # 每个补丁用各自的原函数变量名：共用同名局部变量会被闭包串台，
        # MainWindow.__init__ 会调到 RunBar 的原构造函数。
        original_main_init = MainWindow.__init__

        def _init(self, *args, **kwargs):
            original_main_init(self, *args, **kwargs)
            try:
                global _controller
                old = getattr(self, '_dna_floating_hud', None)
                if old is not None:
                    old.dispose()
                _controller = FloatingHudController(self)
                self._dna_floating_hud = _controller
            except Exception as e:  # 不能因为悬浮窗拖垮主界面
                logger.warning(f'悬浮窗初始化失败: {e}')

        original_dispose = MainWindow.dispose

        def _dispose(self):
            controller = getattr(self, '_dna_floating_hud', None)
            if controller is not None:
                controller.dispose()
                self._dna_floating_hud = None
            original_dispose(self)

        MainWindow.__init__ = _init
        MainWindow.dispose = _dispose
        MainWindow._dna_floating_hud_installed = True
        logger.info('运行时悬浮窗已安装')

    if not getattr(RunBar, '_dna_floating_hud_installed', False):
        original_run_bar_init = RunBar.__init__

        def _run_bar_init(self, *args, **kwargs):
            original_run_bar_init(self, *args, **kwargs)
            try:
                attach_hud_toggle(self)
            except Exception as e:
                logger.warning(f'悬浮窗开关添加失败: {e}')

        original_run_bar_refresh = RunBar.refresh

        def _refresh(self):
            original_run_bar_refresh(self)
            button = getattr(self, 'hud_button', None)
            if button is not None:
                _paint(button)

        RunBar.__init__ = _run_bar_init
        RunBar.refresh = _refresh
        RunBar._dna_floating_hud_installed = True
