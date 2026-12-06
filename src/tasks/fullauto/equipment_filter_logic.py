"""装备筛选器的纯逻辑。

这里不碰鼠标键盘，只负责三件事：
  * 把装备对比弹窗的 OCR 行分到「身上装备 / 候选装备」两边；
  * 从候选词条里认出红色太古星标和「暗金装备」；
  * 判断背包格子是不是明显空的，供上层跳过空槽。

放在单独模块里是为了能直接跑单元测试，不用启动游戏。
"""

import re

import cv2
import numpy as np


STRENGTH_RE = re.compile(r"强度\s*(\d+)")
AFFIX_VALUE_RE = re.compile(r"[+\-]\s*\d")

# 这些行是卡片标题/类型/价格/操作提示，不是词条行。
_NON_AFFIX_WORDS = ("强度", "装备中", "切换对比", "收藏", "Space", "确定", "取消")


def is_strength_line(text: str) -> bool:
    return bool(STRENGTH_RE.search(text or ""))


def is_type_line(text: str) -> bool:
    """「升华装备.手套」「暗金装备.靴子」这类装备类型行。"""
    text = (text or "").strip()
    return ("装备" in text and "." in text
            and not any(word in text for word in _NON_AFFIX_WORDS))


def is_affix_line(text: str) -> bool:
    """是不是一条属性词条（含基础攻击、技能等级、长描述型专武词条）。"""
    text = (text or "").strip()
    if not text:
        return False
    if any(word in text for word in _NON_AFFIX_WORDS):
        return False
    if is_type_line(text):
        return False
    if text.startswith("[") or text.startswith("("):
        return False
    return bool(AFFIX_VALUE_RE.search(text)) or "等级" in text


def split_compare_lines(items, mid_x: float):
    """按弹窗中线把 OCR 行分到左右两张卡。"""
    left, right = [], []
    for item in items or []:
        center = item.x + item.width / 2.0
        (left if center < mid_x else right).append(item)
    return left, right


def parse_strength(lines) -> int | None:
    for item in lines or []:
        match = STRENGTH_RE.search(item.name or "")
        if match:
            return int(match.group(1))
    return None


def has_type(lines, word: str) -> bool:
    return any(word in (item.name or "") for item in lines or [])


def count_red_marker_pixels(frame, item, gap_ratio: float = 1.45) -> int:
    """数一数词条文字左边标记区里的红色像素。

    太古星标是粉红/深红，金色标题的 R-G 差值很小，不会被算进来。
    OCR 有时会把星标和文字框在一起，所以采样区从文字框左边一直覆盖到
    文字框里一点。
    """
    if frame is None or item is None:
        return 0
    height = max(1, int(getattr(item, "height", 1)))
    x0 = max(0, int(item.x - height * gap_ratio))
    x1 = min(frame.shape[1], int(item.x + height * 0.35))
    y0 = max(0, int(item.y + height * 0.10))
    y1 = min(frame.shape[0], int(item.y + height * 0.90))
    if x1 <= x0 or y1 <= y0:
        return 0

    crop = frame[y0:y1, x0:x1]
    if crop.size == 0:
        return 0
    blue = crop[:, :, 0].astype(np.int16)
    green = crop[:, :, 1].astype(np.int16)
    red = crop[:, :, 2].astype(np.int16)
    hue = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[:, :, 0]
    mask = ((red > 120) & (green < 170)
            & ((red - green) > 45) & ((red - blue) > 25)
            # 红色/粉红在 OpenCV 里落在 0 附近或 170 之后；橙色暗金词条
            # 大约在 hue 20，不能被误判成太古。
            & ((hue <= 12) | (hue >= 170)))
    return int(mask.sum())


def taigu_affix_lines(frame, lines, min_pixels: int = 8):
    """返回带红色太古星标的词条行。"""
    return [item for item in lines or []
            if is_affix_line(item.name)
            and count_red_marker_pixels(frame, item) >= min_pixels]


def protection_reasons(frame, lines):
    """候选装备需要 Space 收藏的原因列表。"""
    reasons = []
    if has_type(lines, "暗金"):
        reasons.append("暗金装备")
    if taigu_affix_lines(frame, lines):
        reasons.append("太古词条")
    return reasons


def favorite_hint(lines) -> str:
    """读候选卡片底部的收藏提示：favorited / not_favorited / unknown。"""
    text = " ".join((item.name or "") for item in lines or [])
    if "取消收藏" in text:
        return "favorited"
    if "收藏" in text:
        return "not_favorited"
    return "unknown"


def cell_content_metrics(frame, box):
    """背包格子内部的内容指标，供空槽判断和调试日志用。"""
    if frame is None or box is None:
        return {"colorful": 0.0, "edges": 0.0, "std": 0.0, "mean": 0.0}
    inset_x = max(2, int(box.width * 0.18))
    inset_y = max(2, int(box.height * 0.18))
    x0 = max(0, int(box.x + inset_x))
    x1 = min(frame.shape[1], int(box.x + box.width - inset_x))
    y0 = max(0, int(box.y + inset_y))
    y1 = min(frame.shape[0], int(box.y + box.height - inset_y))
    crop = frame[y0:y1, x0:x1]
    if crop.size == 0:
        return {"colorful": 0.0, "edges": 0.0, "std": 0.0, "mean": 0.0}

    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    saturation = hsv[:, :, 1]
    value = hsv[:, :, 2]
    colorful = float(np.mean((saturation >= 60) & (value >= 55)))
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 40, 120)
    edge_ratio = float(np.mean(edges > 0))
    return {
        "colorful": colorful,
        "edges": edge_ratio,
        "std": float(value.std()),
        "mean": float(value.mean()),
    }


def cell_looks_empty(frame, box, *, colorful_max: float = 0.003,
                     edges_max: float = 0.008, std_max: float = 25.0) -> bool:
    """明显空着的格子：没有彩色图标、没有多少边缘、亮度也很平。

    阈值故意偏保守：拿不准就返回 False，让上层照常悬停确认，宁可慢一点
    也不漏掉装备。
    """
    if frame is None or box is None:
        return False
    metrics = cell_content_metrics(frame, box)
    return (metrics["colorful"] < colorful_max
            and metrics["edges"] < edges_max
            and metrics["std"] < std_max)
