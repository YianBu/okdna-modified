"""每小时轮换的委托密函副本名单（dna-builder 公开接口）。

数据来自 dna-builder（https://github.com/pa001024/dna-builder）汇总的
GraphQL 接口 ``missionsIngame(server: "cn")``：游戏里委托密函每小时整点
刷新一次，角色 / 武器 / 魔之楔三栏各自随机开放 8 种委托里的 3 种。
社区客户端整点后约 1~2 分钟上报，接口免登录可读。

这里只做「辅助」：拉取失败、数据不在当前小时、或者跟列表 OCR 对不上时，
调用方照常只用列表 OCR 的结果。拉到数据后只用来：
  * 把 OCR 认糊/认错字的任务名，在该栏当前开放的候选名里纠偏；
  * 在日志和信息栏里显示当前三栏实际开放了什么副本；
  * 列表读不到刷新倒计时时，用当前数据的小时边界推算下次刷新时间。
"""
import difflib
import re
import threading
import time

from src.tasks.fullauto.DungeonActionLogic import (
    MODE_DEFENCE,
    MODE_EXPLORATION,
)

# AutoLetterOpenTask 里也有同值常量；这里单独定义避免和它的循环导入
MODE_DRIVE = "驱离"
MATCH_MODES = (MODE_DRIVE, MODE_EXPLORATION, MODE_DEFENCE)

MIHAN_API_URL = "https://api.dna-builder.cn/graphql"
MIHAN_SERVER = "cn"
MIHAN_QUERY = (
    "query ($server: String!) {"
    " missionsIngame(server: $server) { id server missions createdAt }"
    "}"
)
HOUR_MS = 60 * 60 * 1000
# 社区上报有时会早/晚几十秒；把整点前 30 秒内的上报算作新一小时的。
HOUR_ALIGN_ALLOWANCE_MS = 30 * 1000
# 拉取失败 / 拿到旧小时数据时的重试间隔（秒）
RETRY_INTERVAL_SECONDS = 20
# 已有当前小时数据后，下一次拉取放在下个小时整点后多久（秒）。
# 整点刚过服务器还没新数据，等一会儿再去拿。
NEXT_HOUR_FETCH_DELAY_SECONDS = 60

TASK_COLUMNS = ("角色", "武器", "魔之楔")
# 委托密函副本的全部任务名（与 dna-builder 的 MIHAN_MISSIONS 一致）。
KNOWN_MISSIONS = ("探险/无尽", "驱离", "拆解", "驱逐", "避险", "扼守/无尽", "追缉", "调停")
# 只作后缀出现的词，单独被 OCR 切出来时不能当任务名匹配。
_NOISE_TEXTS = ("无尽",)

_SPACE_SLASH_RE = re.compile(r'[\s/／\\|丨]+')


def match_key(text):
    """任务名比对用的键：去掉空白/斜杠，统一「勘探/勘察」为「探险」。"""
    key = _SPACE_SLASH_RE.sub('', str(text or ''))
    return key.replace('勘探', '探险').replace('勘察', '探险')


def mission_mode(name):
    """任务名属于哪种可玩的副本（驱离 / 探险 / 扼守）；其它任务或空返回 None。"""
    key = match_key(name)
    if not key:
        return None
    if '驱离' in key:
        return MODE_DRIVE
    if '探险' in key:
        return MODE_EXPLORATION
    if '扼守' in key:
        return MODE_DEFENCE
    return None


def parse_mihan_payload(payload):
    """解析 missionsIngame 的 GraphQL 返回；结构不对返回 None。"""
    if not isinstance(payload, dict):
        return None
    data = payload.get('data')
    node = data.get('missionsIngame') if isinstance(data, dict) else None
    if not isinstance(node, dict):
        return None
    raw = node.get('missions')
    if not isinstance(raw, list) or len(raw) != len(TASK_COLUMNS):
        return None
    columns = []
    for group in raw:
        if not isinstance(group, list):
            return None
        names = []
        for item in group:
            if not isinstance(item, str):
                return None
            name = item.strip()
            if not name or len(name) > 20:
                return None
            names.append(name)
        columns.append(tuple(names))
    try:
        created_at_ms = float(node.get('createdAt') or 0)
    except (TypeError, ValueError):
        return None
    if created_at_ms <= 0:
        return None
    return {
        'id': node.get('id'),
        'created_at_ms': created_at_ms,
        'columns': tuple(columns),
    }


def rotation_hour_start_ms(created_at_ms):
    """上报时间对应的游戏整点刷新时刻（毫秒）。"""
    return int(((float(created_at_ms) + HOUR_ALIGN_ALLOWANCE_MS) // HOUR_MS) * HOUR_MS)


def is_rotation_fresh(rotation, now_ms=None):
    """数据是否属于当前这个小时（游戏整点刷新后旧数据立即失效）。"""
    if not rotation:
        return False
    now = time.time() * 1000.0 if now_ms is None else float(now_ms)
    created_at_ms = float(rotation.get('created_at_ms') or 0)
    if created_at_ms <= 0 or created_at_ms > now + 5 * 60 * 1000:
        return False
    hour_start = rotation_hour_start_ms(created_at_ms)
    return hour_start <= now < hour_start + HOUR_MS


def rotation_remaining_seconds(rotation, now=None):
    """当前这份数据的小时还剩多少秒到下次整点刷新。"""
    if not rotation:
        return None
    now = time.time() if now is None else float(now)
    hour_start = rotation_hour_start_ms(rotation.get('created_at_ms'))
    return max(0.0, (hour_start + HOUR_MS) / 1000.0 - now)


def match_ocr_mission(text, candidates):
    """把列表上 OCR 到的一条文字对到当前开放的委托名上；对不上返回 None。

    列表 OCR 原文优先：如果 OCR 读出的就是 8 个已知任务名之一、但不在
    ``candidates``（当前开放名单）里，不把它硬改认成别的任务 —— 比如
    「驱逐」是另一种委托，绝不能因为外面说这栏有「驱离」就当成「驱离」。
    只有读糊了、不是任何已知任务名的文字，才在候选里按包含/相似度纠偏。
    """
    if not candidates:
        return None
    key = match_key(text)
    if not key or key in _NOISE_TEXTS:
        return None
    pairs = [(name, match_key(name)) for name in candidates]
    known_keys = {match_key(name) for name in KNOWN_MISSIONS}
    if key in known_keys and all(key != candidate_key for _, candidate_key in pairs):
        return None
    for name, candidate_key in pairs:
        if candidate_key == key:
            return name
    # 漏了「/无尽」、只读出前缀（如「探险」「扼守」）时按包含匹配
    contained = [(abs(len(candidate_key) - len(key)), name)
                 for name, candidate_key in pairs
                 if len(key) >= 2 and (key in candidate_key or candidate_key in key)]
    if contained:
        contained.sort(key=lambda item: item[0])
        if len(contained) == 1 or contained[0][0] < contained[1][0]:
            return contained[0][1]
    # 认错一两个字的模糊匹配：最高分要唯一且过阈值
    best = None
    best_score = 0.0
    tie = False
    for name, candidate_key in pairs:
        score = difflib.SequenceMatcher(None, key, candidate_key).ratio()
        if score > best_score + 1e-9:
            best, best_score, tie = name, score, False
        elif abs(score - best_score) <= 1e-9:
            tie = True
    if best is not None and best_score >= 0.5 and not tie:
        return best
    return None


def format_rotation_columns(rotation, short=False):
    """把轮换数据排成「角色:...  武器:...  魔之楔:...」；short 时去掉「/无尽」。"""
    columns = (rotation or {}).get('columns') or ()
    parts = []
    for index, column in enumerate(TASK_COLUMNS):
        names = list(columns[index]) if index < len(columns) else []
        if short:
            names = [name.replace('/无尽', '') for name in names]
        parts.append("%s:%s" % (column, "/".join(names) if names else "-"))
    return "  ".join(parts)


def rotation_playable_entries(rotation, selected_columns=None):
    """当前轮换里可玩（驱离/探险/扼守）的 (栏名, 任务名) 列表，供日志提示。"""
    columns = (rotation or {}).get('columns') or ()
    entries = []
    for index, column in enumerate(TASK_COLUMNS):
        if selected_columns is not None and column not in selected_columns:
            continue
        if index >= len(columns):
            continue
        for name in columns[index]:
            if mission_mode(name) in MATCH_MODES:
                entries.append((column, name))
    return entries


class MihanRotationSource:
    """后台轮询 dna-builder 的密函轮换数据；poll() 只读缓存、不阻塞。

    同一时间只跑一个拉取线程；拿到当前小时的数据后等到下个整点再拉，
    失败/拿到旧小时数据则隔 ``retry_interval`` 秒重试。
    """

    def __init__(self, url=MIHAN_API_URL, timeout=6, clock=time.time, fetch=None,
                 retry_interval=RETRY_INTERVAL_SECONDS,
                 next_hour_delay=NEXT_HOUR_FETCH_DELAY_SECONDS):
        self.url = url
        self.timeout = timeout
        self.clock = clock
        self.retry_interval = retry_interval
        self.next_hour_delay = next_hour_delay
        self._fetch = fetch or self._http_fetch
        self._lock = threading.Lock()
        self._rotation = None
        self._thread = None
        self._next_try = 0.0
        self.last_error = None
        self.last_success_at = None

    def _http_fetch(self):
        import requests
        resp = requests.post(
            self.url,
            json={"query": MIHAN_QUERY, "variables": {"server": MIHAN_SERVER}},
            timeout=self.timeout,
            headers={"User-Agent": "ok-duet-night-abyss"},
        )
        resp.raise_for_status()
        return resp.json()

    def poll(self):
        """返回当前小时有效的轮换数据（dict）；没有就返回 None 并在后台开始拉。"""
        now = self.clock()
        with self._lock:
            rotation = self._rotation
            fresh = is_rotation_fresh(rotation, now * 1000.0)
            if not fresh:
                rotation = None
            if self._thread is not None and not self._thread.is_alive():
                self._thread = None
            if not fresh and self._thread is None and now >= self._next_try:
                self._next_try = now + self.retry_interval
                thread = threading.Thread(target=self._worker, name="MihanRotationFetch", daemon=True)
                self._thread = thread
                thread.start()
            return dict(rotation) if rotation else None

    def _worker(self):
        try:
            payload = self._fetch()
            parsed = parse_mihan_payload(payload)
            now = self.clock()
            with self._lock:
                if parsed is not None:
                    self._rotation = parsed
                    self.last_success_at = now
                    self.last_error = None
                    if is_rotation_fresh(parsed, now * 1000.0):
                        hour_start = rotation_hour_start_ms(parsed['created_at_ms'])
                        self._next_try = hour_start / 1000.0 + 3600 + self.next_hour_delay
                    else:
                        # 服务器上还是上一个小时的数据，等会儿再拉
                        self._next_try = now + self.retry_interval
                else:
                    self.last_error = "返回数据格式不对"
                    self._next_try = now + self.retry_interval
        except Exception as error:  # noqa: BLE001 - 网络/解析失败都不能把任务带崩
            with self._lock:
                self.last_error = str(error) or type(error).__name__
                self._next_try = self.clock() + self.retry_interval
        finally:
            with self._lock:
                self._thread = None
