"""大世界 ESC 菜单 / 最上层页签的通用导航。

自动开密函、自动迷津都要从大世界走回各自的入口，这几步完全一样：
  大世界 --ESC--> 主菜单（左栏瓦片）--点「历练」--> 委托页 --> 点最上层页签。
所以把「认主菜单、认最上层页签、按 ESC 开主菜单」放在这里共用。
"""

import time

from src.dna_ui.Defs import Ui


class DnaMenuNavigationMixin:

    def is_activity_page(self):
        """活动页判据：左上角标题是「活动」（主菜单的「活动」瓦片在 y≈270，不在框内）。"""
        box = self.screen_box("ACTIVITY_PAGE_TITLE")
        self.draw_boxes(box.name, box, "blue")
        return any(item.name.strip() == "活动"
                   for item in self.ocr(box=box, match=None) or [])

    def is_open_world(self, threshold=0.7):
        """大世界判据：右上角那排图标（音乐/活动）里的音乐图标模板。

        局内同一位置是别的按钮；实测模板分 0.98（大世界）对 0.003（局内 HUD），
        菜单页最高 0.58，所以阈值 0.7 两边都留了余量。
        """
        return self.find_ui(Ui.OPEN_WORLD_TOP_UI, threshold=threshold) is not None

    def scan_main_menu_items(self):
        """大世界 ESC 菜单（图2）：返回 (是不是主菜单, 所有 OCR 框)。

        判据用「商店/活动」+「委托密函/周边商城/陈列室」：委托页左上角也有「历练」
        两个字，单看它会误判；这几组瓦片名只在主菜单里同时出现。
        """
        box = self.screen_box('MAIN_MENU_TILES')
        self.draw_boxes(box.name, box, 'blue')
        items = self.ocr(box=box, match=None)
        names = [item.name.strip() for item in items]
        is_menu = (('商店' in names or '活动' in names)
                   and ('委托密函' in names or '周边商城' in names or '陈列室' in names))
        return is_menu, items

    def scan_main_menu(self):
        """大世界 ESC 菜单：返回 (是不是主菜单, 「历练」文字框)。"""
        is_menu, items = self.scan_main_menu_items()
        tile = next((item for item in items if item.name.strip() == '历练'), None)
        return is_menu, tile

    def find_main_menu_tile(self, text):
        """大世界 ESC 菜单里按完全相等的名字找一块瓦片（如「活动」）。"""
        is_menu, items = self.scan_main_menu_items()
        tile = next((item for item in items if item.name.strip() == text), None)
        return is_menu, tile

    def find_top_nav_tab(self, text):
        """最上面那排大页签里按名字找一项（只找完全相等的，避免「委托」命中「委托密函」）。"""
        box = self.screen_box('TOP_NAV_TABS')
        self.draw_boxes(box.name, box, 'blue')
        items = self.ocr(box=box, match=None)
        return next((item for item in items if item.name.strip() == text), None)

    def press_esc_to_main_menu(self, cooldown=5.0):
        """在大世界按 ESC 开主菜单（图2）；带冷却，避免 OCR 漏读时把菜单开了又关。"""
        now = time.time()
        if now - self._last_world_esc < cooldown:
            return False
        self._last_world_esc = now
        self.log_info("大世界：按 ESC 打开主菜单")
        # 幽灵模式把窗口移到屏幕外、浏览器不在前台，Chromium 会把 Esc 吞掉，
        # 菜单开不出来。这里和退本/密函回列表一样走统一的 press_esc_until：
        # 先做页面焦点模拟，第一次 Esc 没反应就点一下画面取键盘焦点再重试。
        opened = self.press_esc_until(lambda: self.scan_main_menu()[0],
                                      time_out=6, click_fallback=True, confirm_time=3)
        self.sleep(1.2)
        return opened
