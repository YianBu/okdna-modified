"""独立小工具：装备筛选器。

放在任务页「小工具」分组里，点运行就从当前界面走回活动页/背包，执行：
  换更强 -> 太古/暗金按 Space 收藏 -> 分解未收藏 -> 保留件右键存仓库。
暗黑任务达到分解间隔时也直接调用这个工具的同一套流程。
"""

import time

from qfluentwidgets import FluentIcon

from ok import Logger, TaskDisabledException

from src.dna_ui.Defs import COORD
from src.tasks.CommissionsTask import CommissionsTask
from src.tasks.DNAOneTimeTask import DNAOneTimeTask
from src.tasks.DnaMenuNavigationMixin import DnaMenuNavigationMixin
from src.tasks.fullauto.EquipmentCleanupMixin import EquipmentCleanupMixin

logger = Logger.get_logger(__name__)


class EquipmentFilterTask(DNAOneTimeTask, EquipmentCleanupMixin,
                          DnaMenuNavigationMixin, CommissionsTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = "icons/tasks/equipment_filter.svg"
        self.name = "装备筛选器"
        self.description = "换更强 · 收藏太古/暗金 · 分解 · 存仓库"
        self.group_name = "小工具"
        self.group_icon = FluentIcon.DEVELOPER_TOOLS
        self.action_timeout = 20
        self._last_world_esc = 0

        self.default_config.update({
            "执行方式": "完整流程",
            "收藏太古与暗金装备": True,
            "跳过空格子": True,
        })
        self.config_description.update({
            "执行方式": "只筛选：换装+收藏；筛选并分解：再加分解；完整流程：再加保留件存仓库",
            "收藏太古与暗金装备": "候选带红色太古星标或「暗金装备」时先按 Space 收藏；身上是这类装备时也不会换成普通装备，避免旧装备掉进分解池",
            "跳过空格子": "背包没填满时，先看格子图标；明显空的格子不悬停，节省时间",
        })
        self.config_type["执行方式"] = {
            "type": "drop_down",
            "options": ["只筛选", "筛选并分解", "完整流程"],
        }

        for key in ("保留装备存入仓库", "同时分解未收藏装备"):
            self.default_config.pop(key, None)
            self.config_description.pop(key, None)
            self.config_type.pop(key, None)

    def load_config(self):
        super().load_config()
        # 兼容旧存档：把原来的两个开关折算成「执行方式」，再删掉旧键。
        if "执行方式" not in self.config:
            if self.config.get("同时分解未收藏装备") is False:
                self.config["执行方式"] = "只筛选"
            elif self.config.get("保留装备存入仓库") is False:
                self.config["执行方式"] = "筛选并分解"
            else:
                self.config["执行方式"] = "完整流程"
        for key in ("保留装备存入仓库", "同时分解未收藏装备"):
            self.config.pop(key, None)

    def run(self):
        DNAOneTimeTask.run(self)
        self.move_mouse_to_safe_position(save_current_pos=False)
        try:
            return self.run_filter_tool()
        except TaskDisabledException:
            pass
        except Exception as e:
            logger.error("EquipmentFilterTask error", e)
            raise

    def run_filter_tool(self):
        self.log_info("装备筛选器：小工具启动")
        if not self.go_to_activity_page():
            self.log_info_notify("装备筛选器：请先回到活动页、背包页或大世界再运行")
            return False
        return self.perform_equipment_cleanup(reason="小工具手动运行", skip_navigation=True)

    def go_to_activity_page(self, timeout=30):
        """小工具的轻量导航：结算/背包/改造页 -> 活动页。"""
        deadline = time.time() + timeout
        esc_count = 0
        unknown_esc = 0
        while time.time() < deadline:
            if self.is_activity_page():
                return True
            if self.find_result_again_btn():
                self.click_ui_coord(COORD.RESULT_QUIT, name="filter_result_quit",
                                    after_sleep=1.0)
                continue
            if (self.is_bag_page() or self.is_rework_page() or self.is_temp_bag_dialog()
                    or self.is_auto_select_dialog() or self.is_selected_panel()
                    or self.is_dismantle_button() or self.is_dismantle_confirm_dialog()):
                if esc_count < 8:
                    self._press_esc()
                    esc_count += 1
                    continue
            if self.find_esc_menu():
                self.leave_mission_once()
                continue
            is_menu, tile = self.find_main_menu_tile("活动")
            if is_menu and tile is not None:
                self.log_info("装备筛选器：主菜单点「活动」")
                self.click_box_random(tile, after_sleep=1.2)
                continue
            if self.is_open_world():
                self.press_esc_to_main_menu()
                continue
            # 委托模式页等「活动页的子页」没有专门判据：轻按 ESC 退回上一层。
            if unknown_esc < 4:
                self._press_esc()
                unknown_esc += 1
                continue
            self.sleep(0.5)
        return self.is_activity_page()
