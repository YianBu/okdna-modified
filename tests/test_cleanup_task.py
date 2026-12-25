# 定期分解：页面判据 + 点击顺序（用状态机模拟，不依赖真机/截图）
import unittest

from ok.test.TaskTestCase import TaskTestCase

from src.config import config
from src.tasks.fullauto.AutoDarkTask import AutoDarkTask


class TestCleanupTask(TaskTestCase):
    task_class = AutoDarkTask
    config = config

    def test_cleanup_due(self):
        task = self.task
        task.config = {'定期分解': True, '分解间隔': 20}
        task._cleanup_progress = 19
        self.assertFalse(task.cleanup_due())
        task._cleanup_progress = 20
        self.assertTrue(task.cleanup_due())
        task.config = {'定期分解': False, '分解间隔': 20}
        self.assertFalse(task.cleanup_due())

    def test_account_result_counts_cleanup_progress(self):
        task = self.task
        task.config = {'模式': '探险', '轮次': 20, '超时时间': 0,
                       '定期分解': True, '分解间隔': 20}
        task.current_round = 20
        task._round_result_counted = False
        task._leaving_mission = True
        task._session_rounds = 0
        task._cleanup_progress = 0
        task.info_set = lambda *a, **k: None
        task.account_result()
        self.assertEqual(task._cleanup_progress, 20)

    def test_account_returned_to_dark_counts_without_result_page(self):
        """20 轮后直接回委托页（没有结算页）也要把轮次计入分解进度。"""
        task = self.task
        task.config = {'模式': '探险', '轮次': 20, '超时时间': 0,
                       '定期分解': True, '分解间隔': 20}
        task.current_round = 20
        task._round_result_counted = False
        task._session_rounds = 0
        task._cleanup_progress = 0
        task.info_set = lambda *a, **k: None
        task.log_info = lambda *a, **k: None
        task.account_returned_to_dark()
        self.assertEqual(task._cleanup_progress, 20)
        self.assertTrue(task.cleanup_due())
        task.account_returned_to_dark()
        self.assertEqual(task._cleanup_progress, 20, '同一局不能重复计入')

    def test_cleanup_flow_click_order(self):
        task = self.task
        state = {'name': 'activity'}
        clicks = []

        def click(coord, name=None, **kwargs):
            clicks.append(name)
            state['name'] = {
                'cleanup_bag': 'bag',
                'cleanup_warehouse': 'rework',
                'cleanup_reform_tab': 'reform',
                'cleanup_auto_select': 'auto_dialog',
                'cleanup_auto_confirm': 'selected',
                'cleanup_dismantle': 'confirm_dialog',
                'cleanup_dismantle_confirm': 'reform',
                'cleanup_temp_bag': 'temp',
                'cleanup_temp_close': 'bag',
            }.get(name, state['name'])

        def press_esc(*args, **kwargs):
            # 仓库/装备改造页按 ESC 退回背包页；背包页再按 ESC 退到活动页
            state['name'] = 'activity' if state['name'] == 'bag' else 'bag'

        task.config = {'执行方式': '完整流程'}
        task.click_ui_coord = click
        task.click_box_random = lambda *a, **k: None
        task.wait_until = lambda cond, *a, **k: cond()
        task.log_info = lambda *a, **k: None
        task.log_info_notify = lambda *a, **k: None
        task.is_activity_page = lambda: state['name'] == 'activity'
        task.is_bag_page = lambda: state['name'] == 'bag'
        task.is_rework_page = lambda: state['name'] in (
            'rework', 'reform', 'auto_dialog', 'selected', 'confirm_dialog')
        task.is_reform_panel = lambda: state['name'] == 'reform'
        task.is_auto_select_dialog = lambda: state['name'] == 'auto_dialog'
        task.is_selected_panel = lambda: state['name'] == 'selected'
        task.is_dismantle_button = lambda: state['name'] == 'selected'
        task.is_dismantle_confirm_dialog = lambda: state['name'] == 'confirm_dialog'
        task.is_temp_bag_dialog = lambda: state['name'] == 'temp'
        task.is_temp_bag_empty = lambda: state['name'] == 'temp'
        task.go_to_activity_page = lambda *a, **k: (state.__setitem__('name', 'activity') or True)
        task.release_pointer_lock = lambda *a, **k: None
        task.release_modifiers = lambda *a, **k: None
        task.send_key = press_esc
        task.handle_unknown_screen = lambda *a, **k: None
        # 本用例只验点击顺序：切页签 / 换装 / 存仓库 / OCR 找按钮都打桩跳过，
        # 别在单测里去跑真实 OCR 和网格扫描。
        task.switch_bag_tab = lambda *a, **k: True
        task.switch_warehouse_tab = lambda *a, **k: True
        task.auto_equip_upgrades = lambda *a, **k: None
        task.move_kept_equipment_to_warehouse = lambda *a, **k: True
        task.find_reform_tab = lambda: None
        task.find_dismantle_confirm_button = lambda: None
        task.find_temp_bag_take_all = lambda: None

        self.assertTrue(task.perform_equipment_cleanup('测试'))
        self.assertEqual(clicks, [
            'cleanup_bag', 'cleanup_warehouse', 'cleanup_reform_tab',
            'cleanup_auto_select', 'cleanup_auto_confirm',
            'cleanup_dismantle', 'cleanup_dismantle_confirm',
            'cleanup_auto_select', 'cleanup_auto_confirm',
            'cleanup_dismantle', 'cleanup_dismantle_confirm',
            'cleanup_temp_bag', 'cleanup_temp_close',
        ])
        self.assertEqual(state['name'], 'activity')


if __name__ == '__main__':
    unittest.main()
