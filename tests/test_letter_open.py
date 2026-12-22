# 自动开密函：图1 列表解析 + 覆盖 do_run 后继承来的状态
#
# 这些用例不依赖真机截图：把 task.ocr 换成"喂一份仿真 OCR 结果"，直接钉住解析逻辑
# （哪一栏、是不是驱离、有没有开完、坐标框怎么划）。真机截图会变、坐标框也会调，
# 但"驱逐不是驱离""密函奖励界面不是列表"这类规则不应该跟着变。
import time
import unittest

from ok.feature.Box import Box
from ok.test.TaskTestCase import TaskTestCase

from src.config import config
from src.dna_ui.Defs import LETTER_BOARD_COLUMN_X, SCREEN_BOX
from src.tasks.fullauto.AutoLetterOpenTask import AutoLetterOpenTask, COLUMN_NAMES


def box(x, y, name, w=60, h=24):
    return Box(x, y, w, h, 0.99, name)


# 图1 列表的仿真 OCR 结果，坐标取自实测截图（1600x900 基准）：
# 角色 持有数35 / 武器 持有数50 / 魔之楔 持有数815，且「驱逐」和「驱离」同屏出现。
BOARD_OCR = [
    box(216, 340, '角色'), box(560, 340, '武器'), box(891, 339, '魔之楔'),
    box(201, 374, '持有数35'), box(545, 375, '持有数50'), box(887, 375, '持有数815'),
    box(204, 439, '当前开放'), box(550, 442, '当前开放'), box(892, 442, '当前开放'),
    box(110, 496, '探险/无尽'), box(322, 496, 'Lv.40'),
    box(108, 559, '调停'), box(452, 561, '驱逐'),
    box(796, 631, '驱离'), box(1009, 631, 'Lv.40'),
]


class TestLetterOpen(TaskTestCase):
    task_class = AutoLetterOpenTask
    config = config

    _PATCHED = ('screen_box', 'draw_boxes', 'ocr', 'in_team', 'move_on_begin',
                'random_walk_tick', 'skill_tick', 'config', 'wait_until', '_click_detected',
                'log_info', 'log_info_notify', 'soundBeep', 'frame_missing',
                'ensure_auto_rounds_off', 'is_letter_board', 'find_start_interface',
                'find_result_again_btn', '_last_slot_logged', '_sim_clock_cache',
                '_schedule_cache', '_picked_slot_key', '_leave_on_slot_switch',
                '_round_clock', '_mode_round_stats',
                '_last_round_seconds', 'simulated_time', 'priority_schedule',
                'get_mihan_rotation')

    def setUp(self):
        # 同一个 task 实例被整个类共用，打了桩要还原，别串到别的用例
        self._saved = {name: getattr(self.task, name) for name in self._PATCHED}
        # 单测不联网：外部密函轮换数据默认没有
        self.task.get_mihan_rotation = lambda *args, **kwargs: None

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(self.task, name, value)
        super().tearDown()

    def stub_board(self, results):
        """把"读整块列表"替换成喂一份固定的 OCR 结果。"""
        self.task.screen_box = lambda name: box(60, 320, name, 1050, 380)
        self.task.draw_boxes = staticmethod(lambda *a, **k: None)
        self.task.ocr = lambda **kw: list(results)
        self.task._board_cache = None
        self.task._board_cache_time = 0

    # ---- 图1 列表解析 ----

    def test_scan_letter_board(self):
        self.stub_board(BOARD_OCR)
        data = self.task.scan_letter_board(force=True)
        self.assertTrue(data['on_board'], '三栏标题 + 当前开放 都在，应该判为列表')
        self.assertEqual(data['counts'], [35, 50, 815], '三栏的持有数要各归各栏')
        self.assertEqual([None if b is None else b.name for b in data['drive_away']],
                         [None, None, '驱离'], '驱离只在魔之楔那栏')

    def test_drive_away_is_not_quzhu(self):
        """「驱逐」和「驱离」是两个任务；按「驱」前缀匹配就会去点错的那个。"""
        self.stub_board([
            box(204, 439, '当前开放'), box(550, 442, '当前开放'), box(892, 442, '当前开放'),
            box(110, 496, '驱逐'), box(452, 559, '驱逐'), box(796, 631, '驱逐'),
        ])
        data = self.task.scan_letter_board(force=True)
        self.assertTrue(data['on_board'])
        self.assertEqual(data['drive_away'], [None, None, None], '驱逐不该被当成驱离')

    def test_letter_reward_screen_is_not_board(self):
        """密函奖励界面同位置也有「持有数」，但它没有三栏标题/当前开放，不能算图1。"""
        self.stub_board([
            box(512, 584, '持有数：'), box(598, 586, '22'),
            box(748, 584, '持有数：'), box(817, 584, '36440'),
            box(977, 584, '持有数：'), box(1045, 584, '36440'),
        ])
        self.assertFalse(self.task.scan_letter_board(force=True)['on_board'])

    def test_column_index_boundaries(self):
        self.assertEqual(len(LETTER_BOARD_COLUMN_X), len(COLUMN_NAMES),
                         '栏目数量要和解析用的名字表对齐')
        self.assertEqual([left for left, _ in LETTER_BOARD_COLUMN_X], [60, 400, 744],
                         '栏目边界是列表 OCR 归属的唯一依据')
        self.assertEqual([AutoLetterOpenTask.column_index(x)
                          for x in (60, 399, 400, 743, 744, 1109, 1110)],
                         [0, 0, 1, 1, 2, 2, None])

    def test_board_is_recognised_with_two_headers(self):
        """只认到两个栏目标题（「当前开放」漏了）也要判成列表。

        实机踩过：OCR 漏掉一个信号时 is_letter_board 一直为假，"回列表"每次都失败，
        在两个界面之间来回空转。
        """
        self.stub_board([box(216, 340, '角色'), box(560, 340, '武器')])
        self.assertTrue(self.task.scan_letter_board(force=True)['on_board'])

    # ---- 空窗期保活 / 只开自己挑的驱离 ----

    # ---- 大世界 -> 委托密函 的导航判据 ----

    def test_scan_main_menu_and_li_li_tile(self):
        """大世界 ESC 菜单：商店/活动 + 底部瓦片同时在，且能定位「历练」。"""
        self.stub_board([
            box(256, 326, '商店', 68, 37), box(502, 326, '活动', 66, 37),
            box(154, 619, '历练', 50, 28), box(136, 987, '委托密函', 86, 27),
        ])
        on_menu, tile = self.task.scan_main_menu()
        self.assertTrue(on_menu)
        self.assertEqual(tile.name, '历练', '点的是左栏第三行那个「历练」瓦片')

    def test_scan_main_menu_rejects_commission_page(self):
        """委托页也有「委托密函」页签，但没有商店/活动瓦片，不能当成主菜单。"""
        self.stub_board([
            box(236, 155, '委托', 56, 31), box(804, 153, '委托密函', 100, 28),
            box(1100, 153, '悬赏委托', 100, 28),
        ])
        on_menu, tile = self.task.scan_main_menu()
        self.assertFalse(on_menu)
        self.assertIsNone(tile)

    def test_scan_commission_tabs_normal_and_daily(self):
        """图3 直接有「委托密函」；图5 先认到「备忘手记」，靠顶部「委托」切回去。"""
        self.stub_board([
            box(236, 155, '委托', 56, 31), box(804, 153, '委托密函', 100, 28),
            box(1100, 153, '悬赏委托', 100, 28),
        ])
        letter_tab, daily_tab = self.task.scan_commission_tabs()
        self.assertEqual(letter_tab.name, '委托密函')
        self.assertIsNone(daily_tab)

        self.stub_board([
            box(260, 165, '入门指南', 102, 34), box(492, 169, '备忘手记', 98, 28),
            box(664, 177, 'D', 26, 25),
        ])
        letter_tab, daily_tab = self.task.scan_commission_tabs()
        self.assertIsNone(letter_tab)
        self.assertIn(daily_tab.name, ('入门指南', '备忘手记'),
                      '图5 任一个日常页签都要能认出来（两个命中哪个都行）')

    def test_find_top_nav_tab_is_exact(self):
        """最上面那排页签只按完全相等的名字找，别把「委托」命中成「委托密函」。"""
        self.stub_board([
            box(532, 12, '委托', 96, 36), box(804, 153, '委托密函', 100, 28),
            box(1002, 16, '歧路足音', 106, 28),
        ])
        self.assertEqual(self.task.find_top_nav_tab('委托').name, '委托')
        self.assertIsNone(self.task.find_top_nav_tab('悬赏委托'))

    # ---- 结算界面的轮次补计 ----

    def test_account_result_round_adds_missing_final_round(self):
        """最后一波直接进结算（没有行动抉择）时，结算界面要补 +1 再计入总数。"""
        task = self.task
        task.rounds_this_mission = lambda: 99
        task.current_round = 98
        task._entry_rounds_done = 0
        task._round_counted = False
        task._leaving_mission = False
        task._round_result_counted = False
        task.account_result_round()
        self.assertEqual(task._entry_rounds_done, 99, '98 波 + 结算补的最后一波 = 99')
        task.account_result_round()
        self.assertEqual(task._entry_rounds_done, 99, '同一个结算页不能重复 +1')

    def test_account_result_round_skips_after_action_dialog(self):
        """行动抉择里刚数过的这一波（_round_counted=True）不要在结算界面再加。"""
        task = self.task
        task.rounds_this_mission = lambda: 99
        task.current_round = 50
        task._entry_rounds_done = 0
        task._round_counted = True
        task._leaving_mission = False
        task._round_result_counted = False
        task.account_result_round()
        self.assertEqual(task._entry_rounds_done, 50)

    def test_account_result_round_skips_task_initiated_leave(self):
        """本任务主动撤离的那一局，结算界面不补最后一轮。"""
        task = self.task
        task.rounds_this_mission = lambda: 99
        task.current_round = 50
        task._entry_rounds_done = 0
        task._round_counted = False
        task._leaving_mission = True
        task._round_result_counted = False
        task.account_result_round()
        self.assertEqual(task._entry_rounds_done, 50)

    def test_wait_for_start_state_goes_lost_instead_of_blocking(self):
        """开局认不出图4/图2/结算时，不再等用户手动开列表，直接交给菜单导航。"""
        task = self.task
        task.is_letter_board = lambda force=False: False
        task.find_start_interface = lambda: False
        task.find_result_again_btn = lambda: False
        task._lost_flow = False
        self.assertTrue(task.wait_for_start_state())
        self.assertTrue(task._lost_flow, '认不出界面要进菜单导航，而不是空等/抛异常')

    def test_find_any_board_task(self):
        """保活要点得进一个任务，所以得能拿到列表上任意一个任务的文字框。"""
        self.stub_board(BOARD_OCR)
        target = self.task.find_any_board_task()
        self.assertIsNotNone(target)
        self.assertEqual(target.name, '探险/无尽', '取第一栏的第一个任务（等级文字要排掉）')
        self.stub_board([])
        self.assertIsNone(self.task.find_any_board_task())

    def test_pick_drive_away_marks_it_as_self_chosen(self):
        """只有本任务自己挑了「驱离」，图2 里才允许开打；保活/误点进图2 不算。"""
        self.stub_board(BOARD_OCR)
        self.task.simulated_time = '13:10'  # 0-40 时段：驱离优先级最高
        self.task._last_slot_logged = None
        self.task._sim_clock_cache = None
        self.task._click_detected = lambda *a, **k: True
        self.task.wait_until = lambda *a, **k: True
        self.task.ensure_auto_rounds_off = lambda *a, **k: False
        self.task._picked_drive_away = False
        self.assertTrue(self.task.pick_drive_away(), '魔之楔那栏有持有数>0 的驱离，应该点它')
        self.assertTrue(self.task._picked_drive_away)

    # ---- 密函开完 ----

    def test_letter_exhausted(self):
        """卡牌那一行读得到持有数 -> 没开完；一个数字都读不到 -> 只剩 ⊘ 不使用。"""
        self.stub_board([box(937, 424, '85'), box(1031, 424, '85')])
        self.assertFalse(self.task.letter_exhausted())
        self.stub_board([])
        self.assertTrue(self.task.letter_exhausted())

    # ---- 刷新计时 ----

    def test_refresh_deadline_removed(self):
        """按刷新倒计时到点撤离已去掉（改为按时段优先级切换），不再保留这套换算。"""
        self.assertFalse(hasattr(AutoLetterOpenTask, 'refresh_deadline'))
        self.assertFalse(hasattr(AutoLetterOpenTask, 'usable_deadline'))
        self.assertFalse(hasattr(AutoLetterOpenTask, 'start_screen_refresh_deadline'))

    # ---- 空窗期保活：间隔取配置、卡住提醒限频 ----

    def test_keepalive_interval_from_config(self):
        """保活间隔从「空窗保活间隔(分钟)」读；非法/缺失按默认 10 分钟，最小 1 分钟。"""
        self.task.config = {'空窗保活间隔(分钟)': 5}
        self.assertEqual(self.task.keepalive_interval_seconds(), 300)
        self.task.config = {'空窗保活间隔(分钟)': 0}
        self.assertEqual(self.task.keepalive_interval_seconds(), 60, '别让 0 变成"一直保活"')
        self.task.config = {'空窗保活间隔(分钟)': 'abc'}
        self.assertEqual(self.task.keepalive_interval_seconds(), 600, '读不出来就用默认值')
        self.task.config = {}
        self.assertEqual(self.task.keepalive_interval_seconds(), 600)

    def test_default_config_has_keepalive_option(self):
        self.assertIn('空窗保活间隔(分钟)', self.task.default_config)
        self.assertIn('空窗保活间隔(分钟)', self.task.config_description)

    def test_notify_stuck_is_rate_limited(self):
        """卡住提醒最多每 5 分钟响一次：会话断了脚本会一直重试，不能每次都弹通知。"""
        calls = []
        self.task.frame_missing = lambda: False
        self.task.log_info = lambda msg, **kw: calls.append('log')
        self.task.log_info_notify = lambda msg, **kw: calls.append('notify')
        self.task.soundBeep = lambda *a, **k: calls.append('beep')
        self.task._last_stuck_notify = 0
        self.task.notify_stuck('卡住了')
        self.task.notify_stuck('卡住了')
        self.assertEqual(calls, ['log', 'notify', 'beep', 'log'],
                         '第一次要弹通知，紧接着的第二次只记日志')

    def test_recoverable_stop_only_covers_round_failure(self):
        """用户按停止不能吞，这一局没开成（"任务无法继续"）要吞掉继续跑。

        任务一结束，游戏就被丢在界面上没人管，云游戏时间一长会掉线 —— 所以除了
        用户主动停止，别的 TaskDisabledException 都要能恢复。
        """
        executor = self.task.executor
        original = executor.current_task
        try:
            executor.current_task = None
            self.assertFalse(self.task.recoverable_stop(), '用户停止（current_task 已清空）必须往上抛')
            executor.current_task = self.task
            self.assertTrue(self.task.recoverable_stop(), '这一局没开成应该被吞掉、回列表重选')
        finally:
            executor.current_task = original

    # ---- 覆盖了 AutoExpulsion.do_run 之后，必须自己补齐它初始化的状态 ----

    def test_in_mission_path_has_inherited_state(self):
        """踩过的坑：handle_in_mission 里有 self.count += 1，而 count 是
        AutoExpulsion.do_run 初始化的 —— 这里覆盖了 do_run 却没补，一进本就直接
        AttributeError 弹「'AutoLetterOpenTask' object has no attribute 'count'」。
        """
        self.assertTrue(hasattr(self.task, 'count'),
                        'AutoLetterOpenTask 必须在构造时就初始化 count')
        self.task.runtime_state = {'start_time': 0}
        self.task.in_team = lambda *a, **k: True
        self.task.move_on_begin = lambda: True
        self.task.random_walk_tick = lambda: None
        self.task.skill_tick = lambda: None
        self.task.config = {'超时时间': 999}
        self.task.count = 0
        self.task.handle_in_mission()
        self.assertEqual(self.task.count, 1, '进本一次应该 count 1，且不抛异常')

    # ---- 坐标框 ----

    def test_letter_board_boxes_exist(self):
        for name in ('LETTER_BOARD', 'LETTER_REFRESH', 'LETTER_START_REFRESH', 'LETTER_CARD_ROW'):
            spec = getattr(SCREEN_BOX, name)
            self.assertEqual(len(spec), 7, '%s 的格式要和 SCREEN_BOX 其它框一致' % name)
            _, _, x0, y0, x1, y1, _ = spec
            self.assertLess(x0, x1)
            self.assertLess(y0, y1)


if __name__ == '__main__':
    unittest.main()
