from qfluentwidgets import FluentIcon
import time

from ok import Logger, TaskDisabledException

from src.char.CharacterRotation import rotations_for
from src.char.CharacterRotationMixin import CharacterRotationMixin
from src.dna_ui.Defs import COORD
from src.tasks.AutoExpulsion import AutoExpulsion
from src.tasks.CommissionsTask import Mission
from src.tasks.DNAOneTimeTask import DNAOneTimeTask
from src.tasks.DnaMenuNavigationMixin import DnaMenuNavigationMixin
from src.tasks.fullauto.AutoRoundsMixin import AutoRoundsMixin
from src.tasks.fullauto.DungeonActionLogic import (
    MODE_DEFENCE,
    MODE_EXPLORATION,
)
from src.tasks.fullauto.DungeonActionMixin import DungeonActionMixin
from src.tasks.fullauto.EquipmentCleanupMixin import EquipmentCleanupMixin
from src.tasks.fullauto.EquipmentFilterTask import EquipmentFilterTask

logger = Logger.get_logger(__name__)

# 「模式」下拉里的三项。探险 / 扼守 进本后要判图 + 走位（和自动探险 / 自动扼守
# 共用 DungeonActionLogic 那套）；驱离只站着放技能（和自动驱离一样）。
MODE_DRIVE = "驱离"
DARK_MODES = (MODE_EXPLORATION, MODE_DEFENCE, MODE_DRIVE)
WALK_MODES = (MODE_EXPLORATION, MODE_DEFENCE)

# 模式卡片文字（底部那一条）与「开始挑战」按钮的文字判据。
DARK_MODE_TEXT = {
    MODE_EXPLORATION: "探险",
    MODE_DEFENCE: "扼守",
    MODE_DRIVE: "驱离",
}
# 暗黑局内 HUD 左上角的任务行。新版 HUD 没有 Q 终极技图标，lv_text 模板也可能
# 匹配不上（实测在 1600x900 的新界面里 in_team 为假），所以用左上角文字兜底。
# 探险是「当前轮次: N」，扼守是「保护…波次 x/y」，驱离也走「当前轮次」。
DARK_HUD_TEXTS = ("当前轮次", "当前波次", "调查目标", "保护目标", "守护目标", "波次",
                  "驱离", "已驱逐")

# 页面 OCR 缓存：主循环 0.1 秒一圈，别每圈都跑两次 OCR。
DARK_PAGE_CACHE_SECONDS = 1.0

# 单局超时（秒，0 = 不限制）。默认不限：探险 / 扼守 一局可能打很久。
DEFAULT_TIMEOUT = 0

# 连续几次「放弃挑战」失败就停任务，避免云游戏断线时整晚按 ESC。
MAX_GIVE_UP_FAILURES = 2
# 定期分解：默认每 20 轮（探险/扼守）或 20 次副本（驱离）分解一次装备。
DEFAULT_CLEANUP_INTERVAL = 20


class AutoDarkTask(AutoRoundsMixin, EquipmentCleanupMixin, DnaMenuNavigationMixin,
                   DungeonActionMixin, CharacterRotationMixin, AutoExpulsion):
    character_config_key = "使用角色"
    """全自动「暗黑」：在委托模式选择页选 探险 / 扼守 / 驱离 后直接开打。

    和原版三个任务的关系：
      * 探险 -> 复用「自动探险/无尽」的判图 + 走位（DungeonActionMixin）；
      * 扼守 -> 复用「自动扼守/无尽」的判图 + 走位；
      * 驱离 -> 复用「自动驱离」的站桩放技能。
    局内的波次 / 行动抉择 / 结算 / 再次进行都还是 CommissionsTask 那一套。

    唯一的区别是「识别进本」：新页面不是旧的密函开始界面，底部有四张模式卡，
    「开始挑战」按钮在 y≈661。这里先按底部文字认出页面，点选配置的模式，再点
    开始挑战。之后如果游戏因为刷新/掉线把我们丢回大世界，会按
    大世界 -> ESC 主菜单 -> 活动 -> 左侧第一个「步入梦乡」自己走回来。

    开打前会关游戏内「自动轮次」；每达到「分解间隔」（默认 20 轮 / 20 次副本）会回
    活动页调用「小工具 / 装备筛选器」：换更强、收藏太古/暗金、分解未收藏、保留件存仓库，
    再重新进入暗黑。
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = "icons/tasks/auto_dark.svg"
        self.name = "暗黑"
        self.description = "全自动"
        self.group_name = "活动"
        self.group_icon = FluentIcon.GAME

        # 「模式」放最前面：这是本任务最主要的配置。
        self.default_config.pop("超时时间", None)
        self.default_config.update({
            "模式": MODE_EXPLORATION,
            "使用角色": "伊薇",
            "超时时间": DEFAULT_TIMEOUT,
            "定期分解": True,
            "分解间隔": DEFAULT_CLEANUP_INTERVAL,
        })
        self.config_description.update({
            "模式": "选择要跑的模式：探险 / 扼守 / 驱离",
            "使用角色": "驱离模式按伊薇的角色循环放技能；没有配置手法时退回全局技能设定",
            "超时时间": "一局最多打多少秒，超时后放弃重开（0 = 不限制）",
            "定期分解": "每打满设定的轮次/副本次数后，回活动页调用「装备筛选器」清理背包",
            "分解间隔": "探险 / 扼守每局打满这么多轮就撤离分解；驱离每打这么多次副本分解一次",
        })
        self.config_type["模式"] = {
            "type": "drop_down",
            "options": list(DARK_MODES),
        }
        self.rotation_table = rotations_for("drive")
        self.config_type["使用角色"] = {
            "type": "drop_down",
            "options": list(self.rotation_table),
        }

        # 兼容旧存档：删掉已废弃的「轮次」和「平地走位」两项，避免界面继续显示。
        for key in ("轮次", "平地走位"):
            self.default_config.pop(key, None)
            self.config_description.pop(key, None)
            self.config_type.pop(key, None)
            try:
                self.config.pop(key, None)
            except Exception:
                pass

        # 「自动换更强装备」已经独立成「小工具 / 装备筛选器」，暗黑任务直接调它。
        self.default_config.pop("自动换更强装备", None)
        self.config_description.pop("自动换更强装备", None)
        self.config_type.pop("自动换更强装备", None)
        try:
            self.config.pop("自动换更强装备", None)
        except Exception:
            pass

        # 驱离保留「挂机模式 / 开局向前走」用于进本移动；探险/扼守的走位仍是固定录制路线。
        for key in ("随机游走",):
            self.default_config.pop(key, None)
            self.config_description.pop(key, None)

        # 云游戏实拍帧糊、模板分低，识别弹窗会有假阴性，给足重试轮次。
        self.action_timeout = 20
        self.count = 0
        self.current_round = 0
        self._dungeon_mode = MODE_EXPLORATION
        self._walked_this_mission = False
        self._entered_mission = False
        self._round_counted = False
        self._round_result_counted = False
        self._leaving_mission = False
        self._give_up_failures = 0
        self._session_rounds = 0
        self._cleanup_progress = 0
        self._round_progress_base = 0
        self.runtime_state = {"start_time": 0}
        # 页面 OCR 缓存
        self._dark_page_cache = None
        self._dark_page_cache_time = 0
        # 活动页左侧「步入梦乡」的点击尝试次数：单点 / 双击 / 换位置轮换。
        self._activity_entry_attempts = 0
        self._activity_entry_stuck_notified = False
        # 新版结算页（图15）底部按钮 OCR 缓存
        self._dark_result_cache = None
        self._dark_result_cache_time = 0
        # 新 HUD 的 in_team 文字兜底缓存（主循环 0.1 秒一圈，别每圈都 OCR）
        self._dark_in_team_cache = None
        self._dark_in_team_cache_time = 0
        # 大世界按 ESC 开菜单的冷却
        self._last_world_esc = 0

    # ------------------------------------------------------------------
    # 配置 / 启动
    # ------------------------------------------------------------------
    def selected_mode(self):
        mode = self.config.get("模式", MODE_EXPLORATION)
        return mode if mode in DARK_MODES else MODE_EXPLORATION

    def in_team(self, frame=None):
        """局内判据：先走原版的 lv_text / Q 键图标，再补认暗黑新 HUD 左上角的「当前轮次」。

        用户给的新实拍里，左下角等级文字和右下角 Q 键都没有了（右下是召唤/支援），
        原版 in_team 会误判成“不在局内”，任务就会去点委托页/按 ESC。这里只在本任务里补一条
        文字判据；其它任务不受影响。
        """
        if super().in_team(frame=frame):
            return True
        now = time.time()
        if frame is None and self._dark_in_team_cache is not None \
                and now - self._dark_in_team_cache_time < 0.3:
            return self._dark_in_team_cache
        box = self.screen_box("DARK_HUD_ROUND")
        self.draw_boxes(box.name, box, "blue")
        result = any(needle in item.name
                     for item in self.ocr(box=box, frame=frame, match=None) or []
                     for needle in DARK_HUD_TEXTS)
        if frame is None:
            self._dark_in_team_cache = result
            self._dark_in_team_cache_time = now
        return result

    def is_walk_mode(self):
        return self.selected_mode() in WALK_MODES

    def rounds_per_mission(self):
        """探险 / 扼守这一局还要打多少轮：补到「分解间隔」为止。

        正常是从 0 打到 20；如果上一局提前结束（例如 10 轮），进度已经是 10，
        这一局只打剩下的 10 轮，保证总进度到 20 就撤离分解。
        """
        return max(1, self.cleanup_interval() - self._round_progress_base)

    def mission_timeout(self):
        try:
            return max(0, int(self.config.get("超时时间", DEFAULT_TIMEOUT)))
        except (TypeError, ValueError):
            return DEFAULT_TIMEOUT

    def cleanup_enabled(self):
        return bool(self.config.get("定期分解", True))

    def cleanup_interval(self):
        try:
            return max(1, int(self.config.get("分解间隔", DEFAULT_CLEANUP_INTERVAL)))
        except (TypeError, ValueError):
            return DEFAULT_CLEANUP_INTERVAL

    def cleanup_due(self):
        return (self.cleanup_enabled()
                and self._cleanup_progress >= self.cleanup_interval())

    def run_equipment_filter_tool(self, reason=""):
        """暗黑不自己改装备，直接调用独立小工具的完整流程。"""
        try:
            tool = self.get_task_by_class(EquipmentFilterTask)
        except Exception:
            tool = None
        if tool is not None:
            # 调用前暗黑已经确认回到活动页，跳过工具自己的导航，避免再按一次 ESC。
            return tool.perform_equipment_cleanup(reason=reason, skip_navigation=True,
                                                 mode="完整流程")
        return self.perform_equipment_cleanup(reason=reason, mode="完整流程")

    def load_config(self):
        super().load_config()
        # 旧存档里的「自动换更强装备」已迁到小工具，删掉避免继续显示。
        self.config.pop("自动换更强装备", None)

    def update_cleanup_info(self):
        self.info_set("分解进度", f"{self._cleanup_progress}/{self.cleanup_interval()}")

    def run(self):
        DNAOneTimeTask.run(self)
        self.move_mouse_to_safe_position(save_current_pos=False)
        self.set_check_monthly_card()
        self._dungeon_mode = self.selected_mode()
        self.setup_character()
        self._cleanup_progress = 0
        self.info_set("当前模式", self._dungeon_mode)
        self.info_set("累计轮次", 0)
        self.update_cleanup_info()
        try:
            return self.do_run()
        except TaskDisabledException:
            pass
        except Exception as e:
            logger.error("AutoDarkTask error", e)
            raise

    # ------------------------------------------------------------------
    # 主循环
    # ------------------------------------------------------------------
    def do_run(self):
        self.init_all()
        self.load_char()
        self.wait_for_start_state()

        while True:
            # 结算界面优先：新结算页后面还留着局内 HUD，in_team() 可能仍为真；
            # 先判结算页，避免把结算页当局内继续放技能/按 ESC。
            if self.find_result_again_btn():
                self.handle_result()
                continue

            if self.in_team():
                self._entered_mission = True
                self.handle_in_mission()
                self.sleep(0.1)
                continue

            # 模式选择页：选配置的模式并开始挑战。
            if self.is_dark_page():
                # 20 轮/一次副本结束后，游戏可能直接回委托页（不经过结算页）。
                # 这时必须在这里补结算，否则分解进度永远不会涨。
                if self._entered_mission:
                    self.account_returned_to_dark()
                self._entered_mission = False
                if self.cleanup_due():
                    self.log_info(f"分解进度 {self._cleanup_progress}/{self.cleanup_interval()}，"
                                  "先回活动页分解装备")
                    if self.go_to_activity_page():
                        if not self.run_equipment_filter_tool(reason="回到委托页时达到分解间隔"):
                            self.log_info("本次装备筛选/分解没完整走完，进度已清零，下一轮再试")
                        self._cleanup_progress = 0
                        self.update_cleanup_info()
                        self.init_all()
                        continue
                    self.log_info("没能回到活动页，先继续下一局，下次回委托页再试分解")
                if not self.enter_selected_mode():
                    self.sleep(0.5)
                continue

            status = self.handle_mission_interface(stop_func=self.dark_stop_func)
            if status == Mission.START:
                if self.wait_until(self.in_team, time_out=30, raise_if_not_found=False):
                    self.init_all()
                    self._entered_mission = True
                    self.handle_mission_start()
            elif status == Mission.STOP:
                self.leave_for_rounds()
            elif status == Mission.CONTINUE:
                self.init_for_next_round()
                self.wait_until(self.in_team, time_out=self.action_timeout,
                                raise_if_not_found=False)
            elif status is False:
                # 既不在局内、也不是任何认得出的委托界面：尝试走回委托页。
                self.handle_unknown_screen()

            self.sleep(0.1)

    def init_all(self):
        """新一局开始：轮次、走位、超时计时全部归零。"""
        self.skill_tick.reset()
        self._mission_started = False
        self.reset_sequence_state()
        self._round_progress_base = self._cleanup_progress
        self.current_round = 0
        self._round_counted = False
        self._round_result_counted = False
        self._leaving_mission = False
        self._walked_this_mission = False
        self.runtime_state = {"start_time": 0}
        self.info_set("当前轮次", 0)

    def init_for_next_round(self):
        """「继续挑战」之后只看本局剩余部分的超时计时；走位不重复。"""
        self.runtime_state = {"start_time": 0}

    # ------------------------------------------------------------------
    # 进本后：探险 / 扼守 每局判图 + 走位一次；驱离只放技能
    # ------------------------------------------------------------------
    def walk_when_entered(self):
        if not self.is_walk_mode() or self._walked_this_mission:
            return
        self._walked_this_mission = True
        self.log_info("已进入副本：判地图并执行对应走位")
        self.walk_to_aim(delay=2)

    def handle_in_mission(self):
        self._round_counted = False
        if self.runtime_state.get("start_time", 0) == 0:
            self.runtime_state["start_time"] = time.time()
            self.count += 1

        if self.is_walk_mode():
            self.walk_when_entered()
        else:
            # 驱离：先按「挂机模式/开局向前走」做进本移动，再按伊薇角色循环放技能。
            if not self.move_on_begin():
                return

        timeout = self.mission_timeout()
        if timeout and time.time() - self.runtime_state["start_time"] >= timeout:
            self.log_info(f"本局已打 {timeout} 秒，放弃后重新进本")
            self.runtime_state["start_time"] = 0
            self.give_up_mission()
            return

        if self.is_walk_mode():
            self.skill_tick()
        else:
            self.play_character_sequence()

    def handle_mission_start(self):
        """从「再次进行」进入新一局时的开局处理（和原委托任务一致）。"""
        self._give_up_failures = 0
        if not self.is_walk_mode():
            self.sleep(2)
            self.log_info("任务开始")
            return
        self.walk_when_entered()
        if not self.in_team():
            self.log_info("走位后已不在副本内，等待重新进本")
            return
        time_out = self.action_timeout + 10
        self.log_info(f"走位完成，等待战斗开始，{time_out} 秒后超时")
        if not self.wait_until(lambda: self.is_in_combat() or self.find_esc_menu(),
                               post_action=self.get_wave_info, time_out=time_out):
            self.log_info("等待战斗开始超时，打开菜单重新开始")
            self.open_in_mission_menu()
        else:
            self.log_info("战斗开始")

    def dark_stop_func(self):
        """行动抉择弹窗出现时调用：探险 / 扼守 达到配置轮次就撤离；驱离不停。"""
        self.get_round_info()
        if not self.is_walk_mode():
            return False
        # 探险/扼守按「本局起始进度 + 当前轮次」实时累计，不等结算页。
        self._cleanup_progress = self._round_progress_base + max(0, self.current_round)
        self.update_cleanup_info()
        rounds = self.rounds_per_mission()
        return rounds > 0 and self.current_round >= rounds

    def leave_for_rounds(self):
        self.log_info(f"本局已打满 {self.rounds_per_mission()} 轮，撤离后重新进本")
        self._leaving_mission = True
        # 这是从行动抉择主动撤离：只点一次「撤离」，然后等结算页出来。
        # 不要再走 quit_mission 的 ESC 兜底 —— 结算页出现后多按一次 ESC 会把结算页退掉，
        # 分解进度和分解流程都会丢。
        if self.find_action_dialog_retreat():
            self.click_ui_coord(COORD.ACTION_RETREAT, name="round_retreat", after_sleep=1.0)
            self.wait_until(self.find_result_again_btn, time_out=10, raise_if_not_found=False)
            return
        retreat = self.find_retreat_button()
        if retreat is not None:
            self._click_detected(retreat, name="round_retreat_text", after_sleep=1.0)
            self.wait_until(self.find_result_again_btn, time_out=10, raise_if_not_found=False)
            return
        # 认不出行动抉择才退回统一撤离状态机。
        self.quit_mission()

    def leave_mission_once(self):
        """结算页已经是「离开局内」：别再按 ESC 把结算页关掉。"""
        if self.find_result_again_btn() is not None:
            return True
        return super().leave_mission_once()

    # ------------------------------------------------------------------
    # 结算 / 轮次统计
    # ------------------------------------------------------------------
    def handle_result(self):
        """结算界面：结算这一局，然后点「再次进行」。"""
        self.account_result()
        if self.cleanup_due():
            self.log_info(f"分解进度 {self._cleanup_progress}/{self.cleanup_interval()}，"
                          "先回活动页分解装备")
            if self.go_to_activity_page():
                if not self.run_equipment_filter_tool(reason="达到设定轮次/副本次数"):
                    self.log_info("本次装备筛选/分解没完整走完，进度已清零，下一轮再试")
                self._cleanup_progress = 0
                self.update_cleanup_info()
                # 不管分解是否完整走完，都不要在结算页继续点「再次进行」：
                # 此时人已经离开结算页，交给主循环从活动页重新进入暗黑。
                self._entered_mission = False
                self.init_all()
                return
            self.log_info("没能回到活动页，先继续下一局，下次结算再试分解")

        # 结算页也有「自动轮次」开关；如果开着，点「再次进行」会直接连续挑战，
        # 所以这里也确认一次（关闭状态不会误点）。
        if self.ensure_auto_rounds_off():
            self.log_info("结算页「自动轮次」已关闭")
        else:
            self.log_info("结算页「自动轮次」没关掉，按当前状态继续")

        target = self.find_result_again_btn()
        self.log_info("任务结算：点击「再次进行」")
        if not self._click_detected(target, name="dark_result_again", after_sleep=0.5):
            self.click_ui_coord(COORD.RESULT_AGAIN, name="dark_result_again_fixed",
                                after_sleep=0.5)
        # 文字兜底有缓存，点完清掉，避免下一帧把同一张结算页再点一次。
        self._result_again_text_cache = None
        self._dark_result_cache = None
        left = self.wait_until(lambda: self.in_team() or self.is_dark_page(force=True)
                               or not self.find_result_again_btn(),
                               time_out=15, raise_if_not_found=False)
        if not left:
            # 还停在结算页：这一局已经统计过了，别下一圈再 +1；只重试点击。
            self.log_info("结算界面没有离开，稍后重试「再次进行」")
            return
        # 这一局已经结算过；如果「再次进行」落到委托页/活动页，不要让
        # account_returned_to_dark 再记一次。真正进本后 do_run 会重新置 True。
        self._entered_mission = False
        self.init_all()

    # ------------------------------------------------------------------
    # 新版结算页（图15）：底部「再次进行 / 退出委托」
    # ------------------------------------------------------------------
    def dark_result_buttons(self, ttl=0.5):
        """OCR 新版结算页底部两个按钮，0.5 秒缓存。"""
        now = time.time()
        if self._dark_result_cache is not None \
                and now - self._dark_result_cache_time < ttl:
            return self._dark_result_cache
        box = self.screen_box("DARK_RESULT_BUTTONS")
        self.draw_boxes(box.name, box, "blue")
        items = list(self.ocr(box=box, match=None) or [])
        self._dark_result_cache = items
        self._dark_result_cache_time = now
        return items

    def find_dark_result_again_text(self):
        return next((item for item in self.dark_result_buttons()
                     if "再次进行" in item.name), None)

    def find_dark_result_quit(self):
        return next((item for item in self.dark_result_buttons()
                     if "退出委托" in item.name), None)

    def find_result_again_btn(self, threshold=0):
        """新版结算页用底部文字「再次进行」兜底；老版模板/文字先走基类。"""
        found = super().find_result_again_btn(threshold=threshold)
        if found is not None:
            return found
        return self.find_dark_result_again_text()

    def is_dark_result_page(self):
        if self.find_result_again_btn() is not None or self.find_dark_result_quit() is not None:
            return True
        box = self.screen_box("DARK_RESULT_TITLE")
        self.draw_boxes(box.name, box, "blue")
        return any("委托完成" in item.name for item in self.ocr(box=box, match=None) or [])

    def account_result(self):
        """每次结算只统计一次；探险 / 扼守 补计最后一波没出行动抉择的那一轮。"""
        if self._round_result_counted:
            return
        self._round_result_counted = True
        if self.is_walk_mode():
            played = max(0, self.current_round)
            cap = self.rounds_per_mission()
            missing_last = 0
            if not self._leaving_mission and (cap <= 0 or played < cap):
                # 最后一波打完有时直接进结算，没有行动抉择可以数。
                missing_last = 1
            self._session_rounds += played + missing_last
            # _cleanup_progress 已在 dark_stop_func 里实时算到 base+played；这里只补最后一轮。
            self._cleanup_progress = max(self._cleanup_progress,
                                         self._round_progress_base + played + missing_last)
        else:
            # 驱离没有波次信号：进一次结算界面算一轮。
            self._session_rounds += 1
            self._cleanup_progress += 1
        self.current_round = 0
        self.info_set("当前轮次", 0)
        self.info_set("累计轮次", self._session_rounds)
        self.update_cleanup_info()

    def account_returned_to_dark(self):
        """没有结算页、直接回到委托页时，把刚打完的这一局补记进去。

        探险/扼守按本局实际打到的轮次计；驱离每回一次委托页算一次副本。
        同一个结算/回页只用 `_round_result_counted` 记一次，避免结算页已经记过
        又在这里重复加。
        """
        if self._round_result_counted:
            return
        self._round_result_counted = True
        if self.is_walk_mode():
            played = max(0, self.current_round)
            cap = self.rounds_per_mission()
            missing_last = 1 if (not self._leaving_mission
                                 and (cap <= 0 or played < cap)) else 0
            self._session_rounds += played + missing_last
            self._cleanup_progress = max(self._cleanup_progress,
                                         self._round_progress_base + played + missing_last)
            self.log_info(f"回到委托页：本局计入 {played + missing_last} 轮，"
                          f"分解进度 {self._cleanup_progress}/{self.cleanup_interval()}")
        else:
            self._session_rounds += 1
            self._cleanup_progress += 1
            self.log_info(f"回到委托页：驱离计入 1 次副本，"
                          f"分解进度 {self._cleanup_progress}/{self.cleanup_interval()}")
        self.current_round = 0
        self.info_set("当前轮次", 0)
        self.info_set("累计轮次", self._session_rounds)
        self.update_cleanup_info()

    # ------------------------------------------------------------------
    # 模式选择页（暗黑 / 委托页）
    # ------------------------------------------------------------------
    def scan_dark_page(self, force=False, ttl=DARK_PAGE_CACHE_SECONDS):
        """OCR 底部模式卡 + 「开始挑战」按钮，返回页面判据和控件框。

        返回 {"on_page": bool, "cards": {模式: Box}, "start": Box|None}。
        只框底部文字条，不碰上方大标题（那里也有「探险/更多升华经验」）。
        """
        now = time.time()
        if not force and self._dark_page_cache is not None \
                and now - self._dark_page_cache_time < ttl:
            return self._dark_page_cache

        cards = {}
        box = self.screen_box("DARK_MODE_CARDS")
        self.draw_boxes(box.name, box, "blue")
        for item in self.ocr(box=box, match=None) or []:
            name = item.name.strip()
            for mode, needle in DARK_MODE_TEXT.items():
                if needle in name and mode not in cards:
                    cards[mode] = item

        start = None
        start_box = self.screen_box("DARK_START_TEXT")
        self.draw_boxes(start_box.name, start_box, "blue")
        # 不用 match=：OCR 翻译层可能把中文正则翻成别的语言，直接在结果里找子串。
        found = [item for item in self.ocr(box=start_box, match=None) or []
                 if "开始挑战" in item.name]
        if found:
            start = found[0]

        data = {
            # 三张卡能认到两张就说明在这一页；「开始挑战」按钮只是点击目标。
            "on_page": len(cards) >= 2,
            "cards": cards,
            "start": start,
        }
        self._dark_page_cache = data
        self._dark_page_cache_time = now
        return data

    def is_dark_page(self, force=False):
        return self.scan_dark_page(force=force)["on_page"]

    def dark_title_text(self):
        """页面大标题（探险/更多升华经验 这类），用来确认模式卡片真的切过去了。"""
        box = self.screen_box("DARK_TITLE")
        self.draw_boxes(box.name, box, "blue")
        return " ".join(item.name for item in self.ocr(box=box, match=None) or [])

    def select_mode_card(self, data, mode):
        """点选模式卡并确认大标题已切到该模式；失败时换固定坐标再点一次。"""
        for attempt in range(3):
            card = data["cards"].get(mode)
            clicked = self._click_detected(card, name=f"dark_mode_{mode}", after_sleep=0.5)
            if not clicked:
                coord = COORD.DARK_MODE_CARD.get(mode)
                if coord is not None:
                    self.click_ui_coord(coord, name=f"dark_mode_{mode}_fixed", after_sleep=0.5)
            if mode in self.dark_title_text():
                return True
            if attempt == 0:
                # 第一次点文字没切过去时，第二次点卡片播图区（固定坐标）再试。
                coord = COORD.DARK_MODE_CARD.get(mode)
                if coord is not None:
                    self.click_ui_coord(coord, name=f"dark_mode_{mode}_art", after_sleep=0.5)
                    if mode in self.dark_title_text():
                        return True
            self.log_info(f"模式「{mode}」还没有切过去（第 {attempt + 1} 次），重试")
        return False

    def enter_selected_mode(self):
        """在当前模式选择页选配置的模式，再点「开始挑战」。"""
        data = self.scan_dark_page(force=True)
        if not data["on_page"]:
            return False

        mode = self.selected_mode()
        self._dungeon_mode = mode
        self.info_set("当前模式", mode)

        if not self.select_mode_card(data, mode):
            self.log_info(f"没能确认模式「{mode}」已选中，按当前界面继续（检查日志/截图）")

        # 选卡后页面会轻微刷新一下，先重新取一次页面数据；「自动轮次」面板的位置会随
        # 模式切换（探险/扼守 y≈586，驱离 y≈518），所以要在切完模式之后再关它。
        data = self.scan_dark_page(force=True)
        # 游戏内「自动轮次 / 自动连战」开着会自己连续挑战，脚本的轮次统计和撤离时机会对
        # 不上；和自动开密函一样，开打前先把它关掉。关不掉就按当前状态继续，日志留痕。
        if self.ensure_auto_rounds_off():
            self.log_info("游戏内「自动轮次」已关闭")
        else:
            self.log_info("游戏内「自动轮次」没关掉，按当前状态继续")

        start = data["start"]
        self.log_info(f"暗黑：模式「{mode}」，点击开始挑战")
        if not self._click_detected(start, name="dark_start", after_sleep=0.2):
            self.click_ui_coord(COORD.DARK_START, name="dark_start_fixed", after_sleep=0.2)

        # 缓存作废，避免下一圈在淡出动画里还当成同一页再点一次。
        self._dark_page_cache = None
        self.init_all()
        self._entered_mission = False
        # 直接等进本；没进去就交给主循环重试（页还在就会再点一次）。
        if self.wait_until(self.in_team, time_out=30, raise_if_not_found=False):
            self._entered_mission = True
            return True
        self.log_info("点击开始挑战后 30 秒仍未进本，稍后重试")
        return False

    # ------------------------------------------------------------------
    # 启动 / 兜底导航
    # ------------------------------------------------------------------
    def wait_for_start_state(self, time_out=300):
        """等界面到能开工的状态；认不出就尝试从大世界走回活动页。"""
        deadline = time.time() + time_out
        announced = False
        while time.time() < deadline:
            if self.in_team() or self.is_dark_page() or self.find_result_again_btn():
                return True
            if not announced:
                announced = True
                self.log_info_notify("正在等待「暗黑」委托模式选择页（或局内/结算界面）")
            self.handle_unknown_screen()
            self.sleep(0.5)
        raise Exception("等待「暗黑」委托页超时，请先把游戏停在活动委托页或局内再启动任务")

    def handle_unknown_screen(self):
        """认不出的画面：按 大世界 -> 主菜单 -> 活动 -> 左侧第一个「步入梦乡」走回去。"""
        # 主循环不一定会主动取新帧；这里先取一帧，避免点完还拿旧画面判断。
        try:
            self.next_frame()
        except Exception:
            pass
        if self.find_esc_menu():
            self.leave_mission_once()
            return

        # 旧的单模式开始界面（难度 I-IV + 右下「开始挑战」）：启动时先 ESC 回委托模式页，
        # 保证跑的是配置里选的模式。结算后点「再次进行」再走到这里的情况，主循环会先
        # 在 handle_mission_interface 里直接开打，不会经过这里。
        if self.find_start_interface():
            self.log_info("当前在旧的模式开始界面，按 ESC 回委托模式选择页")
            self.release_pointer_lock()
            self.release_modifiers()
            self.send_key("esc", down_time=0.12)
            self._dark_page_cache = None
            self.sleep(1)
            return

        # 分解流程没走完时可能停在临时背包/背包/改造页：先退出来，别在这里空等。
        if self.is_temp_bag_dialog():
            self.log_info("当前在临时背包弹窗，点空白处关闭")
            self.click_ui_coord(COORD.CLEANUP_TEMP_CLOSE, name="cleanup_temp_close",
                                after_sleep=0.8)
            return
        if (self.is_bag_page() or self.is_rework_page()
                or self.is_auto_select_dialog() or self.is_selected_panel()
                or self.is_dismantle_button() or self.is_dismantle_confirm_dialog()):
            self.log_info("当前在背包/分解流程页，按 ESC 退回")
            self._press_esc()
            return

        # 活动页（图5）：左侧第一张卡就是「步入梦乡」，点它进入暗黑委托页。
        if self.is_activity_page():
            self.enter_activity_first_item()
            return

        # 大世界 ESC 主菜单（图4）：点顶部的「活动」瓦片。
        is_menu, activity_tile = self.find_main_menu_tile("活动")
        if is_menu and activity_tile is not None:
            self.log_info("大世界菜单：点「活动」")
            self.click_box_random(activity_tile, after_sleep=1.2)
            return

        if self.is_open_world():
            self.press_esc_to_main_menu()
            return

        self.sleep(0.3)

    def enter_activity_first_item(self):
        """活动页进入委托：优先点中间的「委托」节点。

        左侧「步入梦乡」卡通常已经选中；这时再点卡不会前进，下一步是点它下方的
        「委托」节点。模板 `activity_commission_entry` 只裁了中间节点（无 UID/玩家名）。
        模板没命中就退回固定坐标；再不行才点一下左侧卡确保活动选中，再点委托。
        """
        self.ensure_game_foreground()
        attempt = self._activity_entry_attempts % 5
        self._activity_entry_attempts += 1

        try:
            node = self.find_one("activity_commission_entry", threshold=0.7)
        except Exception:
            node = None

        def commission_point(icon=False):
            # 只点「委托」图标本身：点是图标下方的文字或节点空隙都不会触发跳转
            # （1600x900 实拍验证：图标中心 (345,447)/(345,462) 能进，文字 y=486 无反应）。
            if node is not None:
                return (int(node.x + node.width / 2),
                        int(node.y + node.height * 0.45))
            return (345, 458)

        def click_commission(icon=False, name="activity_commission_entry"):
            x, y = commission_point(icon=icon)
            self.log_info(f"活动页：点中间的「委托」节点 ({x},{y})")
            self.click(x, y, name=name, after_sleep=0.3)

        def click_left_card():
            """确保「步入梦乡」被选中；只在委托点不进去时用。"""
            try:
                card = self.find_one("activity_dream_entry", threshold=0.7)
            except Exception:
                card = None
            if card is not None:
                self.click(int(card.x + card.width / 2), int(card.y + card.height * 0.7),
                           name="activity_dream_select", after_sleep=0.4)
            else:
                self.click_ui_coord((167, 160), name="activity_dream_select", after_sleep=0.4)

        if attempt == 0:
            click_commission()
        elif attempt == 1:
            click_left_card()
            click_commission()
        elif attempt == 2:
            click_commission(icon=True, name="activity_commission_entry_icon")
        elif attempt == 3:
            x, y = commission_point()
            self.log_info("活动页：双击中间的「委托」节点")
            self.click(x, y, name="activity_commission_entry_double", after_sleep=0.10)
            self.click(x, y, name="activity_commission_entry_double", after_sleep=0.3)
        else:
            click_left_card()
            click_commission(icon=True)

        self._dark_page_cache = None
        try:
            self.next_frame()
        except Exception:
            pass
        self.sleep(0.6)
        self._maybe_notify_activity_entry_stuck()

    def _maybe_notify_activity_entry_stuck(self):
        """连续多次点不进活动卡时留一张图并提醒一次（活动页无 UID/玩家名）。"""
        if self._activity_entry_attempts < 5 or self._activity_entry_stuck_notified:
            return
        self._activity_entry_stuck_notified = True
        try:
            self.screenshot(name="activity_entry_stuck")
        except Exception:
            pass
        self.log_info_notify("活动页「步入梦乡」多次点击没进入，已保存 activity_entry_stuck 截图")

    def is_activity_page(self):
        """活动页判据：左上角标题是「活动」（主菜单的「活动」瓦片在 y≈270，不在框内）。"""
        box = self.screen_box("ACTIVITY_PAGE_TITLE")
        self.draw_boxes(box.name, box, "blue")
        return any(item.name.strip() == "活动"
                   for item in self.ocr(box=box, match=None) or [])

    # ------------------------------------------------------------------
    # 放弃挑战失败上限（和自动开密函一致）
    # ------------------------------------------------------------------
    def give_up_mission(self, timeout=0):
        if super().give_up_mission(timeout=timeout):
            self._give_up_failures = 0
            return True
        self._give_up_failures += 1
        if self._give_up_failures >= MAX_GIVE_UP_FAILURES:
            message = (f"连续 {self._give_up_failures} 次放弃挑战失败"
                       "（ESC 菜单打不开/退不出副本），先停止任务")
            self.log_info_notify(message)
            self.soundBeep()
            raise TaskDisabledException
        self.log_info(f"放弃挑战失败（第 {self._give_up_failures} 次），稍后重试")
        self.sleep(1)
        return False

    # ------------------------------------------------------------------
    # 覆盖基类里会把点击落到旧开始界面/旧结算页的入口
    # ------------------------------------------------------------------
    def start_mission(self, timeout=0):
        if self.is_dark_page(force=True):
            self.enter_selected_mode()
            return
        if self.find_result_again_btn():
            self.handle_result()
            return
        return super().start_mission(timeout=timeout)
