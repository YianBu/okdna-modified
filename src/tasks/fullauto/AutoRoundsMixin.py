"""游戏内「自动轮次 / 自动连战」开关的共用处理。

自动开密函的开始界面和暗黑委托页用的是同一套控件。注意「轮次x/99」状态行在关着时
也会显示，不能拿它当开关状态；唯一可靠的是标题行右侧滑块的白色把手位置。
"""

import re

import cv2

from ok import Box


AUTO_ROUNDS_RE = re.compile(r'轮次\s*\d+\s*/\s*\d+')
AUTO_ROUNDS_LABEL_RE = re.compile(r'自动(?:轮次|连战)')
# 1600x900 基准：滑块中心 x1500（标题 x957 右侧 543px）。不同分辨率只按屏幕宽度缩放。
AUTO_ROUNDS_SWITCH_X = 1500
AUTO_ROUNDS_SWITCH_W = 60
AUTO_ROUNDS_SWITCH_H = 24
# 第一次点固定位置；没关掉再左右/上下各试一次。每次点完都取新帧确认，
# 别拿上一帧当结果（否则会误以为没关掉，再点一下又把开关打开了）。
AUTO_ROUNDS_CLICK_DX = (0, -40, 40, -80, 80, 0)
AUTO_ROUNDS_CLICK_DY = (0, 0, 0, 0, 0, -14)
AUTO_ROUNDS_ATTEMPTS = len(AUTO_ROUNDS_CLICK_DX)


class AutoRoundsMixin:

    def refresh_auto_rounds_frame(self):
        """取一帧新画面；拿旧帧判断开关状态会把已经关掉的开关又点开。"""
        try:
            self.next_frame()
        except Exception as e:
            self.log_info(f"取新帧失败（{e}），继续用当前帧")

    def find_auto_rounds(self):
        """返回 (是不是开着, 标题框)。

        只看标题行右侧开关的白色把手位置：把手在右 = 开，在左 = 关。
        「轮次x/99」状态行关着时也会显示，不能作为开/关判据。
        """
        label_box = self.screen_box('LETTER_AUTO_ROUNDS_LABEL')
        self.draw_boxes('letter_auto_rounds_label', label_box, 'blue')
        label = self.ocr(box=label_box, match=AUTO_ROUNDS_LABEL_RE)
        lb = label[0] if label else None
        if lb is None:
            return False, None
        return self._auto_rounds_switch_on(lb), lb

    def _auto_rounds_switch_on(self, label_box):
        """按滑块把手位置判断开/关：右侧比左侧亮 = 开。"""
        frame = self.frame
        if frame is None:
            return False
        screen_w = self.width or 1600
        screen_h = self.height or 900
        cx = int(screen_w * AUTO_ROUNDS_SWITCH_X / 1600.0)
        cy = label_box.y + label_box.height // 2
        half_w = max(12, int(AUTO_ROUNDS_SWITCH_W * screen_w / 1600.0 / 2))
        half_h = max(6, int(AUTO_ROUNDS_SWITCH_H * screen_h / 900.0 / 2))
        x0 = max(0, cx - half_w)
        x1 = min(frame.shape[1], cx + half_w)
        y0 = max(0, cy - half_h)
        y1 = min(frame.shape[0], cy + half_h)
        if x1 - x0 < 8 or y1 - y0 < 6:
            return False
        gray = cv2.cvtColor(frame[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        mid = (x1 - x0) // 2
        left_mean = float(gray[:, :mid].mean())
        right_mean = float(gray[:, mid:].mean())
        # 把手是白色；右半边明显更亮才是开着。差值不明确时按关闭处理，避免误点。
        return right_mean > left_mean + 12

    def ensure_auto_rounds_off(self, attempts=AUTO_ROUNDS_ATTEMPTS):
        """把「自动轮次」关掉：返回 True 表示现在是关的（本来就关、或这次关掉了）。

        开关是「自动轮次」那一行右侧的滑块；标题位置会随开/关上下移（约 95px），所以
        按现场 OCR 到的标题框取 y；x 用 1600x900 基准的固定值（只按屏幕宽度缩放），
        不再拿标题 OCR 框宽度去乘 —— 宽度抖一点就会点到面板外。
        每次点完都取新帧再确认；没关掉才换一个横向位置重试。
        """
        self.refresh_auto_rounds_frame()
        on, _ = self.find_auto_rounds()
        if not on:
            return True
        # 单测/未连接设备时 width 可能是 0，按基准分辨率兜底
        screen_w = self.width or 1600
        screen_h = self.height or 900
        switch_x = int(screen_w * AUTO_ROUNDS_SWITCH_X / 1600.0)
        for attempt in range(attempts):
            self.refresh_auto_rounds_frame()
            on, lb = self.find_auto_rounds()
            if not on:
                self.log_info("已关闭「自动轮次」")
                return True
            if lb is None:
                self.log_info("「自动轮次」开着，但没读到标题位置，跳过")
                return False
            dx = AUTO_ROUNDS_CLICK_DX[attempt % len(AUTO_ROUNDS_CLICK_DX)]
            dy = AUTO_ROUNDS_CLICK_DY[attempt % len(AUTO_ROUNDS_CLICK_DY)]
            cx = switch_x + int(dx * screen_w / 1600.0)
            cy = lb.y + lb.height // 2 + int(dy * screen_h / 900.0)
            half_w = AUTO_ROUNDS_SWITCH_W // 2
            half_h = AUTO_ROUNDS_SWITCH_H // 2
            cx = min(max(cx, half_w + 2), screen_w - half_w - 2)
            cy = min(max(cy, half_h + 2), screen_h - half_h - 2)
            switch = Box(cx - half_w, cy - half_h,
                         AUTO_ROUNDS_SWITCH_W, AUTO_ROUNDS_SWITCH_H, 0.99, 'auto_rounds_switch')
            self.draw_boxes(switch.name, switch, 'green')
            self.log_info(f"检测到「自动轮次」开着，点开关关掉（第 {attempt + 1} 次，"
                          f"标题 x={lb.x} w={lb.width} y={lb.y} -> 点 ({cx},{cy})）")
            self.click_box_random(switch, down_time=0.05, after_sleep=1.0)
            # 点完再等半秒让 UI 动画走完；下一轮会先取新帧再判断
            self.sleep(0.3)
        self.refresh_auto_rounds_frame()
        if not self.find_auto_rounds()[0]:
            self.log_info("已关闭「自动轮次」")
            return True
        self.log_info("「自动轮次」没关掉（开关位置可能不对）")
        return False
