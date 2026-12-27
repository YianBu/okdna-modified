# 「暗黑」：模式选择页解析 + 进本点击顺序 + 轮次统计
#
# 页面判据用底部四张模式卡的文字（1600x900 实测坐标）；这里把 OCR 换成仿真结果，
# 钉住“只认底部文字、不认上方大标题”“选定模式先点卡再点开始挑战”这些规则。
import unittest

from ok.feature.Box import Box
from ok.test.TaskTestCase import TaskTestCase

from src.config import config
from src.tasks.fullauto.AutoDarkTask import AutoDarkTask


def box(x, y, name, w=60, h=24):
    return Box(x, y, w, h, 0.99, name)


cards = [
    box(63, 804, '探险/更多升华经验'),
    box(277, 806, '扼守/更多迷境古币'),
    box(483, 804, '驱离/更多升华装备'),
]
start = box(1206, 646, '开始挑战', 96, 30)


class TestDarkTask(TaskTestCase):
    task_class = AutoDarkTask
    config = config

    _PATCHED = ('screen_box', 'draw_boxes', 'ocr', 'wait_until', '_click_detected',
                'click_ui_coord', 'init_all', 'info_set', 'log_info', 'find_one',
                'dark_title_text', 'ensure_auto_rounds_off', 'ensure_game_foreground',
                'click')

    def setUp(self):
        self._saved = {name: getattr(self.task, name) for name in self._PATCHED}
        self.task.draw_boxes = staticmethod(lambda *a, **k: None)
        self.task.info_set = lambda *a, **k: None
        self.task.log_info = lambda *a, **k: None
        self.task.find_one = lambda *a, **k: None
        self.task.ensure_auto_rounds_off = lambda *a, **k: True
        self.task.ensure_game_foreground = lambda *a, **k: None
        self.task.screen_box = lambda name: box(20, 790, name, 880, 50)
        self.task._dark_page_cache = None
        self.task._dark_page_cache_time = 0

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(self.task, name, value)
        self.task._dark_page_cache = None
        super().tearDown()

    def stub_page(self, card_items=None, start_items=None):
        card_items = cards if card_items is None else card_items
        start_items = [start] if start_items is None else start_items

        def ocr(box=None, **kwargs):
            name = getattr(box, 'name', '')
            if name == 'DARK_MODE_CARDS':
                return list(card_items)
            if name == 'DARK_START_TEXT':
                return list(start_items)
            return []

        self.task.ocr = ocr

    # ---- 页面解析 ----

    def test_scan_dark_page(self):
        self.stub_page()
        data = self.task.scan_dark_page(force=True)
        self.assertTrue(data['on_page'])
        self.assertEqual(set(data['cards']), {'探险', '扼守', '驱离'})
        self.assertIsNotNone(data['start'])

    def test_one_card_is_not_enough(self):
        self.stub_page(card_items=cards[:1])
        self.assertFalse(self.task.scan_dark_page(force=True)['on_page'])

    def test_in_mission_frame_is_not_page(self):
        self.stub_page(card_items=[], start_items=[])
        self.assertFalse(self.task.scan_dark_page(force=True)['on_page'])

    def test_in_team_falls_back_to_round_text(self):
        """新 HUD 没有 Q 键图标、lv_text 也可能不中；左上角「当前轮次」要能判进本。"""
        self.task._dark_in_team_cache = None

        def ocr(box=None, match=None, frame=None):
            name = getattr(box, 'name', '')
            if name == 'DARK_HUD_ROUND':
                return [Box(30, 230, 60, 24, 0.99, '探险 当前轮次: 1')]
            return []

        self.task.ocr = ocr
        self.assertTrue(self.task.in_team())

    def test_in_team_false_without_round_text(self):
        self.task._dark_in_team_cache = None
        self.task.ocr = lambda **kwargs: []
        self.assertFalse(self.task.in_team())

    def test_auto_rounds_off_is_not_mistaken_for_on(self):
        """把手在左就是关闭；状态行和标题位置都不参与判断。"""
        task = self.task
        task.screen_box = lambda name: box(930, 510, name, 190, 160)

        def ocr(box=None, match=None, **kwargs):
            name = getattr(box, 'name', '')
            if name == 'LETTER_AUTO_ROUNDS_LABEL':
                return [Box(956, 520, 60, 24, 0.99, '自动轮次')]
            return []

        task.ocr = ocr
        task._auto_rounds_switch_on = lambda lb: False
        self.assertFalse(task.find_auto_rounds()[0])

    def test_auto_rounds_on_uses_switch_position(self):
        task = self.task
        task.screen_box = lambda name: box(930, 510, name, 190, 160)

        def ocr(box=None, match=None, **kwargs):
            name = getattr(box, 'name', '')
            if name == 'LETTER_AUTO_ROUNDS_LABEL':
                return [Box(956, 586, 60, 24, 0.99, '自动轮次')]
            if name == 'LETTER_AUTO_ROUNDS_STATE':
                return [Box(1360, 586, 60, 24, 0.99, '轮次1/99')]
            return []

        task.ocr = ocr
        task._auto_rounds_switch_on = lambda lb: True
        self.assertTrue(task.find_auto_rounds()[0])

    def test_activity_commission_click_rotation(self):
        """已经到活动页时直接点中间「委托」；卡只用于兜底确保选中。"""
        task = self.task
        task.find_one = lambda name=None, **kwargs: {
            'activity_commission_entry': Box(300, 420, 90, 85, 0.99, 'activity_commission_entry'),
            'activity_dream_entry': Box(50, 105, 235, 65, 0.99, 'activity_dream_entry'),
        }.get(name)
        clicks = []
        task.click = lambda x, y, name=None, **kwargs: clicks.append((name, (x, y)))
        task.click_ui_coord = lambda coord, name=None, **kwargs: clicks.append((name, coord))
        task.next_frame = lambda: None
        task.sleep = lambda *a, **k: None
        task.log_info = lambda *a, **k: None
        task._activity_entry_attempts = 0

        task.enter_activity_first_item()
        task.enter_activity_first_item()
        task.enter_activity_first_item()

        self.assertEqual([c[0] for c in clicks], [
            'activity_commission_entry',
            'activity_dream_select', 'activity_commission_entry',
            'activity_commission_entry_icon',
        ])
        self.assertEqual(clicks[0][1], (345, 458), '点「委托」图标中部，点文字不触发跳转')
        self.assertEqual(clicks[1][1], (167, 150))
        self.assertEqual(clicks[3][1], (345, 458), '图标重试与兜底同样点图标中部')

    # ---- 选模式 -> 点开始挑战 ----

    def test_enter_selected_mode_clicks_card_then_start(self):
        self.stub_page()
        self.task.config = {'模式': '驱离', '轮次': 20, '超时时间': 0}
        self.task.dark_title_text = lambda: '驱离/更多升华装备'
        auto_rounds_calls = []
        self.task.ensure_auto_rounds_off = lambda *a, **k: auto_rounds_calls.append(True) or True
        clicks = []
        self.task._click_detected = lambda target, name=None, **kwargs: clicks.append(
            (name, getattr(target, 'name', None))) or True
        self.task.wait_until = lambda *a, **k: True
        self.task.init_all = lambda: None

        self.assertTrue(self.task.enter_selected_mode())
        self.assertEqual([name for name, _ in clicks], ['dark_mode_驱离', 'dark_start'])
        self.assertEqual(clicks[0][1], '驱离/更多升华装备', '点的是选中的那张模式卡的 OCR 框')
        self.assertTrue(auto_rounds_calls, '进页面后应先关游戏内「自动轮次」')

    def test_enter_selected_mode_falls_back_to_fixed_coords(self):
        self.stub_page(start_items=[])
        self.task.config = {'模式': '探险', '轮次': 20, '超时时间': 0}
        self.task.dark_title_text = lambda: '探险/更多升华经验'
        coords = []
        self.task._click_detected = lambda *a, **k: False
        self.task.click_ui_coord = lambda coord, name=None, **kwargs: coords.append(name)
        self.task.wait_until = lambda *a, **k: True
        self.task.init_all = lambda: None

        self.task.enter_selected_mode()
        self.assertIn('dark_mode_探险_fixed', coords)
        self.assertIn('dark_start_fixed', coords)

    # ---- 配置 ----

    def test_default_config_has_modes(self):
        cfg = self.task.default_config
        self.assertEqual(cfg['模式'], '探险')
        self.assertEqual(self.task.config_type['模式']['type'], 'drop_down')
        self.assertEqual(self.task.config_type['模式']['options'], ['探险', '扼守', '驱离'])
        self.assertIn('定期分解', cfg)
        self.assertIn('分解间隔', cfg)
        self.assertTrue(cfg['定期分解'])
        self.assertEqual(cfg['分解间隔'], 20)
        self.assertNotIn('随机游走', cfg)
        # 驱离模式进本移动仍用「挂机模式 / 开局向前走」，这两项保留
        self.assertIn('挂机模式', cfg)
        self.assertEqual(cfg['挂机模式'], '原地不动')
        self.assertEqual(self.task.config_type['挂机模式']['options'],
                         ['原地不动', '开局向前走', '自动前进到开战'])
        self.assertEqual(cfg['开局向前走'], 0.0)

    # ---- 轮次统计 ----

    def test_account_result_walk_mode_adds_last_round(self):
        task = self.task
        task.config = {'模式': '探险', '轮次': 99, '超时时间': 0}
        task.current_round = 3
        task._round_result_counted = False
        task._leaving_mission = False
        task._session_rounds = 10
        task.account_result()
        self.assertEqual(task._session_rounds, 14, '3 轮 + 结算补的最后一轮')
        task.account_result()
        self.assertEqual(task._session_rounds, 14, '同一个结算页不能重复统计')

    def test_account_result_drive_away_counts_one(self):
        task = self.task
        task.config = {'模式': '驱离', '轮次': 99, '超时时间': 0}
        task._round_result_counted = False
        task._session_rounds = 2
        task.account_result()
        self.assertEqual(task._session_rounds, 3)


if __name__ == '__main__':
    unittest.main()
