"""装备筛选器 / 定期分解升华装备（暗黑任务与小工具共用）。

流程按用户截图 6-14：
  6 活动页 -> 点「背包」-> 7 背包页 -> 点「仓库/改造」-> 8 仓库/改造页
  -> 点「装备改造」-> 9 回收页 -> 点「一键选择」-> 10 提示框点「确定」
  -> 11 点「确定分解」-> 12 二次确认点「确定分解」-> 回到 7
  -> 点「临时背包」-> 14 -> 关闭后回 7 -> ESC 回 6。

筛选阶段会按 Space 收藏带红色太古星标或「暗金装备」的候选，避免被分解；
分解完再把背包里剩下的保留装备右键存进仓库。

临时背包（14）目前只处理「暂无物品」；有物品时的取出流程等用户给后续截图再补。
界面判据全部用 OCR 文字，不用截图模板，避免把玩家名/UID 带进代码或资源。
"""

import time

from ok import Box

from src.dna_ui.Defs import COORD
from src.tasks.fullauto.equipment_filter_logic import (
    cell_looks_empty,
    favorite_hint,
    protection_reasons,
    split_compare_lines,
    parse_strength,
)


class EquipmentCleanupMixin:

    # ------------------------------------------------------------------
    # 界面判据
    # ------------------------------------------------------------------
    def _ocr_has(self, box_name, needle):
        box = self.screen_box(box_name)
        self.draw_boxes(box.name, box, "blue")
        return any(needle in item.name for item in self.ocr(box=box, match=None) or [])

    def is_bag_page(self):
        """图7 背包页：底部同时有「仓库/改造」和「临时背包」。

        仓库/改造页可能也保留这两个底部按钮，所以必须排除页面标题
        「仓库/改造」，否则存完仓库会把仓库格子当成背包格子。
        """
        if self.is_rework_page() or self.find_reform_tab() is not None:
            return False
        return (self._ocr_has("DISMANTLE_BAG_BUTTONS", "仓库/改造")
                and self._ocr_has("DISMANTLE_BAG_BUTTONS", "临时背包"))

    def is_rework_page(self):
        """图8/9 仓库/改造页（左上角标题）。

        点「仓库」子页后标题可能只显示「仓库」，不一定带「/改造」，
        所以这里认「仓库」即可；背包页左上角不是这个标题。
        """
        box = self.screen_box("DISMANTLE_REWORK_TITLE")
        self.draw_boxes(box.name, box, "blue")
        return any("仓库" in (item.name or "") for item in self.ocr(box=box, match=None) or [])

    def is_reform_panel(self):
        """图9 装备改造页：左侧回收面板里有「一键选择」。"""
        box = self.screen_box("DISMANTLE_RECYCLE_PANEL")
        self.draw_boxes(box.name, box, "blue")
        items = self.ocr(box=box, match=None) or []
        return any("一键选择" in item.name or item.name.strip() == "回收"
                   for item in items)

    def is_auto_select_dialog(self):
        """图10 提示框：自动选择当前背包中所有未收藏的物品。"""
        return self._ocr_has("DISMANTLE_AUTO_SELECT_DIALOG", "自动选择")

    def is_selected_panel(self):
        """图11：左侧出现「已选择数量」。"""
        return self._ocr_has("DISMANTLE_SELECTED_COUNT", "已选择数量")

    def is_dismantle_button(self):
        return self._ocr_has("DISMANTLE_CONFIRM_BUTTON", "确定分解")

    def is_dismantle_confirm_dialog(self):
        """分解二次确认弹窗（按钮文字「确定分解」在右侧）。"""
        return self.find_dismantle_confirm_button() is not None

    def find_dismantle_confirm_button(self):
        """返回二次确认弹窗里「确定分解」按钮的 OCR 框（兼容图12/图16 两种高度）。"""
        box = self.screen_box("DISMANTLE_CONFIRM_DIALOG")
        self.draw_boxes(box.name, box, "blue")
        return next((item for item in self.ocr(box=box, match=None) or []
                     if "确定分解" in item.name), None)

    def is_temp_bag_dialog(self):
        return self._ocr_has("DISMANTLE_TEMP_TITLE", "临时背包")

    def is_temp_bag_empty(self):
        return self._ocr_has("DISMANTLE_TEMP_EMPTY", "暂无物品")

    # ------------------------------------------------------------------
    # 通用步骤
    # ------------------------------------------------------------------
    def _press_esc(self):
        self.release_pointer_lock()
        self.release_modifiers()
        self.send_key("esc", down_time=0.12)
        # 画面要切走了，别让上一屏的「是不是暗黑页」缓存影响下一圈。
        self._dark_page_cache = None
        self.sleep(0.8)

    def go_to_activity_page(self, timeout=30):
        """从结算/暗黑页/背包页走回活动页（图6）。"""
        deadline = time.time() + timeout
        esc_count = 0
        while time.time() < deadline:
            if self.is_activity_page():
                return True
            if self.find_result_again_btn():
                # 结算页：点「退出委托」，正常会回暗黑页（图13），再由下面的 ESC 回 6。
                quit_box = self.find_dark_result_quit() \
                    if hasattr(self, "find_dark_result_quit") else None
                if quit_box is not None:
                    self._click_detected(quit_box, name="cleanup_leave_result", after_sleep=1.0)
                else:
                    self.click_ui_coord(COORD.RESULT_QUIT, name="cleanup_leave_result",
                                        after_sleep=1.0)
                self._result_again_text_cache = None
                self._dark_result_cache = None
                continue
            if self.is_dark_page():
                if esc_count < 4:
                    self._press_esc()
                    esc_count += 1
                continue
            if self.is_bag_page() or self.is_rework_page():
                if esc_count < 8:
                    self._press_esc()
                    esc_count += 1
                continue
            if self.find_esc_menu():
                self.leave_mission_once()
                continue
            self.handle_unknown_screen()
            self.sleep(0.5)
        if self.is_activity_page():
            self._dark_page_cache = None
            return True
        return False

    def open_bag_page(self):
        if self.is_bag_page():
            return True
        if not self.is_activity_page() and not self.go_to_activity_page():
            return False
        self.log_info("分解：活动页点「背包」")
        self.click_ui_coord(COORD.CLEANUP_BAG, name="cleanup_bag", after_sleep=0.8)
        return bool(self.wait_until(self.is_bag_page, time_out=12, raise_if_not_found=False))

    def open_equipment_reform(self):
        """7 -> 8 -> 9。"""
        if not self.is_bag_page() and not self.open_bag_page():
            return False
        self.log_info("分解：背包页点「仓库/改造」")
        self.click_ui_coord(COORD.CLEANUP_WAREHOUSE, name="cleanup_warehouse", after_sleep=0.8)
        if not self.wait_until(self.is_rework_page, time_out=20, raise_if_not_found=False):
            return False
        # 仓库页刚淡入时点页签容易被吞，先稳一下再点。
        self.sleep(0.6)
        return self.enter_reform_tab()

    def find_reform_tab(self):
        box = self.screen_box("DISMANTLE_REFORM_TABS")
        self.draw_boxes(box.name, box, "blue")
        return next((item for item in self.ocr(box=box, match=None) or []
                     if "装备改造" in item.name), None)

    def enter_reform_tab(self):
        """点「装备改造」页签并确认进入；云游戏吞点击时重试。"""
        self.log_info("分解：点「装备改造」")
        for attempt in range(3):
            target = self.find_reform_tab()
            if target is not None:
                self._click_detected(target, name="cleanup_reform_tab", after_sleep=0.8)
            else:
                self.click_ui_coord(COORD.CLEANUP_REFORM_TAB, name="cleanup_reform_tab",
                                    after_sleep=0.8)
            if self.wait_until(self.is_reform_panel, time_out=6, raise_if_not_found=False):
                return True
            self.log_info(f"分解：装备改造页没切过去，重试 {attempt + 1}/3")
            self.sleep(0.5)
        return False

    # ------------------------------------------------------------------
    # 分解前自动换更强的升华装备（图17）
    # ------------------------------------------------------------------
    def bag_equip_title(self):
        box = self.screen_box("BAG_EQUIP_TITLE")
        self.draw_boxes(box.name, box, "blue")
        return " ".join(item.name for item in self.ocr(box=box, match=None) or [])

    def is_coop_equipment_page(self):
        return "协战" in self.bag_equip_title()

    def is_main_equipment_page(self):
        title = self.bag_equip_title()
        return bool(title) and "协战" not in title

    def switch_bag_tab(self, coop=False):
        """切到背包顶部的主战/协战页签，并用右侧标题确认切换成功。"""
        if not self.is_bag_page() and not self.recover_to_bag():
            return False
        check = self.is_coop_equipment_page if coop else self.is_main_equipment_page
        if check():
            return True
        point = COORD.BAG_TAB_COOP if coop else COORD.BAG_TAB_MAIN
        name = "bag_tab_coop" if coop else "bag_tab_main"
        for _ in range(2):
            self.click_ui_coord(point, name=name, after_sleep=0.8)
            if self.wait_until(check, time_out=5, raise_if_not_found=False):
                self.log_info("换装：已切换到" + ("协战" if coop else "主战") + "页面")
                return True
        self.log_info_notify("换装：主战/协战页切换失败")
        return False

    def warehouse_equip_title(self):
        box = self.screen_box("WAREHOUSE_EQUIP_TITLE")
        self.draw_boxes(box.name, box, "blue")
        return " ".join(item.name for item in self.ocr(box=box, match=None) or [])

    def is_warehouse_coop_page(self):
        return "协战" in self.warehouse_equip_title()

    def is_warehouse_main_page(self):
        title = self.warehouse_equip_title()
        return bool(title) and "协战" not in title

    def switch_warehouse_tab(self, coop=False, quiet=False):
        """在仓库/装备改造页切主战/协战，用右侧装备标题确认。"""
        check = self.is_warehouse_coop_page if coop else self.is_warehouse_main_page
        if check():
            return True
        point = COORD.WAREHOUSE_TAB_COOP if coop else COORD.WAREHOUSE_TAB_MAIN
        name = "warehouse_tab_coop" if coop else "warehouse_tab_main"
        for _ in range(2):
            self.click_ui_coord(point, name=name, after_sleep=0.8)
            if self.wait_until(check, time_out=5, raise_if_not_found=False):
                self.log_info("分解：仓库已切到" + ("协战" if coop else "主战") + "页")
                return True
        if not quiet:
            self.log_info_notify("分解：仓库主战/协战页切换失败")
        return False

    def ensure_reform_panel(self):
        """确保停在「装备改造」子页（分解只能在这里做）。"""
        if self.is_reform_panel():
            return True
        if not self.is_rework_page():
            return False
        return self.enter_reform_tab()

    # ------------------------------------------------------------------
    # 装备筛选器：换更强 + 收藏太古/暗金 + 跳过空格子（图17）
    # ------------------------------------------------------------------
    def _equip_grid_metrics(self):
        sx, sy = COORD.EQUIP_GRID_START
        ex, ey = COORD.EQUIP_GRID_END
        cols, rows = COORD.EQUIP_GRID_COLS, COORD.EQUIP_GRID_ROWS
        screen_w = self.width or 1600
        screen_h = self.height or 900
        step_x = (ex - sx) / max(1, cols - 1)
        step_y = (ey - sy) / max(1, rows - 1)
        return sx, sy, ex, ey, cols, rows, screen_w, screen_h, step_x, step_y

    def _equip_cell_center(self, row, col, metrics=None):
        sx, sy, ex, ey, cols, rows, screen_w, screen_h, step_x, step_y = metrics or self._equip_grid_metrics()
        cx = int((sx + (ex - sx) * col / max(1, cols - 1)) * screen_w / 1600)
        cy = int((sy + (ey - sy) * row / max(1, rows - 1)) * screen_h / 900)
        return cx, cy

    def _equip_cell_box(self, cx, cy, metrics=None):
        sx, sy, ex, ey, cols, rows, screen_w, screen_h, step_x, step_y = metrics or self._equip_grid_metrics()
        cell_w = max(24, int(step_x * 0.78 * screen_w / 1600))
        cell_h = max(24, int(step_y * 0.78 * screen_h / 900))
        return Box(int(cx - cell_w / 2), int(cy - cell_h / 2), cell_w, cell_h, name="equip_cell")

    def read_equip_compare(self):
        """读整个对比弹窗：左右两边的 OCR 行、强度、收藏提示。"""
        box = self.screen_box("EQUIP_COMPARE")
        self.draw_boxes(box.name, box, "blue")
        items = self.ocr(box=box, match=None) or []
        left, right = split_compare_lines(items, box.x + box.width / 2.0)
        return {
            "box": box,
            "items": items,
            "left": left,
            "right": right,
            "current_strength": parse_strength(left),
            "candidate_strength": parse_strength(right),
        }

    def read_equip_compare_strengths(self):
        """兼容旧调用：返回 [身上装备, 悬停选中装备] 的强度。"""
        state = self.read_equip_compare()
        return [state["current_strength"], state["candidate_strength"]]

    def _favorite_compare_candidate(self, state, reasons):
        """候选带太古/暗金时按 Space 收藏；已经收藏就不再按，避免取消。"""
        hint = favorite_hint(state["items"])
        if hint == "favorited":
            self.log_info("换装：候选已经收藏，跳过 Space")
            return False
        self.log_info("换装：候选是" + " + ".join(reasons) + "，按 Space 收藏")
        self.send_key("space", down_time=0.08)
        self.sleep(0.25)
        try:
            after = self.read_equip_compare()
            if favorite_hint(after["items"]) == "favorited":
                self.log_info("换装：已确认收藏")
            elif favorite_hint(after["items"]) == "not_favorited":
                self.log_info("换装：按了 Space 但提示仍是「收藏」，可能没生效")
        except Exception:
            pass
        return True

    def pre_scan_equipment_grid(self, label="预扫描"):
        """开局只截一张干净画面，一次性找出哪些格子有装备。

        返回 [{"row", "col", "cx", "cy"}, ...]，后续只悬停这些格子。空格子不再
        逐个移鼠标、等画面，能省掉大部分固定等待。
        """
        if not self.is_bag_page():
            self.log_info(f"{label}：不在背包页，跳过")
            return []
        self.sleep(0.5)
        metrics = self._equip_grid_metrics()
        sx, sy, ex, ey, cols, rows, screen_w, screen_h, step_x, step_y = metrics
        neutral_x = int(1450 * screen_w / 1600)
        neutral_y = int(180 * screen_h / 900)
        self.move(neutral_x, neutral_y)
        self.sleep(0.25)
        try:
            frame = self.next_frame()
        except Exception:
            frame = self.frame

        skip_empty = bool(self.config.get("跳过空格子", True))
        cell_boxes = []
        for row in range(rows):
            for col in range(cols):
                cx, cy = self._equip_cell_center(row, col, metrics)
                cell_boxes.append((row, col, cx, cy,
                                   self._equip_cell_box(cx, cy, metrics)))

        # 只截右侧背包网格这一块，不把左边的仓库/改造面板带进来。
        if cell_boxes and frame is not None:
            x0 = min(box.x for _, _, _, _, box in cell_boxes)
            y0 = min(box.y for _, _, _, _, box in cell_boxes)
            x1 = max(box.x + box.width for _, _, _, _, box in cell_boxes)
            y1 = max(box.y + box.height for _, _, _, _, box in cell_boxes)
            x0, y0 = max(0, x0), max(0, y0)
            x1, y1 = min(frame.shape[1], x1), min(frame.shape[0], y1)
            grid_frame = frame[y0:y1, x0:x1]
            if grid_frame is None or grid_frame.size == 0:
                grid_frame = None
        else:
            x0 = y0 = 0
            grid_frame = frame

        cells = []
        skipped = 0
        for row, col, cx, cy, box in cell_boxes:
            if skip_empty and grid_frame is not None:
                local_box = Box(box.x - x0, box.y - y0, box.width, box.height,
                                name="equip_cell")
                if cell_looks_empty(grid_frame, local_box):
                    skipped += 1
                    continue
            cells.append({"row": row, "col": col, "cx": cx, "cy": cy})

        self.log_info(f"{label}：预扫描完成，{cols * rows} 格中 {len(cells)} 格有装备，"
                      f"跳过空槽 {skipped} 格")
        return cells

    def scan_equipment_grid(self, equip_upgrades=True, favorite=True, label="换装"):
        """先整图预扫描，再只处理有装备的格子。

        装备不会自动补位，所以按正常顺序处理即可；预扫描后的格子坐标在
        本次扫描中保持有效。
        """
        cells = self.pre_scan_equipment_grid(label)
        if not cells:
            return []

        metrics = self._equip_grid_metrics()
        sx, sy, ex, ey, cols, rows, screen_w, screen_h, step_x, step_y = metrics
        neutral_x = int(1450 * screen_w / 1600)
        neutral_y = int(180 * screen_h / 900)
        protect_enabled = bool(self.config.get("收藏太古与暗金装备", True))
        occupied = []
        favored = 0
        upgraded = 0
        for cell in cells:
            row, col, cx, cy = cell["row"], cell["col"], cell["cx"], cell["cy"]
            # 清掉上一格的对比弹窗，避免预扫描误判的空槽沿用上一件装备。
            self.move(neutral_x, neutral_y)
            self.sleep(0.15)
            self.move(cx, cy)
            self.sleep(0.4)
            try:
                self.next_frame()
            except Exception:
                pass

            state = self.read_equip_compare()
            if state["candidate_strength"] is None:
                # 弹窗还没出来；再等一次。
                self.sleep(0.3)
                try:
                    self.next_frame()
                except Exception:
                    pass
                state = self.read_equip_compare()
            if state["candidate_strength"] is None:
                continue

            try:
                reasons = protection_reasons(self.frame, state["right"])
                current_reasons = protection_reasons(self.frame, state["left"])
            except Exception:
                reasons = []
                current_reasons = []
            if reasons and favorite and protect_enabled:
                if self._favorite_compare_candidate(state, reasons):
                    favored += 1

            occupied.append({
                "row": row,
                "col": col,
                "cx": cx,
                "cy": cy,
                "current": state["current_strength"],
                "candidate": state["candidate_strength"],
                "protected": bool(reasons),
            })

            if not equip_upgrades:
                continue
            current, candidate = state["current_strength"], state["candidate_strength"]
            if current is None:
                self.log_info(f"{label}：第 {row + 1} 行第 {col + 1} 列 "
                              f"没读到身上强度，跳过比较")
                continue
            if candidate > current:
                if protect_enabled and current_reasons and not reasons:
                    self.log_info(f"{label}：第 {row + 1} 行第 {col + 1} 列 "
                                  f"身上是{'/'.join(current_reasons)}，候选不是，"
                                  f"先不换以免旧装备被分解")
                    continue
                self.log_info(f"{label}：第 {row + 1} 行第 {col + 1} 列 "
                              f"强度 {current} -> {candidate}，点击装备")
                self.right_click(cx, cy, name="equip_upgrade", after_sleep=0.8)
                upgraded += 1
            elif candidate < current:
                self.log_info(f"{label}：第 {row + 1} 行第 {col + 1} 列 "
                              f"强度 {current} > {candidate}，跳过")
            else:
                self.log_info(f"{label}：第 {row + 1} 行第 {col + 1} 列 "
                              f"强度相同 {current}，跳过")

        self.log_info(f"{label}：处理完成，{len(cells)} 格有装备，收藏 {favored} 件，换装 {upgraded} 件")
        return occupied

    def auto_equip_upgrades(self):
        """兼容旧调用：扫描主战/协战背包，换更强并收藏太古/暗金。"""
        self.scan_equipment_grid(equip_upgrades=True, favorite=True, label="换装")
        return True

    # ------------------------------------------------------------------
    # 分解后把还留在背包里的装备存进仓库
    # ------------------------------------------------------------------
    def find_warehouse_tab(self):
        """仓库/改造页顶部的「仓库」页签（不是「装备改造」）。"""
        box = self.screen_box("DISMANTLE_REFORM_TABS")
        self.draw_boxes(box.name, box, "blue")
        for item in self.ocr(box=box, match=None) or []:
            name = (item.name or "").replace(" ", "").replace("\u3000", "")
            if name == "仓库":
                return item
        return None

    def open_warehouse_page(self):
        """背包 -> 仓库/改造 -> 「仓库」页签。"""
        if not self.is_bag_page() and not self.recover_to_bag():
            return False
        self.log_info("仓库：背包页点「仓库/改造」")
        self.click_ui_coord(COORD.CLEANUP_WAREHOUSE, name="cleanup_warehouse", after_sleep=0.8)
        if not self.wait_until(self.is_rework_page, time_out=20, raise_if_not_found=False):
            return False
        self.sleep(0.6)
        target = self.find_warehouse_tab()
        if target is not None:
            self._click_detected(target, name="cleanup_warehouse_tab", after_sleep=0.8)
        return self.wait_until(self.is_rework_page, time_out=6, raise_if_not_found=False)

    def move_kept_equipment_to_warehouse(self, coop=False, max_passes=1, force=False,
                                         store=None):
        """把分解后仍留在背包里的装备逐件右键放进仓库。

        分解只带走未收藏物品；太古/暗金等收藏件会留在背包。这里重新扫一遍
        背包，按实际还有东西的格子右键，避免依赖分解前的旧坐标。
        """
        if store is None:
            store = self.config.get("执行方式", "完整流程") == "完整流程"
        if not force and not store:
            self.log_info("仓库：当前执行方式不包含存仓库")
            return True
        if not self.switch_bag_tab(coop):
            return False

        label = "协战" if coop else "主战"
        moved_total = 0
        for pass_index in range(max(1, max_passes)):
            # 存仓库不需要读强度/词条，只预扫描一次拿格子位置，避免逐件悬停 OCR。
            cells = self.pre_scan_equipment_grid(label=f"仓库-{label}")
            if not cells:
                if pass_index == 0:
                    self.log_info(f"仓库：{label}页没有需要保留的装备")
                break
            self.log_info(f"仓库：{label}页发现 {len(cells)} 件保留装备，准备放入仓库")
            if not self.open_warehouse_page():
                self.log_info_notify(f"仓库：{label}页没打开仓库/改造")
                return False
            self.switch_warehouse_tab(coop, quiet=True)
            # 装备不会自动补位，按扫描顺序右键即可。
            # 仓库/改造页的右侧装备栏比背包页整体左移（页签中心相差约 52px）。
            # 格子是否完全跟着移还不确定，所以只取偏移的一半：两种布局下都落在
            # 原格子中心附近，不会点到相邻格。
            screen_w = self.width or 1600
            grid_dx = int((COORD.WAREHOUSE_TAB_MAIN[0] - COORD.BAG_TAB_MAIN[0])
                          * screen_w / 1600)
            click_dx = int(grid_dx / 2)
            for cell in cells:
                self.right_click(cell["cx"] + click_dx, cell["cy"],
                                 name="move_kept_to_warehouse", after_sleep=0.55)
                moved_total += 1
            self.log_info(f"仓库：{label}页第 {pass_index + 1} 轮已右键 {len(cells)} 件")
            if not self.recover_to_bag():
                self.log_info_notify(f"仓库：{label}页存仓库后没回到背包")
                return False
            self.switch_bag_tab(coop)

        self.log_info(f"仓库：{label}页处理完成，共右键 {moved_total} 件")
        return True

    def recover_to_bag(self, timeout=15):
        """分解步骤失败/没有可选项时，逐级 ESC 回背包页（图7）。"""
        deadline = time.time() + timeout
        presses = 0
        while time.time() < deadline:
            if (self.is_reform_panel() or self.is_rework_page()
                    or self.auto_select_dialog_open() or self.is_selected_panel()
                    or self.is_dismantle_button() or self.is_dismantle_confirm_dialog()):
                if presses < 6:
                    self._press_esc()
                    presses += 1
                    continue
            if self.is_bag_page():
                return True
            break
        return self.is_bag_page()

    def recover_to_reform(self, timeout=8):
        """分解中途失败/没装备时回到「装备改造」页，不退出到背包。

        一页没有可分解装备时如果直接回背包，就无法继续切另一页分解；这里只关掉
        弹窗并回到装备改造页，让调用方可以继续切主战/协战。
        """
        deadline = time.time() + timeout
        presses = 0
        while time.time() < deadline:
            if self.is_reform_panel():
                return True
            if self.is_rework_page():
                return self.enter_reform_tab()
            if (self.auto_select_dialog_open() or self.is_selected_panel()
                    or self.is_dismantle_button() or self.is_dismantle_confirm_dialog()):
                if presses < 5:
                    self._press_esc()
                    presses += 1
                    continue
            break
        return self.is_reform_panel()

    def auto_select_dialog_open(self):
        return self.is_auto_select_dialog()

    def dismantle_once(self):
        """9 -> 10 -> 11 -> 12 -> 7 的一次完整分解。"""
        if not self.is_reform_panel() and not self.open_equipment_reform():
            return False

        self.log_info("分解：点「一键选择」")
        self.click_ui_coord(COORD.CLEANUP_AUTO_SELECT, name="cleanup_auto_select", after_sleep=0.8)
        if not self.wait_until(self.is_auto_select_dialog, time_out=8, raise_if_not_found=False):
            self.log_info("分解：没有出现「自动选择」提示框，可能没有可分解装备")
            return self.recover_to_reform()

        self.log_info("分解：提示框点「确定」")
        self.click_ui_coord(COORD.CLEANUP_AUTO_CONFIRM, name="cleanup_auto_confirm",
                            after_sleep=0.8)
        if not self.wait_until(lambda: self.is_selected_panel() or self.is_dismantle_button(),
                               time_out=10, raise_if_not_found=False):
            self.log_info("分解：没有出现已选择列表，可能没有可分解装备")
            return self.recover_to_reform()

        self.log_info("分解：点「确定分解」")
        self.click_ui_coord(COORD.CLEANUP_DISMANTLE, name="cleanup_dismantle", after_sleep=0.8)
        if not self.wait_until(self.is_dismantle_confirm_dialog, time_out=8,
                               raise_if_not_found=False):
            self.log_info("分解：没有出现二次确认框")
            return self.recover_to_reform()

        self.log_info("分解：二次确认「确定分解」")
        target = self.find_dismantle_confirm_button()
        if target is not None:
            self._click_detected(target, name="cleanup_dismantle_confirm", after_sleep=0.8)
        else:
            self.click_ui_coord(COORD.CLEANUP_DISMANTLE_CONFIRM,
                                name="cleanup_dismantle_confirm", after_sleep=0.8)
        if not self.wait_until(lambda: self.is_reform_panel() or self.is_rework_page(),
                               time_out=12, raise_if_not_found=False):
            self.log_info("分解：确认后没回到仓库/装备改造页")
            return self.recover_to_reform()
        if not self.ensure_reform_panel():
            self.log_info("分解：确认后没停在装备改造页")
            return self.recover_to_reform()
        return True

    def handle_temp_bag(self):
        """7 -> 临时背包（图14/20）。

        返回：taken / empty / unknown / failed。
        - taken：点「全部取出」成功，背包里多了物品，需要补扫一轮；
        - empty：OCR 到「暂无物品」；
        - unknown：有物品但没认出「全部取出」；
        - failed：没打开、或点了「全部取出」但弹窗没关（常见于背包已满）。
        """
        if not self.is_bag_page() and not self.recover_to_bag():
            return "failed"
        self.log_info("分解：点「临时背包」")
        self.click_ui_coord(COORD.CLEANUP_TEMP_BAG, name="cleanup_temp_bag", after_sleep=0.8)
        if not self.wait_until(self.is_temp_bag_dialog, time_out=8, raise_if_not_found=False):
            self.log_info("分解：没有打开临时背包")
            return "failed"

        take_all = self.find_temp_bag_take_all()
        if take_all is not None:
            self.log_info("分解：临时背包点「全部取出」")
            self._click_detected(take_all, name="cleanup_temp_take_all", after_sleep=1.0)
            if not self.wait_until(lambda: not self.is_temp_bag_dialog(), time_out=8,
                                   raise_if_not_found=False):
                self.log_info("分解：全部取出后临时背包没关闭（可能背包已满），按 ESC 退出")
                self._press_esc()
                self.wait_until(lambda: not self.is_temp_bag_dialog(), time_out=4,
                                raise_if_not_found=False)
                return "failed"
            self.wait_until(self.is_bag_page, time_out=5, raise_if_not_found=False)
            return "taken"

        if self.is_temp_bag_empty():
            self.log_info("分解：临时背包为空")
            status = "empty"
        else:
            self.log_info("分解：临时背包有物品但没认出「全部取出」，先关闭")
            self.log_info_notify("临时背包没认出「全部取出」按钮，本次跳过取出")
            status = "unknown"
        self.click_ui_coord(COORD.CLEANUP_TEMP_CLOSE, name="cleanup_temp_close", after_sleep=0.8)
        # 图14 的弹窗背景就是背包页，is_bag_page 会一直为真；要等弹窗本身消失。
        self.wait_until(lambda: not self.is_temp_bag_dialog(), time_out=6,
                        raise_if_not_found=False)
        return status

    def find_temp_bag_take_all(self):
        box = self.screen_box("DISMANTLE_TEMP_TAKE_ALL")
        self.draw_boxes(box.name, box, "blue")
        return next((item for item in self.ocr(box=box, match=None) or []
                     if "全部取出" in item.name), None)

    def dismantle_page(self, coop=False):
        """在装备改造页切到主战/协战，然后完成一次分解（不离开仓库）。"""
        label = "协战" if coop else "主战"
        self.log_info(f"分解：处理{label}页装备")
        if not self.ensure_reform_panel():
            self.log_info_notify(f"分解：{label}页不在装备改造页")
            return False
        if not self.switch_warehouse_tab(coop):
            return False
        if not self.dismantle_once():
            self.log_info_notify(f"分解：{label}页分解流程没走完")
            return False
        return True

    def back_to_activity_page(self, timeout=15):
        """全部做完应该在背包页（7），ESC 回活动页（6）。"""
        if self.is_activity_page():
            return True
        if self.is_bag_page() or self.is_rework_page():
            self._press_esc()
            if self.wait_until(self.is_activity_page, time_out=8, raise_if_not_found=False):
                return True
        return self.go_to_activity_page(timeout)

    def perform_equipment_cleanup(self, reason="", skip_navigation=False, mode=None):
        """从活动页（6）开始跑装备筛选流程，结束时回到活动页（6）。

        mode：只筛选 / 筛选并分解 / 完整流程。
        临时背包为空时不再跑第二轮；有物品才补扫；背包满导致取不出来时，
        先把保留装备存仓库腾空间，再重试一次。
        """
        mode = mode or self.config.get("执行方式", "完整流程")
        if mode not in ("只筛选", "筛选并分解", "完整流程"):
            mode = "完整流程"
        self.log_info(f"装备筛选器：开始（{reason}）")
        if not skip_navigation and not self.go_to_activity_page():
            self.log_info_notify("装备筛选器：没能回到活动页，本次跳过")
            return False
        if not self.open_bag_page():
            self.log_info_notify("装备筛选器：没打开背包页，本次跳过")
            return False

        # 第一轮：主战筛选 -> 协战筛选。
        self.switch_bag_tab(False)
        self.auto_equip_upgrades()
        self.switch_bag_tab(True)
        self.auto_equip_upgrades()

        dismantle = mode != "只筛选"
        store = mode == "完整流程"
        if not dismantle:
            self.log_info("装备筛选器：执行方式是「只筛选」，不分解")
            if not self.back_to_activity_page():
                self.log_info_notify("装备筛选器：结束后没能回到活动页")
                return False
            return True

        # 进一次仓库/装备改造 -> 主战分解 -> 协战分解 -> 回背包。
        if not self.open_equipment_reform():
            self.log_info_notify("分解：没进入仓库/装备改造")
            self.back_to_activity_page()
            return False
        if not self.dismantle_page(False):
            self.back_to_activity_page()
            return False
        if not self.dismantle_page(True):
            self.back_to_activity_page()
            return False
        if not self.recover_to_bag():
            self.log_info_notify("分解：第一轮结束后没回到背包")
            self.back_to_activity_page()
            return False

        temp_status = self.handle_temp_bag()
        if temp_status == "failed":
            self.log_info("临时背包没取出来，可能背包已满；先把保留装备存仓库腾空间后重试")
            if not store:
                self.log_info("为腾出背包空间，本次会临时把保留装备存进仓库")
            self.move_kept_equipment_to_warehouse(False, force=True, store=store)
            self.move_kept_equipment_to_warehouse(True, force=True, store=store)
            temp_status = self.handle_temp_bag()

        if temp_status == "taken":
            # 临时背包取出了新装备，补扫一轮；空背包/取不出来时直接跳过。
            self.log_info("临时背包已全部取出，补扫新增装备")
            self.switch_bag_tab(False)
            self.auto_equip_upgrades()
            self.switch_bag_tab(True)
            self.auto_equip_upgrades()
            if not self.open_equipment_reform():
                self.log_info_notify("分解：第二轮没进入仓库/装备改造")
                self.back_to_activity_page()
                return False
            if not self.dismantle_page(False):
                self.back_to_activity_page()
                return False
            if not self.dismantle_page(True):
                self.back_to_activity_page()
                return False
            if not self.recover_to_bag():
                self.log_info_notify("分解：第二轮结束后没回到背包")
                self.back_to_activity_page()
                return False
        else:
            self.log_info(f"临时背包状态：{temp_status}，跳过第二轮")

        if store:
            # 分解完，背包里只剩收藏件/没被选中的保留件；逐件右键放进仓库。
            main_saved = self.move_kept_equipment_to_warehouse(False, store=store)
            coop_saved = self.move_kept_equipment_to_warehouse(True, store=store)
            if not (main_saved and coop_saved):
                self.log_info_notify("装备筛选器：有保留装备没存进仓库，请检查仓库/改造页面")

        if not self.back_to_activity_page():
            self.log_info_notify("装备筛选器：完成后没能回到活动页")
            return False
        self.log_info("装备筛选器：完成，已回到活动页")
        return True
