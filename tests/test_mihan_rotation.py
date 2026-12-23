# 外部密函轮换数据（dna-builder 公开接口）+ 栏目权重（动态/自定义）+ 轮次上限
import time
import unittest

from ok.feature.Box import Box
from ok.test.TaskTestCase import TaskTestCase

from src.config import config
from src.tasks.fullauto.AutoLetterOpenTask import (
    AutoLetterOpenTask,
    COLUMN_NAMES,
    DEFAULT_COLUMN_WEIGHT_ORDER,
    MAX_ROUNDS,
    MODE_DRIVE,
    WEIGHT_MODE_CUSTOM,
    WEIGHT_MODE_DYNAMIC,
    WEIGHT_MODES,
)
from src.tasks.fullauto.DungeonActionLogic import MODE_DEFENCE, MODE_EXPLORATION
from src.tasks.fullauto.MihanRotation import (
    HOUR_MS,
    MihanRotationSource,
    format_rotation_columns,
    is_rotation_fresh,
    match_ocr_mission,
    mission_mode,
    parse_mihan_payload,
    rotation_hour_start_ms,
    rotation_playable_entries,
)


def box(x, y, name, w=60, h=24):
    return Box(x, y, w, h, 0.99, name)


def make_payload(columns, created_ms, node_id=6800):
    return {
        "data": {
            "missionsIngame": {
                "id": node_id,
                "server": "cn",
                "missions": columns,
                "createdAt": created_ms,
            }
        }
    }


CURRENT_ROTATION = {
    "id": 6800,
    "created_at_ms": time.time() * 1000 - 60_000,
    "columns": (
        ("驱逐", "调停", "扼守/无尽"),
        ("驱离", "追缉", "扼守/无尽"),
        ("追缉", "探险/无尽", "驱逐"),
    ),
}


class TestMihanRotationPure(unittest.TestCase):
    def test_parse_payload_and_modes(self):
        rot = parse_mihan_payload(make_payload(
            [["驱逐", "调停", "扼守/无尽"], ["驱离", "追缉", "扼守/无尽"], ["追缉", "探险/无尽", "驱逐"]],
            1797937311244,
        ))
        self.assertIsNotNone(rot)
        self.assertEqual(rot["id"], 6800)
        self.assertEqual(rot["columns"][0], ("驱逐", "调停", "扼守/无尽"))
        self.assertEqual(mission_mode("驱离"), MODE_DRIVE)
        self.assertEqual(mission_mode("探险/无尽"), MODE_EXPLORATION)
        self.assertEqual(mission_mode("扼守/无尽"), MODE_DEFENCE)
        for other in ("驱逐", "调停", "拆解", "避险", "追缉", None):
            self.assertIsNone(mission_mode(other), f"{other} 不是可打的三种模式")
        entries = rotation_playable_entries(rot, COLUMN_NAMES)
        self.assertEqual(entries, [
            ("角色", "扼守/无尽"),
            ("武器", "驱离"), ("武器", "扼守/无尽"),
            ("魔之楔", "探险/无尽"),
        ])
        self.assertEqual(rotation_playable_entries(rot, ["武器"]), [
            ("武器", "驱离"), ("武器", "扼守/无尽"),
        ])
        self.assertIn("角色:驱逐/调停/扼守/无尽", format_rotation_columns(rot))
        self.assertIn("角色:驱逐/调停/扼守", format_rotation_columns(rot, short=True))

    def test_parse_payload_rejects_bad_shapes(self):
        for payload in (
            None, {}, {"data": {}}, {"data": {"missionsIngame": None}},
            make_payload([["a"], ["b"]], 123),           # 不是三栏
            make_payload([["a"], ["b"], [1]], 123),      # 不是字符串
            make_payload([["a"], ["b"], [""]], 123),     # 空任务名
            make_payload([["a"], ["b"], ["c"]], 0),      # 没有时间
            {"errors": [{"message": "boom"}], "data": {"missionsIngame": None}},
        ):
            self.assertIsNone(parse_mihan_payload(payload))

    def test_rotation_freshness_by_hour(self):
        hour_start = 20 * HOUR_MS
        created = hour_start + 111_000  # 整点后 1 分 51 秒
        self.assertEqual(rotation_hour_start_ms(created), hour_start)
        rot = {"id": 1, "created_at_ms": created, "columns": ()}
        self.assertTrue(is_rotation_fresh(rot, hour_start + 10_000))
        self.assertTrue(is_rotation_fresh(rot, hour_start + HOUR_MS - 1))
        self.assertFalse(is_rotation_fresh(rot, hour_start + HOUR_MS),
                         '过了整点，上一小时的数据立即失效')
        self.assertFalse(is_rotation_fresh(rot, created - 10 * 60_000),
                         '刚整点还没上报时，服务器返回的上一小时旧数据不算新鲜')
        # 整点前 10 秒的上报按新一小时算
        early = {"id": 2, "created_at_ms": hour_start - 10_000, "columns": ()}
        self.assertEqual(rotation_hour_start_ms(early["created_at_ms"]), hour_start)
        self.assertTrue(is_rotation_fresh(early, hour_start + 5_000))

    def test_match_ocr_mission(self):
        active = ("驱离", "追缉", "扼守/无尽")
        self.assertEqual(match_ocr_mission("驱离", active), "驱离")
        self.assertEqual(match_ocr_mission("驱璃", active), "驱离", '认错一个字也能纠偏')
        self.assertEqual(match_ocr_mission("追辑", active), "追缉")
        self.assertEqual(match_ocr_mission("扼守", active), "扼守/无尽", '漏了 /无尽 也能对上')
        self.assertEqual(match_ocr_mission("勘探/无尽", ("探险/无尽",)), "探险/无尽",
                         '勘探/勘察 变体统一按探险算')
        # 「驱逐」是另一个已知任务：外面说这栏有「驱离」也不能硬改认
        self.assertIsNone(match_ocr_mission("驱逐", active))
        self.assertIsNone(match_ocr_mission("无尽", active), '单独的无尽不能当任务名')
        self.assertIsNone(match_ocr_mission("乱码", active))
        self.assertIsNone(match_ocr_mission("驱离", ()))

    def test_rotation_source_background_fetch_and_cache(self):
        clock = {"now": 20 * HOUR_MS / 1000.0 + 150}
        calls = []

        def fetch():
            calls.append(clock["now"])
            hour = int(clock["now"] // 3600) * 3600
            return make_payload(
                [["驱逐", "调停", "扼守/无尽"], ["驱离", "追缉", "扼守/无尽"], ["追缉", "探险/无尽", "驱逐"]],
                (hour + 111) * 1000,
                node_id=len(calls),
            )

        source = MihanRotationSource(clock=lambda: clock["now"], fetch=fetch,
                                     retry_interval=0, next_hour_delay=0)
        # 第一次 poll 只触发后台线程，不阻塞
        self.assertIsNone(source.poll())
        result = None
        for _ in range(200):
            result = source.poll()
            if result:
                break
            time.sleep(0.005)
        self.assertIsNotNone(result, '后台拉取完成后应能读到当前小时数据')
        self.assertEqual(len(calls), 1)
        # 同一小时内不再拉
        self.assertIsNotNone(source.poll())
        time.sleep(0.02)
        self.assertEqual(len(calls), 1)
        # 跨过整点后旧数据失效，会重新拉
        clock["now"] += 3600
        self.assertIsNone(source.poll(), '过了整点旧数据立即不用')
        for _ in range(200):
            result = source.poll()
            if result:
                break
            time.sleep(0.005)
        self.assertIsNotNone(result)
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(source.last_error, None)

    def test_rotation_source_failure_is_swallowed(self):
        def fetch():
            raise RuntimeError("network down")

        source = MihanRotationSource(clock=lambda: 1_800_000_000.0, fetch=fetch,
                                     retry_interval=999, next_hour_delay=0)
        self.assertIsNone(source.poll())
        for _ in range(200):
            if source.last_error:
                break
            time.sleep(0.005)
        self.assertIn("network down", source.last_error)
        self.assertIsNone(source.poll())


class TestLetterOpenWeights(TaskTestCase):
    task_class = AutoLetterOpenTask
    config = config

    _PATCHED = (
        'screen_box', 'draw_boxes', 'ocr', '_click_detected', 'wait_until',
        'ensure_auto_rounds_off', 'log_info', 'log_onetime_info', 'info_set',
        'config', 'simulated_time', 'priority_schedule', '_schedule_cache',
        '_sim_clock_cache', '_last_slot_logged', 'get_mihan_rotation',
        '_picked_drive_away', '_dungeon_mode', '_picked_column_index',
        '_last_weight_logged', '_last_board_counts', '_leave_on_slot_switch',
        '_picked_slot_key', '_entry_letter_count', '_entry_rounds_done',
        '_rotation_hour_handled', '_last_rotation_signature',
        '_mihan_rotation_source', '_last_rotation_error', '_last_rotation_error_at',
        '_board_cache', '_board_cache_time', '_auto_rounds_off_confirmed',
        '_pre_hour_reset_hour', '_weight_order_locked', '_last_weight_info_text',
        'update_rounds_info', 'get_round_info',
    )

    def setUp(self):
        self._saved = {name: getattr(self.task, name) for name in self._PATCHED}
        self.task.get_mihan_rotation = lambda *args, **kwargs: None
        self.task.log_info = lambda msg, **kw: None
        self.task.log_onetime_info = lambda msg, **kw: None
        self.task.info_set = lambda key, value: None
        self.task.config = {}
        self.task.simulated_time = '13:10'
        self.task.priority_schedule = AutoLetterOpenTask.priority_schedule
        self.task._schedule_cache = None
        self.task._sim_clock_cache = None
        self.task._last_slot_logged = None
        self.task._last_weight_logged = None
        self.task._weight_order_locked = None
        self.task._last_weight_info_text = ""
        self.task._entry_rounds_done = 0
        self.task._entry_letter_count = None
        self.task._pre_hour_reset_hour = None

    def tearDown(self):
        for name, value in self._saved.items():
            setattr(self.task, name, value)
        super().tearDown()

    def stub_board(self, results):
        self.task.screen_box = lambda name: box(60, 320, name, 1050, 380)
        self.task.draw_boxes = staticmethod(lambda *a, **k: None)
        self.task.ocr = lambda **kw: list(results)
        self.task._board_cache = None
        self.task._board_cache_time = 0

    def pick(self, results):
        self.stub_board(results)
        clicked = []
        self.task._click_detected = lambda target, **kw: clicked.append(target)
        self.task.wait_until = lambda *a, **k: True
        self.task.ensure_auto_rounds_off = lambda *a, **k: False
        self.task._picked_drive_away = False
        self.task._dungeon_mode = None
        self.task._picked_column_index = None
        ok = self.task.pick_drive_away()
        return ok, clicked

    def test_default_config_and_round_cap(self):
        self.assertEqual(self.task.default_config['权重模式'], WEIGHT_MODE_DYNAMIC)
        self.assertEqual(self.task.config_type['权重模式']['options'], list(WEIGHT_MODES))
        self.assertEqual(self.task.default_config['栏目权重'], DEFAULT_COLUMN_WEIGHT_ORDER)
        self.assertTrue(self.task.default_config['使用密函轮换数据'])
        self.assertIn('使用密函轮换数据', self.task.config_description)
        self.assertEqual(self.task.config_type['探险轮次']['max'], MAX_ROUNDS)
        self.assertEqual(self.task.config_type['扼守轮次']['max'], MAX_ROUNDS)
        self.assertEqual(MAX_ROUNDS, 98)
        self.assertEqual(self.task.default_config['整点前退本重进(分钟)'], 10)
        self.assertIn('整点前退本重进(分钟)', self.task.config_description)
        self.assertEqual(self.task.config_type['整点前退本重进(分钟)']['max'], 30)
        self.task.config = {'整点前退本重进(分钟)': 99}
        self.assertEqual(self.task.pre_hour_reset_lead_minutes(), 30.0)
        self.task.config = {'整点前退本重进(分钟)': 'bad'}
        self.assertEqual(self.task.pre_hour_reset_lead_minutes(), 10.0)
        self.task.config = {'探险轮次': 120, '扼守轮次': 99}
        self.assertEqual(self.task.rounds_for_mode(MODE_EXPLORATION), 98, '超过上限按 98 截断')
        self.assertEqual(self.task.rounds_for_mode(MODE_DEFENCE), 98)
        self.task.config = {'探险轮次': 98, '扼守轮次': 20}
        self.assertEqual(self.task.rounds_for_mode(MODE_EXPLORATION), 98)
        self.assertEqual(self.task.rounds_for_mode(MODE_DEFENCE), 20)

    def test_column_order_modes(self):
        self.task.config = {'权重模式': WEIGHT_MODE_DYNAMIC}
        self.assertEqual(self.task.column_order_for_pick([35, 50, 815]), [2, 1, 0],
                         '动态权重：持有数多的先打')
        self.assertEqual(self.task.column_order_for_pick([50, 50, 50]), [0, 1, 2],
                         '数量相同按默认栏序')
        self.assertEqual(self.task.column_order_for_pick([None, 10, 5]), [1, 2, 0],
                         '没读到持有数的栏排最后')
        self.task.config = {'权重模式': WEIGHT_MODE_CUSTOM}
        self.assertEqual(self.task.column_order_for_pick([35, 50, 815]), [0, 1, 2],
                         '自定义权重缺省 角色>武器>魔之楔，不看数量')
        self.task.config = {'权重模式': WEIGHT_MODE_CUSTOM, '栏目权重': '武器>魔之楔>角色'}
        self.assertEqual(self.task.column_order_for_pick([35, 50, 815]), [1, 2, 0])
        self.task.config = {'权重模式': WEIGHT_MODE_CUSTOM, '栏目权重': '魔之楔'}
        self.assertEqual(self.task.custom_column_order(), ['魔之楔', '角色', '武器'],
                         '没写的栏按默认顺序补在后面')
        self.task.config = {'权重模式': WEIGHT_MODE_CUSTOM, '栏目权重': '乱写'}
        self.assertEqual(self.task.custom_column_order(), list(COLUMN_NAMES))

    def test_pick_weights_column_before_mode(self):
        """栏目权重优先于模式优先级：权重高的栏即使只有低优先级模式也先打它。"""
        self.task.config = {'权重模式': WEIGHT_MODE_DYNAMIC}
        ok, clicked = self.pick([
            box(216, 340, '角色'), box(560, 340, '武器'), box(891, 339, '魔之楔'),
            box(201, 374, '持有数35'), box(545, 375, '持有数50'), box(887, 375, '持有数815'),
            box(204, 439, '当前开放'), box(550, 442, '当前开放'), box(892, 442, '当前开放'),
            box(110, 496, '驱离'), box(430, 559, '探险/无尽'), box(796, 631, '扼守/无尽'),
        ])
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_DEFENCE,
                         '魔之楔(815) 权重最高，先打它那栏的扼守')
        self.assertEqual(self.task._picked_column_index, 2)
        self.assertEqual(clicked[0].name, '扼守/无尽')
        # 自定义权重默认 角色>武器>魔之楔：同样列表改挑 角色 的驱离
        self.task.config = {'权重模式': WEIGHT_MODE_CUSTOM}
        ok, clicked = self.pick([
            box(216, 340, '角色'), box(560, 340, '武器'), box(891, 339, '魔之楔'),
            box(201, 374, '持有数35'), box(545, 375, '持有数50'), box(887, 375, '持有数815'),
            box(204, 439, '当前开放'), box(550, 442, '当前开放'), box(892, 442, '当前开放'),
            box(110, 496, '驱离'), box(430, 559, '探险/无尽'), box(796, 631, '扼守/无尽'),
        ])
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_DRIVE)
        self.assertEqual(self.task._picked_column_index, 0)
        self.assertEqual(clicked[0].name, '驱离')

    def board_with(self, counts, tasks):
        boxes = [box(216, 340, '角色'), box(560, 340, '武器'), box(891, 339, '魔之楔')]
        for col, count in enumerate(counts):
            boxes.append(box((201, 545, 887)[col], 374, '持有数%s' % count))
        boxes += [box(204, 439, '当前开放'), box(550, 442, '当前开放'), box(892, 442, '当前开放')]
        for col, names in enumerate(tasks):
            for row, name in enumerate(names):
                boxes.append(box((110, 430, 796)[col], 496 + row * 63, name))
        return boxes

    def set_clock(self, simulated):
        self.task.simulated_time = simulated
        self.task._sim_clock_cache = None
        self.task._schedule_cache = None
        self.task._last_slot_logged = None

    def test_weight_column_beats_mode_priority(self):
        """跨栏以栏目权重为准：魔之楔 100 张只开驱离也先打它（动态权重优先）。"""
        self.set_clock('13:20')
        self.task.config = {'权重模式': WEIGHT_MODE_DYNAMIC}
        ok, clicked = self.pick(self.board_with(
            [40, 60, 100], [['扼守/无尽'], ['探险/无尽'], ['驱离']]))
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_DRIVE)
        self.assertEqual(self.task._picked_column_index, 2)
        self.assertEqual(clicked[0].name, '驱离')

    def test_highest_weight_no_playable_falls_to_next_weight(self):
        """角色40扼守 / 武器60探险 / 魔之楔100只有不能打的调停 -> 打权重更高的武器探险。"""
        self.set_clock('13:50')
        self.task.config = {'权重模式': WEIGHT_MODE_DYNAMIC}
        ok, clicked = self.pick(self.board_with(
            [40, 60, 100], [['扼守/无尽'], ['探险/无尽'], ['调停']]))
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_EXPLORATION)
        self.assertEqual(self.task._picked_column_index, 1)
        self.assertEqual(clicked[0].name, '探险/无尽')

    def test_mode_priority_all_day_defence_beats_exploration_in_same_column(self):
        """同一栏里同时有扼守和探险时全天都是 扼守 > 探险。"""
        self.set_clock('13:50')
        self.task.config = {'权重模式': WEIGHT_MODE_DYNAMIC}
        ok, clicked = self.pick(self.board_with(
            [40, 60, 100], [['扼守/无尽'], ['探险/无尽', '扼守'], ['调停']]))
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_DEFENCE)
        self.assertEqual(self.task._picked_column_index, 1)
        self.assertEqual(clicked[0].name, '扼守')

    def test_equal_counts_prefer_defence_column(self):
        """两栏持有数一致时，优先打扼守那栏（哪怕探险栏在更靠前的栏）。"""
        self.set_clock('13:50')
        self.task.config = {'权重模式': WEIGHT_MODE_DYNAMIC}
        ok, clicked = self.pick(self.board_with(
            [60, 60, 60], [['探险/无尽'], ['扼守/无尽'], ['驱离']]))
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_DEFENCE)
        self.assertEqual(self.task._picked_column_index, 1)
        self.assertEqual(clicked[0].name, '扼守/无尽')

    def test_only_other_modes_playable_still_picks_highest_weight(self):
        """所有可打栏都只有驱离等「其他模式」时，仍按权重挑。"""
        self.set_clock('13:50')
        self.task.config = {'权重模式': WEIGHT_MODE_DYNAMIC}
        ok, clicked = self.pick(self.board_with(
            [40, 60, 100], [['驱离'], ['调停'], ['驱离']]))
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_DRIVE)
        self.assertEqual(self.task._picked_column_index, 2)
        self.assertEqual(clicked[0].name, '驱离')

    def test_custom_weight_orders_columns_even_with_mode_priority(self):
        """自定义权重下按「栏目权重」挑栏，不按持有数。"""
        self.set_clock('13:50')
        self.task.config = {'权重模式': WEIGHT_MODE_CUSTOM,
                            '栏目权重': DEFAULT_COLUMN_WEIGHT_ORDER}
        ok, clicked = self.pick(self.board_with(
            [40, 60, 100], [['扼守/无尽'], ['探险/无尽'], ['驱离']]))
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_DEFENCE)
        self.assertEqual(self.task._picked_column_index, 0)
        self.assertEqual(clicked[0].name, '扼守/无尽')

    def test_live_deduction_updates_display_but_order_locked_until_selection(self):
        """数量实时扣减显示，但权重顺序锁定到下次在密函选择界面重排（防来回切栏）。"""
        info = []
        self.task.info_set = lambda key, value: info.append((key, value))
        self.task.config = {'权重模式': WEIGHT_MODE_DYNAMIC}
        ok, _ = self.pick(self.board_with(
            [40, 60, 100], [['扼守/无尽'], ['探险/无尽'], ['驱离']]))
        self.assertTrue(ok)
        self.assertEqual(self.task._weight_order_locked, (2, 1, 0))
        # 模拟当前栏（魔之楔）已打 50 轮：实时剩余 50，已经小于武器 60
        self.task._entry_rounds_done = 50
        self.task.current_round = 0
        self.assertEqual(self.task.estimated_column_counts(), [40, 60, 50])
        self.task.update_rounds_info()
        weight_texts = [value for key, value in info if key == '栏目权重']
        self.assertEqual(weight_texts[-1], '魔之楔(50)>武器(60)>角色(40)',
                         '数量实时扣减，但顺序仍保持选择时锁定的 魔之楔>武器>角色')
        # 下次回到密函选择界面，按最新数量重新排权重：武器(60) > 魔之楔(50) > 角色(40)
        ok2, clicked2 = self.pick(self.board_with(
            [40, 60, 50], [['扼守/无尽'], ['探险/无尽'], ['驱离']]))
        self.assertTrue(ok2)
        self.assertEqual(self.task._weight_order_locked, (1, 2, 0))
        self.assertEqual(self.task._picked_column_index, 1)
        self.assertEqual(clicked2[0].name, '探险/无尽')

    def test_pick_fuzzy_matches_garbled_name_with_rotation(self):
        """列表 OCR 把「驱离」认成「驱璃」时，用该栏当前开放的轮换名单纠偏。"""
        rotation = {
            'id': 1, 'created_at_ms': time.time() * 1000 - 60_000,
            'columns': (
                ('探险/无尽', '调停', '驱逐'),
                ('追缉', '调停', '拆解'),
                ('驱离', '追缉', '扼守/无尽'),
            ),
        }
        self.task.get_mihan_rotation = lambda *a, **k: rotation
        ok, clicked = self.pick([
            box(216, 340, '角色'), box(560, 340, '武器'), box(891, 339, '魔之楔'),
            box(201, 374, '持有数35'), box(545, 375, '持有数0'), box(887, 375, '持有数815'),
            box(204, 439, '当前开放'), box(550, 442, '当前开放'), box(892, 442, '当前开放'),
            box(110, 496, '探险/无尽'), box(796, 631, '驱璃'),
        ])
        self.assertTrue(ok)
        self.assertEqual(self.task._dungeon_mode, MODE_DRIVE)
        self.assertEqual(clicked[0].name, '驱璃', '点的还是 OCR 到那个框')
        self.assertEqual(self.task._picked_column_index, 2)

    def test_pick_never_remaps_other_known_mission_to_drive(self):
        """OCR 清清楚楚读到「驱逐」时，就算外部数据说这栏有「驱离」也不能当驱离打。"""
        rotation = {
            'id': 1, 'created_at_ms': time.time() * 1000 - 60_000,
            'columns': (
                ('驱离', '调停', '扼守/无尽'),
                ('追缉', '调停', '拆解'),
                ('追缉', '探险/无尽', '驱逐'),
            ),
        }
        self.task.get_mihan_rotation = lambda *a, **k: rotation
        ok, clicked = self.pick([
            box(216, 340, '角色'), box(560, 340, '武器'), box(891, 339, '魔之楔'),
            box(201, 374, '持有数50'), box(545, 375, '持有数0'), box(887, 375, '持有数0'),
            box(204, 439, '当前开放'), box(550, 442, '当前开放'), box(892, 442, '当前开放'),
            box(110, 496, '驱逐'),
        ])
        self.assertFalse(ok)
        self.assertEqual(clicked, [])

    def test_rotation_can_be_disabled(self):
        class BombSource:
            def poll(self):
                raise AssertionError('关掉后不应去拉数据')

        real_get_rotation = self._saved['get_mihan_rotation'].__get__(self.task, type(self.task))
        self.task.config = {'使用密函轮换数据': False}
        self.task._mihan_rotation_source = BombSource()
        self.assertIsNone(real_get_rotation())
        self.task.config = {}
        self.assertTrue(self.task.mihan_rotation_enabled())

    def test_hour_rotation_switch_leaves_when_top_weight_has_supported_mode(self):
        logs = []
        self.task.get_mihan_rotation = lambda *a, **k: CURRENT_ROTATION
        self.task.log_info = lambda msg, **kw: logs.append(msg)
        self.task.config = {}
        self.task._picked_drive_away = True
        self.task._picked_column_index = 0
        self.task._last_board_counts = [10, 50, 100]  # 动态权重最高是 魔之楔(2)
        self.task._entry_letter_count = 10
        self.task._entry_rounds_done = 0
        self.task._leave_on_slot_switch = False
        self.task._rotation_hour_handled = None
        # 魔之楔本小时有「探险/无尽」可打 -> 处理完当前这一局回列表改打它
        self.assertTrue(self.task.check_mihan_rotation_switch())
        self.assertTrue(self.task._leave_on_slot_switch)
        self.assertTrue(any('最高权重栏' in m and '魔之楔' in m for m in logs))
        # 同一份小时数据只判断一次
        self.task._leave_on_slot_switch = False
        self.assertFalse(self.task.check_mihan_rotation_switch())
        self.assertFalse(self.task._leave_on_slot_switch)

    def test_hour_rotation_switch_skips_when_top_weight_has_no_supported_mode(self):
        logs = []
        rotation = {
            'id': 2, 'created_at_ms': time.time() * 1000 - 60_000,
            'columns': (
                ('驱逐', '调停', '拆解'),
                ('驱离', '追缉', '扼守/无尽'),
                ('追缉', '避险', '调停'),
            ),
        }
        self.task.get_mihan_rotation = lambda *a, **k: rotation
        self.task.log_info = lambda msg, **kw: logs.append(msg)
        self.task.config = {}
        self.task._picked_drive_away = True
        self.task._picked_column_index = 0
        self.task._last_board_counts = [10, 50, 100]  # 最高权重 魔之楔 本小时只有不支持的任务
        self.task._leave_on_slot_switch = False
        self.task._rotation_hour_handled = None
        self.assertFalse(self.task.check_mihan_rotation_switch())
        self.assertFalse(self.task._leave_on_slot_switch)
        self.assertTrue(any('没有驱离/探险/扼守' in m for m in logs))

    def test_walk_mode_keeps_playing_instead_of_hour_switch(self):
        """进了探险/扼守就尽可能打完这一栏；整点数据到了也不中途撤离，退本后再选。"""
        logs = []
        self.set_clock('13:55')
        self.task.get_mihan_rotation = lambda *a, **k: CURRENT_ROTATION
        self.task.log_info = lambda msg, **kw: logs.append(msg)
        self.task.config = {}
        self.task._picked_drive_away = True
        self.task._dungeon_mode = MODE_EXPLORATION
        self.task._picked_column_index = 0
        self.task._last_board_counts = [10, 50, 100]
        self.task._leave_on_slot_switch = False
        self.task._rotation_hour_handled = None
        self.assertFalse(self.task.check_mihan_rotation_switch())
        self.assertFalse(self.task._leave_on_slot_switch)
        self.assertTrue(any('继续尽可能打完这一栏' in msg for msg in logs))

    def test_walk_mode_ignores_slot_switch_mid_column(self):
        """自定义时段表跨过边界时，探险/扼守也不置撤离标志，继续打完当前栏。"""
        logs = []
        self.task.log_info = lambda msg, **kw: logs.append(msg)
        self.task.priority_schedule = '0-40 扼守>探险>驱离\n40-60 驱离>探险>扼守'
        self.task._schedule_cache = None
        self.task._picked_slot_key = (0, 40)
        self.task._leave_on_slot_switch = False
        self.task.config = {}
        self.task._dungeon_mode = MODE_DEFENCE
        self.task.simulated_time = '13:35'
        self.task._sim_clock_cache = None
        self.assertFalse(self.task.check_slot_change())
        self.assertFalse(self.task._leave_on_slot_switch)
        self.task.simulated_time = '13:45'
        self.task._sim_clock_cache = None
        self.assertFalse(self.task.check_slot_change())
        self.assertFalse(self.task._leave_on_slot_switch, '探险/扼守不中途按边界撤离')
        self.assertTrue(any('继续打完这一栏' in msg for msg in logs))

    def test_hour_rotation_switch_noop_when_already_on_top_column(self):
        self.task.get_mihan_rotation = lambda *a, **k: CURRENT_ROTATION
        self.task.config = {}
        self.task._picked_drive_away = True
        self.task._picked_column_index = 2  # 已经在最高权重栏 魔之楔
        self.task._last_board_counts = [10, 50, 100]
        self.task._leave_on_slot_switch = False
        self.task._rotation_hour_handled = None
        self.assertFalse(self.task.check_mihan_rotation_switch())
        self.assertFalse(self.task._leave_on_slot_switch)

    # ---- 整点前退本重进（延长无尽模式时间）----

    def test_pre_hour_reset_window_and_conditions(self):
        self.set_clock('13:40')
        self.task.config = {'整点前退本重进(分钟)': 10}
        self.task.get_mihan_rotation = lambda *a, **k: CURRENT_ROTATION
        self.task._picked_column_index = 2  # 魔之楔 本小时有 探险/无尽
        self.task._dungeon_mode = MODE_EXPLORATION
        self.assertIsNone(self.task.pre_hour_reset_window_left(), '13:40 还没到 :50 窗口')
        self.assertFalse(self.task.should_pre_hour_reset())
        self.set_clock('13:50')
        self.assertTrue(self.task.pre_hour_reset_window_left() > 0)
        self.assertTrue(self.task.should_pre_hour_reset())
        # 本小时触发一次后不再重复
        self.task._pre_hour_reset_hour = self.task.current_hour_key()
        self.assertFalse(self.task.should_pre_hour_reset())
        self.task._pre_hour_reset_hour = None
        # 驱离不进这个流程
        self.task._dungeon_mode = MODE_DRIVE
        self.assertFalse(self.task.should_pre_hour_reset())
        # 当前栏本小时开放名单里没有同模式任务 -> 不能重进（会选不到密函）
        self.task._dungeon_mode = MODE_EXPLORATION
        no_explore = {
            'id': 2, 'created_at_ms': time.time() * 1000 - 60_000,
            'columns': (('探险/无尽',), ('探险/无尽',), ('驱离', '追缉', '调停')),
        }
        self.task.get_mihan_rotation = lambda *a, **k: no_explore
        self.assertFalse(self.task.should_pre_hour_reset())
        # 配置 0 关闭
        self.task.get_mihan_rotation = lambda *a, **k: CURRENT_ROTATION
        self.task.config = {'整点前退本重进(分钟)': 0}
        self.assertFalse(self.task.should_pre_hour_reset())

    def test_letter_stop_func_triggers_pre_hour_reset_once(self):
        logs = []
        self.set_clock('13:50')
        self.task.config = {'整点前退本重进(分钟)': 10}
        self.task.get_mihan_rotation = lambda *a, **k: CURRENT_ROTATION
        self.task._dungeon_mode = MODE_EXPLORATION
        self.task._picked_column_index = 2
        self.task._leave_on_slot_switch = False
        self.task._pre_hour_reset_hour = None
        self.task.current_round = 5
        self.task._entry_letter_count = 100
        self.task._entry_rounds_done = 0
        self.task.get_round_info = lambda: None
        self.task.update_rounds_info = lambda: None
        self.task.log_info = lambda msg, **kw: logs.append(msg)
        self.assertTrue(self.task.letter_stop_func(), '临近整点且任务仍开放 -> 提前退本重进')
        self.assertEqual(self.task._pre_hour_reset_hour, self.task.current_hour_key())
        self.assertTrue(any('退本重进重置本局轮次' in msg for msg in logs))
        self.assertFalse(self.task.letter_stop_func(), '同小时已触发过，不再重复')


if __name__ == '__main__':
    unittest.main()
