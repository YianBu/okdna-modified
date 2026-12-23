from qfluentwidgets import FluentIcon
import re
import time

from ok import Box, Logger, TaskDisabledException

from src.tasks.AutoExpulsion import AutoExpulsion
from src.tasks.CommissionsTask import Mission
from src.tasks.DnaMenuNavigationMixin import DnaMenuNavigationMixin
from src.tasks.fullauto.DungeonActionMixin import DungeonActionMixin
from src.tasks.fullauto.DungeonActionLogic import (
    MODE_DEFENCE,
    MODE_EXPLORATION,
    mode_of_task_name,
)
from src.tasks.fullauto.MihanRotation import (
    MihanRotationSource,
    format_rotation_columns,
    match_ocr_mission,
    mission_mode,
    rotation_hour_start_ms,
    rotation_playable_entries,
    rotation_remaining_seconds,
)
from src.dna_ui.Defs import COORD, LETTER_BOARD_COLUMN_X

logger = Logger.get_logger(__name__)

# 委托密函列表（图1）的三个栏目，从左到右。下标要和 LETTER_BOARD_COLUMN_X 对齐。
COLUMN_NAMES = ("角色", "武器", "魔之楔")
# 「持有数35」和「持有数：815」两种形态都只取数字。
COUNT_RE = re.compile(r'持有数\s*[:：]?\s*(\d+)')
# 图1 的「24分34秒刷新密函委托」和图2 的「刷新密函委托21分47秒」共用这一条。
REFRESH_RE = re.compile(r'(\d+)\s*分\s*(\d+)\s*秒')
# 只要数字（密函卡上的持有数）。
DIGIT_RE = re.compile(r'[0-9]+')
# 「Lv.40」这类等级文字，记录"这一栏有哪些任务"时要排掉（OCR 大小写不稳，忽略大小写）
LEVEL_RE = re.compile(r'^l?v?\.?\s*\d+$', re.IGNORECASE)
# 刷新容错：列表没得打、等待刷新时，等读到的倒计时 + 1 分钟再扫，
# 保证回到列表时刷新确实发生过、委托已重roll（只用于等待刷新，不再用于到点撤离）。
REFRESH_TOLERANCE_SECONDS = 60
# 「等待刷新」时每轮重新扫列表的间隔（秒）：分段等，别一口气睡到下个刷新
NO_DRIVE_AWAY_POLL_SECONDS = 10
# 读不到刷新倒计时时的兜底等待（秒）
REFRESH_WAIT_FALLBACK_SECONDS = 65
# 空窗期保活的默认间隔（分钟）：「等待刷新」时每隔这么久点进一个委托再退出来。
# 云游戏会以"长时间未操作"断会话（实拍弹「连接中断 / 由于您长时间未操作，连接已断开」），
# 而框架那套鼠标抖动（两三像素的相对位移）平台不认，所以得真点几下。
# 2026-10-06 那次运行的实测：59 / 48 / 30 分钟的空窗**都活下来了**，只有最后那次
# 15:01:01 起的那段在 15:01:01~15:30:54 之间断掉（15:01:01 时列表还能正常 OCR，
# 15:30:54 抓帧才失败）。所以阈值不是固定 30 分钟；那几段活下来的大概率是"人在电脑前"
# 提供了真实输入。默认取 10 分钟是按最坏情况留余量，代价只是每 10 分钟点两下。
KEEPALIVE_INTERVAL_MINUTES_DEFAULT = 10
# 卡住时的提醒间隔（秒）：会话断了之后脚本会一直重试，最多这么久提醒一次，别刷屏
STUCK_NOTIFY_INTERVAL_SECONDS = 300
# 图2 里连续这么多秒认不出任何「密函流程界面」，就当这一栏打不下去了（密函开完、
# 或刷新后当前委托失效），回图1 重新选。
LETTER_FLOW_STALL_TIME_OUT = 45
# 「密函卡那一带读不到持有数」要持续这么久才算"这一栏开完"：单次 OCR 漏读（实拍：角色密函
# 的持有数是立绘格角上的小角标，容易漏）不该直接撤离。
LETTER_EXHAUSTED_CONFIRM_SECONDS = 2.0

# 回列表时最多主动按几次 ESC。图2 开始界面按一次就该回图1；第一次常被云游戏吞掉，
# 允许补一次。再多按就会一级一级往上退：图1 再按一次就是大世界，而大世界认不出任何
# 判据，以前就是在这里无限按 ESC（实拍日志：每 70 秒一轮「无法继续 -> 按 ESC 20 秒」）。
MAX_BOARD_ESC_PRESSES = 2
# 画面既不是列表、也不是任何密函流程界面时，先等这么久让过场/淡入/加载结束；
# 还认不出来就当已经离开密函流程（多半是大世界），不再按键，只等用户重新打开列表。
UNKNOWN_SCREEN_SETTLE_SECONDS = 5.0

# 图2 的「自动轮次」开关：开着时标题下面多一行「轮次x/99」。开着会干扰本任务的轮次
# 计算，所以进图2 时检测到就自动点掉。
# 开关是那一行**右侧**的滑块（实拍：标题在 x957，亮色滑块 96x27 在 x1452-1548、
# 和标题同一行；关的时候滑块挪到轨道左边、轨道变暗）。x 用 1600x900 基准的固定值：
# 以前按 OCR 到的标题宽度等比算 +543px，标题框宽度抖几十像素就会点到面板外，
# 2026-12-02 的日志里连续 6 次没关掉、把「自动轮次」留在开着，就是这个问题。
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

# 连续放弃挑战失败这么多次就停任务：ESC 菜单判据失效时，以前会每 40~60 秒
# 再把「放弃挑战」状态机跑一遍，整晚都在局内按 ESC 退不出来。
MAX_GIVE_UP_FAILURES = 2

# 三种委托混在列表那三栏里，同一栏里同时开放多种时按优先级挑（默认兜底 驱离 > 探险 > 扼守；
# 实际顺序由任务类的 priority_schedule 决定，默认全天 扼守 > 探险 > 驱离）：
#   * 驱离：走原来的流程（进本只放技能，不判图不走位）；
#   * 探险 / 扼守：进本先判地图 + 走位 + 破解（DungeonActionMixin 那套）。
MODE_DRIVE = "驱离"
TASK_MODES = (MODE_DRIVE, MODE_EXPLORATION, MODE_DEFENCE)
WALK_MODES = (MODE_EXPLORATION, MODE_DEFENCE)
# 每轮耗时按模式分开统计，显示顺序：驱离 / 扼守 / 探险（三列）
ROUND_STATS_MODES = (MODE_DRIVE, MODE_DEFENCE, MODE_EXPLORATION)
# 同一栏里的模式优先级（实测：扼守 27.4s/轮、探险 28.9s/轮、驱离 40.7s/轮；
# 驱离每轮都要重新加载副本，耗时明显更高）。默认全天 扼守>探险>驱离，不再按时段切换。
# 每行格式「起始分钟-结束分钟 模式>模式>模式」，结束分钟写 60 表示整点；
# 没命中任何时段或整张表都解析不出来时，用 TASK_MODES 的兜底顺序。
# 不做成界面配置：要改直接改任务类上的 priority_schedule / simulated_time。
DEFAULT_PRIORITY_SCHEDULE = "0-60 扼守>探险>驱离"
PRIORITY_RULE_RE = re.compile(r'^\s*(\d{1,2})\s*[-~－—]\s*(\d{1,2})\s*[:：]?\s*(.+?)\s*$')
PRIORITY_SPLIT_RE = re.compile(r'[>＞→]')
# 模拟时钟（simulated_time）：HH:MM
SIM_TIME_RE = re.compile(r'^\s*(\d{1,2})\s*[:：]\s*(\d{1,2})\s*$')
# _picked_slot_key 的初始值：还没从列表挑过任务（和「没命中任何时段」的 None 区分开）
_SLOT_UNSET = object()
# 「进一次本打多少轮」的两个配置（只在对应模式下用），默认都是 20，上限 98。
DEFAULT_ROUNDS = 20
MAX_ROUNDS = 98
ROUND_CONFIG_KEYS = {MODE_EXPLORATION: "探险轮次", MODE_DEFENCE: "扼守轮次"}

# 栏目权重（角色 / 武器 / 魔之楔 三栏之间谁先打）：
#   * 动态权重：每次按三栏「持有数」（要开的密函数量）从多到少排，多的先打；
#   * 自定义权重：按「栏目权重」写的顺序打，默认 角色>武器>魔之楔。
WEIGHT_MODE_DYNAMIC = "动态权重"
WEIGHT_MODE_CUSTOM = "自定义权重"
WEIGHT_MODES = (WEIGHT_MODE_DYNAMIC, WEIGHT_MODE_CUSTOM)
DEFAULT_COLUMN_WEIGHT_ORDER = "角色>武器>魔之楔"
COLUMN_ORDER_SPLIT_RE = re.compile(r'[>＞→,，]')
# 整点前退本重进：临近整点的最后这么多分钟内（默认 10 分钟，即 :50 起），
# 正在打探险/扼守就提前退本走「再次进行」重进同一任务，把每局 98 轮计数重置，
# 趁密函还在当前小时的开放名单里把这一局续上，尽量延长无尽模式能打的时间。
PRE_HOUR_RESET_LEAD_MINUTES_DEFAULT = 10
PRE_HOUR_RESET_LEAD_MINUTES_MAX = 30
# 离整点不足这么多秒就不冒险重进了，免得刚退出就刷新、选不到原来的密函
PRE_HOUR_RESET_MIN_LEFT_SECONDS = 60
# 外部密函轮换数据取不到时的提醒间隔（秒）
ROTATION_ERROR_LOG_INTERVAL_SECONDS = 600


class AutoLetterOpenTask(DnaMenuNavigationMixin, DungeonActionMixin, AutoExpulsion):
    """全自动「自动开密函」：在委托密函列表里挑任务开密函，一直打到不能再打。

    **全部按栏目权重挑栏，同一栏里模式优先级全天统一为 扼守 > 探险 > 驱离**：

      * 驱离：进本只放技能（老行为，不判图不走位）；但每轮都要重新加载副本，
        实测约 40.7 秒/轮（扼守 27.4、探险 28.9），所以同栏里排最后；
      * 探险 / 扼守：进本先判地图、走位、破解机关（DungeonActionMixin 那套），每进一局
        走一次；进一次本按「探险轮次」/「扼守轮次」打满一轮就撤离到结算界面点「再次进行」
        重开一局。

    图1 = 委托密函列表（角色 / 武器 / 魔之楔 三栏，每栏一行「持有数N」+ 任务槽）；
    图2 = 某个密函任务的开始界面，也就是「自动驱离」平时开工的那个界面。

    流程：
      1) 图1：读三栏的「持有数」，按栏目权重（动态/自定义）在**勾了**的栏里从高到低看，
         每栏挑该栏开放的最高优先级模式（扼守 > 探险 > 驱离），持有数>0 才点它进图2；
         （图2 只有从图1 点任务才进得去，别处到不了）
      2) 图2：点「选择密函」开打。打完一把游戏给的是**结算界面**（委托完成 / 再次进行 /
         退出委托），所以内层循环就在结算界面点「再次进行」-> 密函选择 -> 打 -> 密函奖励
         -> 结算，一直重复打这一栏，中途不主动回列表；
      3) 出现下面任一种情况才点「退出委托」/按 ESC 回图1，重新扫描换任务：
           - 密函选择弹窗里能选的密函卡都没了（只剩「⊘ 不使用」，卡牌那一条读不到持有数）
             -> 这一栏的密函开完了；
           - 这一栏累计打满了持有数上限（每打一轮消耗一张）；
           - 自定义 priority_schedule 跨过时段边界（默认全天一个时段，不会发生）；
           - 连续 LETTER_FLOW_STALL_TIME_OUT 秒认不出任何密函流程界面（当前委托失效等）；
           - 游戏自己把我们踢回了图1 列表。
        不再按刷新倒计时到点就撤离：一个时段内会一直打当前这一栏，直到上面这些情况。
        回列表最多按 MAX_BOARD_ESC_PRESSES 次 ESC；认不出界面时改走菜单导航
        （确实在大世界才按 ESC 开菜单），不再盲目连按。
      4) 三栏都没有可打的任务时，读图1 右下角倒计时等刷新再扫一遍；
         「等待刷新」关掉则直接结束任务。

    栏目选择（角色 / 武器 / 魔之楔，多选，默认三栏全勾）：
      勾了哪几栏就打哪几栏的密函本。没勾的那栏跳过（哪怕它持有数>0、有可打的任务也不碰），
      只看勾上的栏。三栏一个都没勾时等于没有可打的委托，走「等待刷新」。

    模式优先级（同一栏里挑哪种副本；全天统一，不再按时段切换）：
      默认 扼守 > 探险 > 驱离，写死在任务类的 priority_schedule 里（不做成界面配置，
      要改直接改代码）。跨栏仍以栏目权重为准（比如魔之楔还有 300 多张没开，哪怕它
      只开驱离也按动态权重先打它；小时刷新不一定每小时都刷得出能打的模式）。
      拿不到任何靠前模式时本来就是按权重逐栏兜底。调试时给任务类的 simulated_time
      填 HH:MM 可把时钟锚到指定时刻，留空则用系统实时时间。

    栏目权重（角色 / 武器 / 魔之楔 三栏之间先打哪栏，优先于模式优先级）：
      * 动态权重（默认）：每次看列表时按三栏「持有数」（要开的密函数量）从多到少排，
        多的先打；**两栏持有数一致时优先打开出扼守的栏**，再按 探险 > 驱离，
        同模式按 角色>武器>魔之楔；
      * 自定义权重：按配置「栏目权重」里写的顺序打，默认 角色>武器>魔之楔。
      同一栏里同时开放多种可打委托时，再按上面的模式优先级挑。运行中可以实时扣减
      当前栏持有数刷新显示（estimated_column_counts / refresh_live_column_weights），
      但**权重顺序锁定到下次回到密函选择界面（列表）才重排**，避免打完一把权重反转
      就在两栏之间来回退本切换。进了探险/扼守就尽可能打完这一栏，不中途改权重。

    整点前退本重进（延长无尽模式能打的时间）：
      配置「整点前退本重进(分钟)」默认 10（即每小时 :50 起）。正在打探险/扼守、
      当前密函在这一小时的开放名单里仍然有同模式任务时，在下一个行动抉择提前终止本局，
      走「再次进行 -> 选择密函」重进同一任务把每局 98 轮计数重置，这样进入整点刷新后
      还能继续在已开的副本里刷「继续任务」，尽量延长无尽模式能打的时间。每小时只触发
      一次；离整点不足 1 分钟不冒险重进；DNA 轮换数据确认当前栏本小时有同模式才做
      （否则「再次进行」会像 10:25/11:14 那样选不到密函报「任务无法继续」）。
      配置 0 关闭。

    外部密函轮换数据（dna-builder 公开接口，每小时整点后约 1~2 分钟更新）：
      整点新一小时的开放名单到了以后，看最高权重栏有没有驱离/探险/扼守；有且当前
      正在打别的栏（驱离），就处理完当前这一局回列表改打它（整点撤离）。探险/扼守
      进了本就不打断，打完当前栏退本回列表再选。列表 OCR 认糊的任务名也会用它在该栏
      当前开放名单里纠偏；数据取不到或过期时照常只用 OCR。

    轮次耗时统计：
      每完成一轮记一次「本轮耗时 / 平均每轮耗时（驱离 | 扼守 | 探险 三列）」写进日志，
      信息栏「平均每轮耗时」同步显示。驱离一把按「上一次结算 -> 下一次结算」计（含加载）。

    不要把游戏丢在界面上一动不动：
      一局开不起来（start_mission 点不动、"任务无法继续"）时不当成任务结束，而是吞掉它
      回图1 重选接着跑；「等待刷新」也是分段等（每段 10 秒回主循环重扫一次列表）。
      任务一旦真的结束，游戏就留在界面上没人管，云游戏那边时间一长会掉线 ——
      只当用户自己按停止才真的结束（见 recoverable_stop）。
      空窗期（列表上一直刷不出「驱离」）每隔「空窗保活间隔(分钟)」（默认 10 分钟）点进
      一个委托再退出来一次：云游戏是按"长时间未操作"断会话的（实拍弹「连接中断：由于您
      长时间未操作，连接已断开」），框架那套两三像素的鼠标抖动平台不认，得真点几下。
      实测（2026-10-06）：59 / 48 / 30 分钟的空窗都活下来了，只有一段在 30~59 分钟之间
      断掉，所以阈值不是固定的 30 分钟；默认 10 分钟是按最坏情况留的余量。
      保活点进图2 后如果没退回来，_picked_drive_away 会拦住"顺手把随便一个委托开了"。
      撤离后如果落在大世界，会自己按 大世界 -> ESC 菜单(点「历练」) -> 委托页(点
      「委托密函」) 走回图1；日常奖励没清时「历练」会先进「备忘手记」页（图5），
      先点最上面的「委托」再点「委托密函」。

    实现上直接继承 AutoExpulsion：局内的走位/技能/密函选择/密函奖励完全复用，
    这里只加"图1 选任务"和"图1 <-> 图2 的往返判断"。界面判据与坐标见 src/dna_ui/Defs.py。
    """

    # 时段优先级表（整点循环，按小时内的分钟区间）：不做成界面配置，要改直接改这里。
    # 每行格式「起始分钟-结束分钟 模式>模式>模式」，结束分钟写 60 表示整点。
    priority_schedule = DEFAULT_PRIORITY_SCHEDULE
    # 时段判断的模拟时钟（HH:MM）；留空 = 系统实时时间。仅用于调试/测试，不做成界面配置。
    simulated_time = ""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.icon = "icons/tasks/auto_letter.svg"
        self.name = "自动开密函"
        self.description = "全自动"
        self.group_name = "日常"
        self.group_icon = FluentIcon.GAME

        self.default_config.update({
            "栏目选择": list(COLUMN_NAMES),
            "权重模式": WEIGHT_MODE_DYNAMIC,
            "栏目权重": DEFAULT_COLUMN_WEIGHT_ORDER,
            "使用密函轮换数据": True,
            "等待刷新": True,
            "空窗保活间隔(分钟)": KEEPALIVE_INTERVAL_MINUTES_DEFAULT,
            "整点前退本重进(分钟)": PRE_HOUR_RESET_LEAD_MINUTES_DEFAULT,
            "探险轮次": DEFAULT_ROUNDS,
            "扼守轮次": DEFAULT_ROUNDS,
        })
        self.config_description.update({
            "栏目选择": "选择要打哪几栏的密函本（角色 / 武器 / 魔之楔，默认三栏全打）",
            "权重模式": "「动态权重」每次按三栏持有数从多到少排、优先打多的；"
                        "「自定义权重」按「栏目权重」里的顺序打",
            "栏目权重": "「自定义权重」模式下三栏的优先级顺序，默认 角色>武器>魔之楔"
                        "（越靠前越先打，用 > 分隔；没写的栏按默认顺序补在后面）",
            "使用密函轮换数据": "每小时从 dna-builder 公开接口读取当前开放的密函副本"
                                "（角色/武器/魔之楔），辅助识别列表上 OCR 认糊的任务名；"
                                "取不到或过期时照常只用列表 OCR",
            "等待刷新": "列表里暂时没有可打的任务时，等它下次刷新后再扫一遍；关掉则直接结束任务",
            "空窗保活间隔(分钟)": "空窗期每隔这么多分钟点进一个委托再退出来，避免云游戏判定"
                                "「长时间未操作」而断线（实测 30~59 分钟之间会被踢，默认 10 分钟留余量）",
            "整点前退本重进(分钟)": "还是在打探险/扼守时，临近整点的最后这么多分钟（默认 10，"
                                    "即 :50 起）提前退本走「再次进行」重进同一任务，重置每局 98 轮计数，"
                                    "趁当前小时密函仍开放，尽量延长无尽模式能打的时间；0 = 关闭",
            "探险轮次": "探险模式下，进一次本打多少轮（默认 20，上限 98）",
            "扼守轮次": "扼守模式下，进一次本打多少轮（默认 20，上限 98）",
        })
        # 「栏目选择」：勾选框的那几栏（跟「自动探险/无尽」的「地图选择」同一个样式），
        # 勾了哪几栏就打哪几栏，没勾的整栏跳过。
        self.config_type["栏目选择"] = {
            "type": "multi_selection",
            "options": list(COLUMN_NAMES),
        }
        self.config_type["权重模式"] = {
            "type": "drop_down",
            "options": list(WEIGHT_MODES),
        }
        # 探险/扼守每局轮次上限 98（配置界面限制 + rounds_for_mode 里兜底截断）
        for key in ("探险轮次", "扼守轮次"):
            self.config_type[key] = {"max": MAX_ROUNDS}
        self.config_type["整点前退本重进(分钟)"] = {
            "min": 0,
            "max": PRE_HOUR_RESET_LEAD_MINUTES_MAX,
        }
        # 本任务不需要「随机游走 / 挂机模式 / 开局向前走」：驱离进本就原地不动放技能，
        # 探险/扼守 的走位是固定的录制序列（走完再挂机）。
        for key in ("随机游走", "挂机模式", "开局向前走"):
            self.default_config.pop(key, None)

        # 有没有真正进过局内 —— 图2 和"打完一局又回到图2"是同一个界面，靠它区分
        self._entered_mission = False
        # 列表 OCR 的短缓存，避免主循环每 0.1 秒都跑一次整块 OCR
        self._board_cache = None
        self._board_cache_time = 0
        # 「等待刷新」下一次重新读倒计时的时刻（分段等待用）
        self._next_refresh_check = None
        # 下一次空窗期保活的时刻（点进一个委托再退出来）
        self._next_keepalive = 0
        # 上一次"卡住"提醒的时刻（限频用）
        self._last_stuck_notify = 0
        # 是不是本任务自己挑的「驱离」才进的图2 —— 只有它为真才允许在图2 开打，
        # 免得空窗期保活/误点进图2 之后，脚本顺手把随便一个委托开了
        self._picked_drive_away = False
        # 这一把选的是哪种模式（MODE_DRIVE / MODE_EXPLORATION / MODE_DEFENCE）
        self._dungeon_mode = None
        # 探险/扼守：这一局有没有走过位（进本第一帧走一次；结算后重开一局会再走）
        self._walked_this_mission = False
        # 已经离开密函流程（多半是刷新/被踢回了大世界）：进入菜单导航状态，
        # 免得在大世界里盲目按 ESC
        self._lost_flow = False
        # 大世界按 ESC 开菜单的冷却（OCR 漏读时别把菜单开了又关）
        self._last_world_esc = 0
        # 这次回到委托页有没有先点过最上面的「委托」（点委托密函前的保险）
        self._top_commission_clicked = False
        # 这一局在结算界面有没有计过轮次（防止同一结算页每帧重复 +1）
        self._round_result_counted = False
        # 这次退出/撤离是本任务主动发起的：结算界面不再补"最后一轮"
        self._leaving_mission = False
        # 图2 的「自动轮次」是否已确认关掉；没确认前在图2 上（点「选择密函」之前）反复查
        self._auto_rounds_off_confirmed = False
        self._next_auto_rounds_check = 0
        # 这一把这一栏读到的密函「持有数」：每打一轮消耗一张，比配置轮次少时按它收工
        self._entry_letter_count = None
        # 这一栏累计已经打了多少轮（每局打完在结算界面累加，到持有数上限就撤离回列表）
        self._entry_rounds_done = 0
        # 密函卡那一带从什么时候开始就读不到持有数了（要连续一段才算"开完"，防单次漏读）
        self._letter_exhausted_since = 0
        # get_round_info 用它给"这一次行动抉择只数一次"去重
        self._round_counted = False
        # 连续几次「放弃挑战」没退出去：到上限就停任务，别在局内无限按 ESC
        self._give_up_failures = 0
        # 给 recoverable_stop 用：这是本任务自己判定卡死要停，不是用户按停止的
        self._force_stop = False
        # 「自动驱离」在自己 do_run 里初始化这个计数器，这里覆盖了 do_run 就得自己补上，
        # 否则继承来的 handle_in_mission 执行 self.count += 1 时会 AttributeError。
        self.count = 0
        # priority_schedule 解析缓存：(原文, 规则列表)
        self._schedule_cache = None
        # simulated_time 锚点缓存：(原文, 相对系统时钟的秒数偏移)
        self._sim_clock_cache = None
        # 上次打日志/刷新信息栏的时段签名，只在时段切换时打一条日志
        self._last_slot_logged = None
        # 从列表挑中这一栏时所在的时段；运行中时段变了就处理完当前一波回列表重选
        self._picked_slot_key = _SLOT_UNSET
        # 时段优先级切换后，处理完当前这一波/这一局就回列表按新优先级重挑
        self._leave_on_slot_switch = False
        # 每轮耗时统计：上一次记轮次（或进本/结算）的时刻，以及按模式分开的
        # 累计轮次/累计耗时（驱离 / 扼守 / 探险 三列）
        self._round_clock = None
        self._mode_round_stats = self.new_mode_round_stats()
        self._last_round_seconds = None
        # 外部密函轮换数据（dna-builder 每小时开放名单）的数据源与日志去重
        self._mihan_rotation_source = None
        self._last_rotation_signature = None
        self._last_rotation_error_at = 0
        self._last_rotation_error = None
        self._rotation_hour_handled = None
        # 栏目权重：最近一次从列表读到的持有数、当前挑中的栏、上次打过的权重日志
        self._last_board_counts = None
        self._picked_column_index = None
        self._last_weight_logged = None
        # 密函选择界面锁定下来的栏目权重顺序；运行中只扣数量不重排
        self._weight_order_locked = None
        self._last_weight_info_text = ""
        # 整点前退本重进：已经触发过的小时键（YYYYMMDDHH），每小时只触发一次
        self._pre_hour_reset_hour = None

    # ------------------------------------------------------------------
    # 主循环
    # ------------------------------------------------------------------
    def do_run(self):
        self.init_all()
        # 上一次运行如果是因为连续退不出副本被强制停掉的，重新开始时把这两个标志清掉
        self._force_stop = False
        self._give_up_failures = 0
        self.count = 0
        # 每轮耗时统计 / 时段判断都按「本次运行」重新起算
        self._round_clock = None
        self._mode_round_stats = self.new_mode_round_stats()
        self._last_round_seconds = None
        self._sim_clock_cache = None
        self._last_slot_logged = None
        self._leave_on_slot_switch = False
        self._picked_slot_key = _SLOT_UNSET
        self._last_board_counts = None
        self._picked_column_index = None
        self._last_weight_logged = None
        self._weight_order_locked = None
        self._last_weight_info_text = ""
        self._pre_hour_reset_hour = None
        self._rotation_hour_handled = None
        self._last_rotation_signature = None
        self._last_rotation_error_at = 0
        self._last_rotation_error = None
        self.load_char()
        self.wait_for_start_state()
        while True:
            # 已经离开了密函流程（可能回到了大世界）：只等用户/游戏回到列表或开始界面。
            # 这里绝不能继续按 ESC —— 大世界里 ESC 只会开关主菜单，永远回不到列表。
            # 必须放在 in_team() 前面：大世界也挂着自己的 HUD（等级/终结技），
            # in_team() 在大世界可能为真，先判它就会继续跑局内逻辑（超时 -> 放弃挑战
            # -> 不停按 ESC）。
            if self._lost_flow:
                self.wait_letter_flow_back()
                continue

            if self.in_team():
                self._lost_flow = False
                self._entered_mission = True
                self.handle_in_mission()
                self.sleep(0.1)
                continue

            # 图1：列表上就选任务（放在最前面判：万一同位置还有其他按钮也不能抢到这条分支）
            if self.is_letter_board():
                self._entered_mission = False
                self._picked_drive_away = False
                if not self.pick_drive_away():
                    self.handle_no_drive_away()
                self.sleep(0.2)
                continue

            self.run_letter_missions()
            self.sleep(0.1)

    # ------------------------------------------------------------------
    # 进本后：探险 / 扼守 才判图 + 走位；驱离只放技能（保持原行为）
    # ------------------------------------------------------------------
    def walk_when_entered(self):
        """进本第一帧走位：判地图并跑对应的外部行动逻辑，**每次进本只跑一次**。

        只有探险 / 扼守要，驱离直接跳过。开密函这条路径（点开始 -> 选密函 -> 进本）
        不返回 Mission.START，所以走位挂在进本第一帧；结算后点「再次进行」重开一局会
        再走一次（见 handle_mission_interface 里的清零）。
        """
        if not self.is_walk_mode() or self._walked_this_mission:
            return
        self._walked_this_mission = True
        self.log_info("已进入副本：判地图并执行外部行动逻辑")
        self.walk_to_aim(delay=2)

    def move_on_begin(self):
        """进本后原地不动：本任务没有「挂机模式」这种开局处理。

        驱离就是站着放技能；探险/扼守 的走位在 walk_when_entered 里做，和这里无关。
        """
        return True

    def handle_in_mission(self):
        # 回到局内 = 这一波打完了：下一次行动抉择要能再记一轮（每轮清零）。
        # 不清零的话 get_round_info 会被"这一轮已数过"挡住，轮次永远停在 1。
        self._round_counted = False
        if self._round_clock is None:
            # 进本第一帧（开密函路径不走 Mission.START 时靠这里起算每轮耗时）。
            # 驱离的时钟在结算时已经记下（下一次结算的起点），这里不会覆盖。
            self._round_clock = time.time()
        self.walk_when_entered()
        super().handle_in_mission()

    def handle_mission_interface(self, stop_func=lambda: False):
        if self.is_walk_mode() and self.find_result_again_btn():
            # 结算界面 = 这一局结束；接下去点「再次进行」是新的一局，要重新判图 + 走位
            self._walked_this_mission = False
        return super().handle_mission_interface(stop_func=stop_func)

    def give_up_mission(self, timeout=0):
        """放弃挑战：连续失败 MAX_GIVE_UP_FAILURES 次就停任务。

        正常只要一次就能退（ESC -> 放弃挑战 -> 二次确认）。但云游戏断线、键盘焦点
        丢了、或界面判据又失效时，give_up_mission 会每轮都超时，上层又立刻再来
        一次 —— 实拍日志从 02:07 一直按 ESC 到 06:39。这里给连续失败封顶，避免
        整晚在局内空转；停任务前响铃 + 弹一次通知。
        """
        if super().give_up_mission(timeout=timeout):
            self._give_up_failures = 0
            return True
        self._give_up_failures += 1
        if self._give_up_failures >= MAX_GIVE_UP_FAILURES:
            self._force_stop = True
            message = (f"连续 {self._give_up_failures} 次放弃挑战失败"
                       "（ESC 菜单打不开/退不出副本），先停止任务，避免一直按 ESC")
            self.log_info_notify(message)
            self.soundBeep()
            raise TaskDisabledException
        self.log_info(f"放弃挑战失败（第 {self._give_up_failures} 次），稍后重试")
        self.sleep(1)
        return False

    def handle_mission_start(self):
        """任务开始：探险/扼守先判图 + 走位再等开战；驱离沿用原行为（睡 2 秒）。"""
        self._give_up_failures = 0
        # 探险/扼守每局重新起算每轮耗时；驱离按「上一次结算 -> 这一次结算」算一把
        # （含点再次进行/选密函/加载的时间），这里不能重置时钟。
        if self.is_walk_mode() or self._round_clock is None:
            self._round_clock = time.time()
        if not self.is_walk_mode():
            return super().handle_mission_start()
        self.walk_when_entered()
        if not self.in_team():
            self.log_info("外部行动后未在副本内（可能已退出），等待重开任务")
            return
        time_out = self.action_timeout + 10
        self.log_info(f"外部行动执行完毕，等待战斗开始，{time_out} 秒后超时")
        if not self.wait_until(lambda: self.is_in_combat() or self.find_esc_menu(),
                               post_action=self.get_wave_info, time_out=time_out):
            self.log_info("等待战斗开始超时，重开任务")
            self.open_in_mission_menu()
        else:
            self.log_info("战斗开始")

    def letter_stop_func(self):
        """行动抉择弹窗出现时调用：探险/扼守打满本轮次返回 True；驱离只计数不设上限。

        三种模式都会数轮次（驱离也数，信息栏「轮次计算」才看得到进度）；只有探险/扼守
        会在打到"配置轮次 / 这把的剩余上限"时返回 True 收工。时段优先级切换时也在这里
        收工（打完当前这一波就回列表按新优先级重挑）。临近整点且当前任务仍开放时，
        提前返回 True 走「退本重进」重置每局轮次，延长无尽模式能打的时间。
        """
        prev_round = self.current_round
        self.get_round_info()
        if self.is_walk_mode() and self.current_round > prev_round:
            self.record_round_time(self.current_round - prev_round)
        self.update_rounds_info()
        if not self.is_walk_mode():
            return False
        if self._leave_on_slot_switch:
            return True
        if self.current_round >= self.rounds_this_mission():
            return True
        if self.should_pre_hour_reset():
            self._pre_hour_reset_hour = self.current_hour_key()
            left = self.pre_hour_reset_window_left()
            self.log_info(f"临近整点（还剩约 {int(left or 0)} 秒）：退本重进重置本局轮次，"
                          f"趁当前密函仍开放延长无尽模式")
            return True
        return False

    def rounds_this_mission(self):
        """这一局打多少轮：**配置轮次**，但不超过这一栏"还没打到上限"的剩余轮数。

        无尽模式每打一轮消耗一张密函。配置轮次是每局打的量；进本时读到的持有数是这一栏
        的总上限 —— 每局打完在结算界面把轮次累加（account_mission_rounds），累计到上限
        就撤离回列表（finish_letter_round 里判）。读不到持有数时不设上限，按配置轮次打。
        """
        rounds = self.rounds_for_mode(self.current_task_mode())
        if self._entry_letter_count is None:
            return rounds
        left = max(0, self._entry_letter_count - self._entry_rounds_done)
        return min(rounds, left)

    def account_mission_rounds(self):
        """一局结束：把这一局打的轮次累加进"这一栏已打多少轮"。"""
        self._entry_rounds_done += max(0, self.current_round)
        self.current_round = 0
        self._round_counted = False
        self.update_rounds_info()

    def account_drive_away_round(self):
        """驱离：一进结算界面就算打了一轮（它没有「行动抉择」那种波次信号可数）。

        一把的耗时按「上一次结算 -> 这一次结算」计（含加载/选密函等中间环节）：
        record_round_time 记完后会把时钟拨到本次结算时刻，作为下一把的起点。
        """
        self._entry_rounds_done += 1
        self.current_round = 0
        self._round_counted = False
        self.record_round_time(1)
        self.update_rounds_info()

    def account_result_round(self):
        """结算界面收工：补计"最后一波没出行动抉择"的那一轮，再把这一局计入总数。

        第 N 波打完有时直接进结算、不出行动抉择，get_round_info 没机会跑，
        current_round 会少 1；少这一轮会让后面的轮次一直对不上（打到持有数也不停）。
        本任务自己撤离/放弃的那一局不补：进结算前已经在行动抉择里计过了。
        """
        if self._round_result_counted:
            return
        self._round_result_counted = True
        # _round_counted=True 表示刚在行动抉择里数过这一波（结算紧跟弹窗），别重复加；
        # False 才说明是打完最后一波直接进的结算，这一轮要补上。
        if not self._leaving_mission and not self._round_counted:
            cap = self.rounds_this_mission()
            if self.current_round < cap:
                self.current_round += 1
                self.info_set("当前轮次", self.current_round)
                self.log_info(f"结算界面补计最后一轮：{self.current_round}/{cap}")
                self.record_round_time(1)
        self.account_mission_rounds()

    @staticmethod
    def new_mode_round_stats():
        return {mode: {"rounds": 0, "seconds": 0.0} for mode in ROUND_STATS_MODES}

    def record_round_time(self, rounds, mode=None):
        """记一次「完成了 rounds 轮」：按模式累计耗时，日志/信息栏显示三列平均每轮耗时。"""
        try:
            rounds = int(rounds)
        except (TypeError, ValueError):
            return
        if rounds <= 0:
            return
        if mode not in TASK_MODES:
            mode = self.current_task_mode()
        now = time.time()
        if self._round_clock is None:
            self._round_clock = now
        elapsed = max(0.0, now - self._round_clock)
        self._round_clock = now
        stats = self._mode_round_stats.setdefault(mode, {"rounds": 0, "seconds": 0.0})
        stats["rounds"] += rounds
        stats["seconds"] += elapsed
        self._last_round_seconds = elapsed / rounds
        averages = self.format_mode_averages()
        self.log_info(f"本轮耗时 {self.format_seconds(elapsed)}（{mode}，{rounds} 轮）；"
                      f"平均每轮耗时：{averages}")
        self.info_set("平均每轮耗时", averages)

    def format_mode_averages(self):
        """三列平均每轮耗时：驱离 | 扼守 | 探险（还没打过的显示 -）。"""
        parts = []
        for mode in ROUND_STATS_MODES:
            stats = self._mode_round_stats.get(mode)
            if stats and stats["rounds"] > 0:
                parts.append(f"{mode} {self.format_seconds(stats['seconds'] / stats['rounds'])}"
                             f"（{stats['rounds']}轮）")
            else:
                parts.append(f"{mode} -")
        return " | ".join(parts)

    @staticmethod
    def format_seconds(seconds):
        seconds = max(0.0, float(seconds))
        if seconds < 60:
            return f"{seconds:.1f}秒"
        minutes, rest = divmod(seconds, 60)
        if minutes < 60:
            return f"{int(minutes)}分{rest:.1f}秒"
        hours, minutes = divmod(int(minutes), 60)
        return f"{hours}小时{minutes}分{rest:.0f}秒"

    def update_rounds_info(self):
        """信息栏「轮次计算」那一栏：已打/轮次上限（持有数，读不到就显示 ?）。

        每从图1 挑一次任务（= 回到初始界面）都会重置成 0/上限，之后每打一轮往上加。
        同时实时扣减当前栏的持有数刷新「栏目权重」显示（排序仍保持选择时锁定的）。
        """
        done = self._entry_rounds_done + max(0, self.current_round)
        cap = "?" if self._entry_letter_count is None else self._entry_letter_count
        self.info_set("轮次计算", f"{done}/{cap}")
        self.refresh_live_column_weights()

    def entry_rounds_full(self):
        """这一栏累计已经打到（或超过）持有数上限了。"""
        return (self._entry_letter_count is not None
                and self._entry_rounds_done >= self._entry_letter_count)

    def leave_to_board(self):
        """回到委托密函列表：先撤离副本，再从结算/开始界面回列表。

        撤离本身走 CommissionsTask.quit_mission（和委托副本同一套状态机：行动抉择点
        「撤离」/ ESC 菜单点「放弃挑战」+ 二次确认「确定」）；这里只负责之后那几步：
        结算界面点「退出委托」-> 图4（就是「选择密函」页，不用再按 ESC）。

        回不去（多半是委托刷新/被踢回大世界）就进入 _lost_flow，不再按 ESC。
        """
        self._leaving_mission = True
        self.log_info("撤离：回委托密函列表")
        self.quit_mission()
        if self.press_esc_back_to_board(time_out=30):
            self.log_info("已经回到委托密函列表")
            return True
        self.enter_lost_flow("撤离副本后没能回到委托密函列表")
        return False

    def _board_arrived(self):
        """回到图1 列表后的状态清理：下一把必须重新从列表挑任务。"""
        self._entered_mission = False
        self._picked_drive_away = False
        self._lost_flow = False
        self._top_commission_clicked = False
        self._round_result_counted = False
        self._leaving_mission = False
        self._leave_on_slot_switch = False
        self._round_clock = None
        self._picked_slot_key = _SLOT_UNSET
        self._give_up_failures = 0
        return True

    def press_esc_back_to_board(self, time_out=20):
        """从结算/图2 回图1：只在认得出「还能往上退」的界面才按 ESC。

        结算界面点「退出委托」直接回图4（「选择密函」页），不用按 ESC；
        只有停在新任务的开局界面/密函选择弹窗时才按 ESC（最多 MAX_BOARD_ESC_PRESSES 次）。
        画面认不出来（过场、大世界、云游戏遮罩）时只等不按：大世界里 ESC 只会开关
        主菜单，多按几下还会把游戏从列表再退一层，以前就是在这里无限空转。
        """
        deadline = time.time() + time_out
        esc_presses = 0
        unknown_since = None
        # 页面级焦点模拟一次，别在循环里反复点画面中心（菜单开着时中心点击会把它关掉）
        self.ensure_game_foreground()
        while time.time() < deadline:
            if self.is_letter_board(force=True):
                return self._board_arrived()
            if self.find_result_again_btn():
                # 结算界面：点「退出委托」回列表
                self.click_ui_coord(COORD.RESULT_QUIT, name="letter_result_quit", after_sleep=1)
                unknown_since = None
                continue
            if self.confirm_giveup_dialog():
                # 撤离时留下的「放弃挑战」二次确认：点确定，别等它超时
                self.click_giveup_confirm()
                unknown_since = None
                continue
            # 正常不会走到这里：结算点「退出委托」就直接回图4（选择密函页）。
            # 只有停在新任务的开局界面、或密函选择弹窗时，才按 ESC 往上一页退。
            if self.find_start_interface() or self.find_letter_interface():
                unknown_since = None
                if esc_presses >= MAX_BOARD_ESC_PRESSES:
                    # 按过了还停在这一页：可能是画面/焦点问题，不再加按
                    self.sleep(0.5)
                    continue
                self.release_pointer_lock()
                self.release_modifiers()
                esc_presses += 1
                self.send_key("esc", down_time=0.12)
                self.wait_until(self.is_letter_board, time_out=2, raise_if_not_found=False)
                continue
            if self.find_esc_menu():
                # 还停在局内 ESC 菜单：走统一撤离状态机点「放弃挑战」
                self.leave_mission_once()
                unknown_since = None
                continue
            # 认不出任何密函界面：先等过场结束，等不到就放弃按键，交给 wait_letter_flow_back
            if unknown_since is None:
                unknown_since = time.time()
            elif time.time() - unknown_since >= UNKNOWN_SCREEN_SETTLE_SECONDS:
                return False
            self.sleep(0.3)
        return self.is_letter_board(force=True) and self._board_arrived()

    def enter_lost_flow(self, reason):
        """离开密函流程（多半到了大世界）：停掉盲目 ESC，改走菜单导航回列表。"""
        if not self._lost_flow:
            self._lost_flow = True
            self.log_info(reason + "，改用菜单导航回委托密函列表")
        self.notify_stuck(reason + "，正在用菜单导航自己走回委托密函列表")

    def scan_commission_tabs(self):
        """委托页的子页签条（图3/图5）：返回 («委托密函»框, 日常奖励页框)。"""
        box = self.screen_box('COMMISSION_SUBTABS')
        self.draw_boxes(box.name, box, 'blue')
        items = self.ocr(box=box, match=None)
        letter_tab = next((item for item in items if '委托密函' in item.name), None)
        daily_tab = next((item for item in items
                          if '备忘手记' in item.name or '入门指南' in item.name), None)
        return letter_tab, daily_tab

    def wait_letter_flow_back(self):
        """离开密函流程后自己走回图1。

        正常回列表（不经过主菜单/大世界）：局内 ESC 菜单 -> 放弃挑战/退出结算 ->
        结算界面 -> 点「退出委托」-> 图4（就是「选择密函」页，不用再按 ESC）。
        委托页、主菜单、大世界 ESC 只是"已经停在那里"时的兜底（启动时/被游戏踢出去），
        不是每次回列表都要走的一步。

        委托页先用最上层「委托」当保险，再直接点「委托密函」子页签；日常奖励没清时
        点完「委托」就会回到「委托/夜航手册/委托密函/悬赏委托」这一页，不用 D 翻页。
        """
        if self.is_letter_board(force=True):
            self.log_info("已经回到委托密函列表，继续")
            return self._board_arrived()
        if self.in_letter_flow_screen(include_esc_menu=False):
            self.log_info("已经回到密函流程，先退回列表重新挑任务")
            self._lost_flow = False
            # 这个开始界面不是本任务挑的，必须回列表重新选，别顺手开打
            self._picked_drive_away = False
            return True

        if self.find_esc_menu():
            # 还在局内 ESC 菜单：走统一撤离状态机点「放弃挑战」，别拿 ESC 关菜单
            self.log_info("还在局内 ESC 菜单，点「放弃挑战」")
            self.leave_mission_once()
            self.sleep(0.6)
            return False

        letter_tab, daily_tab = self.scan_commission_tabs()
        # 点「委托密函」之前先把最上面的「委托」点一次当保险：图5 的子页签可能停在
        # 「入门指南/备忘手记」，先回到委托大类再找委托密函更稳。每个委托页只点一次。
        if (letter_tab is not None or daily_tab is not None) and not self._top_commission_clicked:
            top_tab = self.find_top_nav_tab('委托')
            if top_tab is not None:
                self.log_info("委托页：先点最上面的「委托」当保险")
                self.click_box_random(top_tab, after_sleep=1.0)
                self._top_commission_clicked = True
                return False
        if letter_tab is not None:
            self.log_info("委托界面：点「委托密函」")
            self.click_box_random(letter_tab, after_sleep=1.2)
            return False
        if daily_tab is not None:
            # 已经点过最上面的「委托」还停在这里：说明子页签没切过去，等它自己切
            self.log_info("委托界面还停在「%s」，等顶部「委托」切回委托页" % daily_tab.name.strip())
            self.sleep(0.8)
            return False

        is_menu, li_li = self.scan_main_menu()
        if is_menu and li_li is not None:
            self.log_info("大世界菜单：点「历练」")
            self.click_box_random(li_li, after_sleep=1.2)
            self._top_commission_clicked = False
            return False

        # 确实在大世界（右上角 UI 模板命中）才 ESC 开菜单；其它认不出的画面只等
        if self.is_open_world():
            self.press_esc_to_main_menu()
            return False

        now = time.time()
        if now - self._last_stuck_notify >= STUCK_NOTIFY_INTERVAL_SECONDS:
            self.notify_stuck("已离开密函流程，暂时认不出界面，不按键，等画面恢复")
        self.sleep(1)
        return False

    def finish_letter_round(self):
        """探险/扼守本内打满一轮。

        返回 True = 已经回列表了（调用方直接 return）；False = 接着在结算界面点
        「再次进行」重开一局。每局结束先把这局打的轮次累加；累计到这一栏的持有数上限
        （或时段优先级切换）就回列表。
        """
        self._walked_this_mission = False
        played = max(0, self.current_round)
        self.account_mission_rounds()
        # 这一局的轮次已经在行动抉择里计过了，结算界面别再加一次
        self._round_result_counted = True
        if self._leave_on_slot_switch:
            self._leave_on_slot_switch = False
            self.log_info("时段优先级切换，本轮次打完，回列表重新选择")
            self.leave_to_board()
            return True
        if self.entry_rounds_full():
            self.log_info(f"这一栏已累计打满 {self._entry_rounds_done}/"
                          f"{self._entry_letter_count} 轮，撤离回列表重新选择")
            self.leave_to_board()
            return True
        if self.pre_hour_reset_window_left() is not None:
            # 本小时已经在退本重进窗口里（无论是 98 轮打满还是临近整点触发），
            # 重进后本小时不再重复退本
            self._pre_hour_reset_hour = self.current_hour_key()
        cap = self._entry_letter_count
        tail = f"（这栏累计 {self._entry_rounds_done}/{cap}）" if cap is not None else ""
        self.log_info(f"本局已打 {played} 轮{tail}，撤离到结算界面重新开始")
        try:
            if self.in_team() or self.find_action_dialog_retreat():
                self._leaving_mission = True
                self.quit_mission()
        except Exception as e:
            self.log_info(f"撤离失败（{e}），回列表重新选择")
            self.leave_letter_start()
            return True
        return False

    def wait_for_start_state(self, time_out=300):
        """启动时认图4 列表、图2 开始界面或结算界面；认不出就交给菜单导航自己走。

        不再要求用户先手动打开「委托密函」：大世界启动时按 ESC -> 历练 -> 委托密函
        走回去（见 wait_letter_flow_back）；其它认不出的画面只等，不盲目按键。
        time_out 保留参数兼容旧调用，已经不需要在这里等用户手动开界面。
        """
        if self.is_letter_board() or self.find_start_interface() or self.find_result_again_btn():
            return True
        self.log_info_notify("启动时没认出委托密函界面，自动按 "
                             "大世界 -> ESC 菜单 -> 历练 -> 委托密函 走回去")
        self.soundBeep()
        self._lost_flow = True
        return True

    # ------------------------------------------------------------------
    # 图2：一直重复打当前这一栏
    # ------------------------------------------------------------------
    def run_letter_missions(self):
        """在图2 里一直重复打当前这一栏，直到打满持有数 / 密函开完 / 时段切换 / 被踢回列表。

        不再按刷新倒计时到点就撤离：一个时段内一直打这一栏，跨过时段边界（如 13:40）
        才收尾回列表按新优先级重挑。

        整个循环体包在 try 里：start_mission 点了开始但界面一直不往前走时会抛
        TaskDisabledException（"任务无法继续"），那只说明这一局没开成 —— 吞掉它、
        回列表重选继续跑。任务真结束的代价是游戏被丢在界面上没人管，云游戏会掉线。
        用户自己按的停止不算在内（见 recoverable_stop）。
        """
        if not self._picked_drive_away:
            # 不是本任务挑的「驱离」就进来了（空窗期保活、误点、或启动时本来就停在图2）：
            # 不要顺手把随便一个委托开了，退回列表重新挑。
            self.log_info("当前不是自己挑的「驱离」，先退回列表")
            self.leave_letter_start()
            return
        last_flow_time = time.time()
        while True:
            try:
                now = time.time()
                # 时段优先级动态切换（整点循环里的分钟区间边界，如 13:40）：
                # 切了就处理完当前这一波/这一局回列表，按新优先级重新挑任务。
                slot_changed = self.check_slot_change()
                # 整点轮换数据到了：最高权重栏本小时有驱离/探险/扼守且正在打别的栏，
                # 就处理完当前这一波/这一局回列表改打它（整点撤离）。
                self.check_mihan_rotation_switch()
                if self.in_team():
                    self._entered_mission = True
                    last_flow_time = time.time()
                    self.handle_in_mission()
                    self.sleep(0.1)
                    continue

                # 游戏自己把我们踢回列表了（刷新后当前委托失效等）
                if self.is_letter_board():
                    self._board_arrived()
                    self.log_info("已经回到委托密函列表")
                    return

                # 时段优先级切换了，而且现在不在副本里、也不在结算界面（开始界面/密函选择
                # 弹窗这些还没开打的地方）：直接退回列表按新优先级重挑。结算界面交给下面
                # 的分支处理；密函奖励弹窗等它走完，别把已打完这局的奖励跳过。
                if (slot_changed and not self.in_team() and not self.find_result_again_btn()
                        and (self.find_start_interface() or self.find_letter_interface()
                             or self.find_manual_select_btn())):
                    self.log_info("时段优先级已切换，当前不在副本内，回列表重新选择")
                    self._leave_on_slot_switch = False
                    self.leave_letter_start()
                    return

                # 密函选择弹窗：能选的密函卡都没了（只剩 ⊘ 不使用）-> 这一栏开完了
                if self._entered_mission and self.find_letter_interface() and self.letter_exhausted():
                    if self._letter_exhausted_since == 0:
                        self._letter_exhausted_since = now
                        self.log_info("密函卡那一条没读到持有数，先再确认一下（怕单次 OCR 漏读）")
                    elif now - self._letter_exhausted_since >= LETTER_EXHAUSTED_CONFIRM_SECONDS:
                        self.log_info("这一栏的密函已经开完，回列表重新选择")
                        self.leave_to_board()
                        return
                else:
                    self._letter_exhausted_since = 0

                if self.in_letter_flow_screen():
                    last_flow_time = now
                elif now - last_flow_time > LETTER_FLOW_STALL_TIME_OUT:
                    self.log_info("密函任务无法继续进行，回列表重新选择")
                    self.leave_letter_start()
                    return

                if self._leave_on_slot_switch and self.find_result_again_btn():
                    # 时段优先级切换了，且这一局也打完了（结算界面）：回列表重新选
                    if self.is_walk_mode():
                        self.account_result_round()
                    elif not self._round_result_counted:
                        # 驱离：没有「行动抉择」那种波次信号，一进结算界面就算打了一轮
                        self._round_result_counted = True
                        self.account_drive_away_round()
                    self.log_info("时段优先级切换，本轮次打完，回列表重新选择")
                    self._leave_on_slot_switch = False
                    self.leave_to_board()
                    return

                if self._entered_mission and self.find_result_again_btn():
                    # 一局结束（结算界面）：先把这一局算进"这一栏已打多少轮"
                    if self.is_walk_mode():
                        # 探险/扼守：最后一波可能直接进结算、没有行动抉择，
                        # account_result_round 会把少掉的那一轮补上再累加
                        self.account_result_round()
                    else:
                        # 驱离：没有「行动抉择」那种波次信号，一进结算界面就算打了一轮
                        if not self._round_result_counted:
                            self._round_result_counted = True
                            self.account_drive_away_round()
                    # 累计到持有数上限就回列表，否则接着点「再次进行」打下一局
                    if self.entry_rounds_full():
                        self.log_info(f"这一栏已累计打满 {self._entry_rounds_done}/"
                                      f"{self._entry_letter_count} 轮，撤离回列表重新选择")
                        self.leave_to_board()
                        return

                if (not self._auto_rounds_off_confirmed and self.find_start_interface()
                        and now >= self._next_auto_rounds_check):
                    # 图2 上、点「选择密函」之前：确认「自动轮次」是关的（开着会干扰轮次计算）
                    self._next_auto_rounds_check = now + 2
                    if self.ensure_auto_rounds_off():
                        self._auto_rounds_off_confirmed = True
                    else:
                        # 没关掉别每 2 秒点一遍：会反复 toggle 开关。隔 15 秒再试。
                        self._next_auto_rounds_check = now + 15

                status = self.handle_mission_interface(stop_func=self.letter_stop_func)
                if status == Mission.STOP:
                    if self.finish_letter_round():
                        return
                    self.sleep(0.1)
                    continue
                if status == Mission.CONTINUE and self.is_walk_mode():
                    # 探险/扼守：和全自动扼守流程的「继续轮次」一样，续下一轮前重置本局
                    # 状态（超时计时变成按波算）、等回到局内。驱离保持原样不动。
                    self.log_info("任务继续")
                    self.init_for_next_round()
                    self.wait_until(self.in_team, time_out=self.action_timeout,
                                    raise_if_not_found=False)
                if status == Mission.START:
                    # 等进局内别抛异常：加载慢时 in_team 晚几秒认出来，抛出去会把任务打死
                    self.wait_until(self.in_team, time_out=30, raise_if_not_found=False)
                    self.init_all()
                    self._round_result_counted = False
                    self._leaving_mission = False
                    self._entered_mission = True
                    self.handle_mission_start()
                self.sleep(0.1)
            except TaskDisabledException:
                if not self.recoverable_stop():
                    raise
                self.log_info("这一局没能开起来，回列表重新选择")
                self.leave_letter_start()
                return

    def recoverable_stop(self):
        """这一次 TaskDisabledException 是用户按了停止，还是只是这一局没开成？

        TaskDisabledException 有两个来源：
          * 用户在界面上停止任务 —— executor.check_enabled 会先把 current_task 清成
            None 再抛，这种必须继续往上抛、让任务真的结束；
          * 本任务连续放弃挑战失败、置了 _force_stop —— 也必须结束，不然会继续按 ESC；
          * start_mission 点了开始但界面一直不往前走、20 秒后主动放弃这一局
            （"任务无法继续"）—— 那种只是这一局没开成，吞掉它、回列表重选继续跑。
        任务真结束的代价是游戏被丢在界面上没人管，云游戏那边时间一长就掉线。
        """
        if getattr(self, '_force_stop', False):
            return False
        return self.executor.current_task is not None

    def letter_exhausted(self):
        """密函选择弹窗里还有没有可选的密函卡。

        判据：卡牌矩阵那一行本来每张密函卡都印着持有数（实拍 100 / 85 / 85 ...），
        「⊘ 不使用」那一格没有数字；密函开完后只剩「不使用」，这一行就读不到任何数字了。
        只在密函选择弹窗上调用。
        """
        box = self.screen_box('LETTER_CARD_ROW')
        self.draw_boxes(box.name, box, 'blue')
        return not self.ocr(box=box, match=DIGIT_RE)

    def leave_letter_start(self, time_out=20):
        """从图2 离开回图1：结算界面点「退出委托」，图2 按 ESC 返回。

        回不去就进入 _lost_flow，改走菜单导航（大世界 -> ESC -> 历练 -> 委托密函），
        不再像以前那样把 ESC 按满 20 秒。
        """
        self._leaving_mission = True
        if self.is_letter_board(force=True):
            return self._board_arrived()
        if self.press_esc_back_to_board(time_out=time_out):
            return True
        # 回不去列表通常意味着已经离开了密函流程（刷新/被踢回大世界）或云游戏断线了。
        # 带限频地提醒一下，然后只等不按，别在大世界里一直按 ESC。
        self.enter_lost_flow("没能返回委托密函列表")
        return False

    def in_letter_flow_screen(self, include_esc_menu=True):
        """当前是不是密函流程里某个能认出来的界面（用来判断这一栏还打不打得了）。

        include_esc_menu=False 时不算局内 ESC 菜单：大世界的主菜单可能也有形似的图标，
        用它判断"已经回到密函流程"会误点「放弃挑战」。
        """
        return bool(self.find_start_interface()
                    or self.find_result_again_btn()
                    or self.find_letter_interface()
                    or self.find_manual_select_btn()
                    or self.find_letter_reward_btn()
                    or self.find_action_dialog_continue()
                    or self.find_action_dialog_retreat()
                    or (include_esc_menu and self.find_esc_menu()))

    def keepalive_interval_seconds(self):
        """空窗期保活间隔（秒），取自配置「空窗保活间隔(分钟)」。"""
        try:
            minutes = float(self.config.get("空窗保活间隔(分钟)", KEEPALIVE_INTERVAL_MINUTES_DEFAULT))
        except (TypeError, ValueError):
            minutes = KEEPALIVE_INTERVAL_MINUTES_DEFAULT
        return max(1.0, minutes) * 60

    def frame_missing(self):
        """现在是不是已经取不到游戏画面了。

        云游戏断线 / 页面被关掉之后抓帧会一直拿不到东西（ok 的日志是
        windows_graphics:no frame for 10 sec, try to restart），这种时候认界面、
        点击全是白费 —— 与其一直"认不出界面"地空转，不如说出来等画面回来。
        """
        try:
            return self.frame is None
        except Exception:
            return True

    def notify_stuck(self, message):
        """卡住时的提醒：最多每 STUCK_NOTIFY_INTERVAL_SECONDS 秒响一次，别刷屏。"""
        if self.frame_missing():
            message += "（现在连游戏画面都取不到，云游戏大概率已经断线了）"
        now = time.time()
        if now - self._last_stuck_notify < STUCK_NOTIFY_INTERVAL_SECONDS:
            self.log_info(message)
            return
        self._last_stuck_notify = now
        self.log_info(message)
        self.log_info_notify(message)
        self.soundBeep()

    # ------------------------------------------------------------------
    # 图1：读列表、点「驱离」
    # ------------------------------------------------------------------
    def is_letter_board(self, force=False):
        return self.scan_letter_board(force=force)["on_board"]

    def scan_letter_board(self, force=False, ttl=1.0):
        """OCR 委托密函列表，解析出每栏的「持有数」和「驱离」位置。

        返回 {"on_board": bool, "counts": [int|None]x3, "drive_away": [Box|None]x3}。
        整块列表一次 OCR，再按 x 把文字归到对应栏目 —— 比每个元素单独开一次 OCR
        少跑很多趟，也不怕文字被检测器切成两段。
        """
        now = time.time()
        if not force and self._board_cache is not None and now - self._board_cache_time < ttl:
            return self._board_cache

        box = self.screen_box('LETTER_BOARD')
        self.draw_boxes(box.name, box, 'blue')
        results = self.ocr(box=box, match=None)

        data = {"on_board": False, "counts": [None, None, None],
                "drive_away": [None, None, None], "tasks": [[], [], []],
                "task_boxes": [[], [], []]}
        opened = 0
        headers = 0
        for item in results:
            index = self.column_index(item.x)
            if index is None:
                continue
            name = item.name.strip()
            if '当前开放' in name:
                opened += 1
                continue
            if name in COLUMN_NAMES:
                headers += 1
                continue
            count_match = COUNT_RE.search(name)
            if count_match:
                data["counts"][index] = int(count_match.group(1))
                continue
            # 只认「驱离」：界面上还有个形近的「驱逐」，是另一种任务，所以别按「驱」前缀匹配
            if '驱离' in name and data["drive_away"][index] is None:
                data["drive_away"][index] = item
            if not LEVEL_RE.match(name):
                data["tasks"][index].append(name)
                data["task_boxes"][index].append(item)

        # 「当前开放」每栏一行、「角色/武器/魔之楔」每栏一个标题：两个信号都只在列表上出现，
        # 各放宽到 2 是为了容 OCR 漏一两个，同时避开密函奖励界面（那里也有「持有数」，
        # 但没有这两个词，所以不会被误判成列表）。图2 里的栏目名在 y757，不在列表框内。
        data["on_board"] = opened >= 2 or headers >= 2
        if data["on_board"]:
            # 动态权重 / 整点判断用：最近一次列表上读到的三栏持有数
            self._last_board_counts = list(data["counts"])
        self._board_cache = data
        self._board_cache_time = now
        return data

    @staticmethod
    def column_index(x):
        """文字左边缘 x 落在哪个栏目区间里；不在任何一栏就返回 None。"""
        for index, (left, right) in enumerate(LETTER_BOARD_COLUMN_X):
            if left <= x < right:
                return index
        return None

    def find_any_board_task(self):
        """空窗期保活用：随便挑一个列表上的任务文字框（点它才会进图2）。"""
        data = self.scan_letter_board(force=True)
        if not data["on_board"]:
            return None
        for boxes in data["task_boxes"]:
            if boxes:
                return boxes[0]
        return None

    def keepalive_click_around(self):
        """空窗期保活：点进任意一个委托、再按 ESC 退出来。

        云游戏是按"长时间未操作"断会话的（实拍会弹「连接中断：由于您长时间未操作，
        连接已断开」），框架那套鼠标抖动是两三像素的相对位移，平台不认；所以每隔
        配置「空窗保活间隔(分钟)」那么久真点两下：点进图2、ESC 回列表。
        退不出来也没关系，主循环里的 _picked_drive_away 判断会拦住"顺手开打"。
        """
        self._next_keepalive = time.time() + self.keepalive_interval_seconds()
        target = self.find_any_board_task()
        if target is None:
            return
        self.log_info("空窗期保活：点进一个委托再退出来")
        self._click_detected(target, name="keepalive_task", after_sleep=0.8)
        # 不管点进去成没成，都按一下 ESC 收尾：进去了就返回列表，没点动也无害
        self.wait_until(self.find_start_interface, time_out=5, raise_if_not_found=False)
        if self.is_letter_board(force=True):
            return
        if not self.press_esc_back_to_board(time_out=8):
            self.log_info("保活后没能直接回到列表")

    def pick_drive_away(self):
        """按栏目权重挑栏、同一栏里再按模式优先级挑一个任务点进去，成功返回 True。

        跨栏永远以栏目权重为准（动态权重：持有数多的先打；自定义权重：按「栏目权重」
        顺序；两栏持有数一致时先按该栏能打的最高优先级模式 扼守>探险>驱离 排）。
        不因为别的栏有扼守/探险就跳过持有数更多的驱离栏 —— 小时刷新不一定每次都刷出
        能打的副本，魔之楔还剩几百张时就算只开驱离也要先把动态权重最高的栏打掉。
        同一栏里同时开放多种可打委托时，按模式优先级（默认全天 扼守 > 探险 > 驱离；
        实测驱离每轮加载多约 11 秒，排最后）挑。挑中之后这一把就按它的类型跑对应
        逻辑（驱离只放技能；探险 / 扼守 判图 + 走位）。只挑「栏目选择」勾上的栏。
        """
        data = self.scan_letter_board(force=True)
        if not data["on_board"]:
            return False

        columns = self.selected_columns()
        if not columns:
            self.log_onetime_info("「栏目选择」一栏都没勾，先不打密函本")
            return False

        slot_key, priority, time_text, simulated = self.current_priority_slot()
        self.log_priority_slot(slot_key, priority, time_text, simulated)
        counts = data["counts"]
        self.log_column_weights(counts)
        rotation = self.get_mihan_rotation()
        # 没勾上的那栏直接不碰（「栏目选择」多选，默认三栏全勾）
        weight_order = [index for index in self.weighted_columns(counts)
                        if COLUMN_NAMES[index] in columns]

        def column_target(index, allowed_modes):
            for mode_candidate in allowed_modes:
                target, name = self.column_task(data, index, mode_candidate, rotation)
                if target is not None:
                    return target, name, mode_candidate
            return None, None, None

        candidates = []
        for position, index in enumerate(weight_order):
            target, name, mode = column_target(index, priority)
            if target is None:
                continue
            # 栏目权重优先；持有数一致（权重相同）时按模式 扼守>探险>驱离，再按栏序
            candidates.append((
                (-self.column_weight_value(index, counts),
                 priority.index(mode), position),
                (index, target, name, mode),
            ))
        candidates.sort(key=lambda item: item[0])
        for _sort_key, (index, target, name, mode) in candidates:
            column = COLUMN_NAMES[index]
            count = counts[index]
            if count is None:
                self.log_onetime_info(f"[{column}] 有「{name}」但持有数没认出来，跳过这一栏")
                continue
            if count <= 0:
                # 空窗期每十来秒就会重新挑一次，这条要去重，否则把日志刷满
                self.log_onetime_info(f"[{column}] 持有数 {count}，没有密函可开")
                continue
            self.log_info(f"[{column}] 持有数 {count}，有「{name}」，"
                          f"这一栏打 {count} 轮（打完就撤离回列表）；"
                          f"当前优先级 {self.format_priority(priority)}（{time_text}）")
            # 点完就离开列表：缓存作废，避免下一圈还当成"在列表上"再点一次
            self._board_cache = None
            self._entered_mission = False
            self._picked_drive_away = True
            self._dungeon_mode = mode
            self._picked_column_index = index
            # 记下挑中时的时段：自定义时段表跨边界时处理完当前一波回列表重挑
            self._picked_slot_key = slot_key
            self._leave_on_slot_switch = False
            # 每轮耗时从下一局重新起算（累计统计仍保留）：
            # 驱离按「上一次结算 -> 这一次结算」算一把（含加载），第一把从挑中任务起算；
            # 探险/扼守每局进本时（handle_mission_start）再重新起算。
            self._round_clock = time.time() if mode == MODE_DRIVE else None
            # 记下这一栏的密函数量：每打一轮消耗一张，持有数不够配置轮次时按持有数收工
            self._entry_letter_count = count
            # 探险/扼守：每进一把都从 0 开始数轮次、下一局要重新走位
            self._walked_this_mission = False
            # 这一栏的持有数就是上限：打满就撤离回列表（回到列表会重新读最新的持有数）
            self._entry_rounds_done = 0
            self._auto_rounds_off_confirmed = False
            self._next_auto_rounds_check = 0
            self._letter_exhausted_since = 0
            self._pre_hour_reset_hour = None
            self.current_round = 0
            # 信息栏「当前轮次」也一起归零：不然撤离回列表后它还挂着上一栏的旧值，
            # 要等下一波 get_round_info 才会更新。
            self.info_set("当前轮次", 0)
            self._round_counted = False
            self._round_result_counted = False
            self._leaving_mission = False
            # 轮次计数归零之后再刷「轮次计算」（顺序反了会带上上一栏的旧轮次）
            self.update_rounds_info()
            self._next_refresh_check = None
            self._click_detected(target, name="letter_board_task", after_sleep=0.5)
            # 等界面真的切到图2 再回主循环：列表淡出/图2 淡入那一两秒里 OCR 还会认到列表，
            # 不等的话下一圈会以为"还在列表上"又点一次。
            self.wait_until(self.find_start_interface, time_out=5, raise_if_not_found=False)
            # 图2 上先关「自动轮次」（开着会干扰轮次计算）；没确认到就交给主循环再查
            self._auto_rounds_off_confirmed = self.ensure_auto_rounds_off()
            if not self._auto_rounds_off_confirmed:
                self._next_auto_rounds_check = time.time() + 15
            return True
        return False

    # ---- 图2 的「自动轮次」开关 ----
    def refresh_auto_rounds_frame(self):
        """取一帧新画面；拿旧帧判断开关状态会把已经关掉的开关又点开。"""
        try:
            self.next_frame()
        except Exception as e:
            self.log_info(f"取新帧失败（{e}），继续用当前帧")

    def find_auto_rounds(self):
        """图2 的「自动轮次」：返回 (是不是开着, 标题框)。

        两个信号一起用：开着时标题下面多一行「轮次x/99」；而且整块内容上移约 95px，
        所以「标题落在搜索框上半部分」也算开着（收紧的 STATE 框偶尔读不出来时兜底）。
        """
        label_box = self.screen_box('LETTER_AUTO_ROUNDS_LABEL')
        self.draw_boxes('letter_auto_rounds_label', label_box, 'blue')
        label = self.ocr(box=label_box, match=AUTO_ROUNDS_LABEL_RE)
        lb = label[0] if label else None
        state_box = self.screen_box('LETTER_AUTO_ROUNDS_STATE')
        self.draw_boxes('letter_auto_rounds_state', state_box, 'blue')
        if self.ocr(box=state_box, match=AUTO_ROUNDS_RE):
            return True, lb
        # 用 0.42 而不是 0.5：OCR 框有 jitter，卡在正中间时会把"关着"误判成"开着"，
        # 下一次点击反而把开关打开。
        if lb is not None and (lb.y - label_box.y) < label_box.height * 0.42:
            return True, lb
        return False, lb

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

    def column_task(self, data, index, mode, rotation=None):
        """某栏里某一种委托的 (Box, 名字)；没有就 (None, None)。

        先按列表 OCR 原文认（当前行为）。OCR 认糊/认错字时，用外部密函轮换数据
        （dna-builder 当前小时开放的名单）在该栏的候选名里纠偏；但 OCR 读出来的
        若是另一个已知任务名（如「驱逐」），绝不硬改认成「驱离」。
        """
        if mode == MODE_DRIVE:
            box = data["drive_away"][index]
            if box is not None:
                return box, MODE_DRIVE
        else:
            for task_name, task_box in zip(data["tasks"][index], data["task_boxes"][index]):
                if mode_of_task_name(task_name) == mode:
                    return task_box, task_name
        expected = self.rotation_expected_names(rotation, index)
        if not expected:
            return None, None
        for task_name, task_box in zip(data["tasks"][index], data["task_boxes"][index]):
            matched = match_ocr_mission(task_name, expected)
            if matched is not None and mission_mode(matched) == mode:
                return task_box, matched
        return None, None

    # ---- 栏目权重（角色 / 武器 / 魔之楔 三栏之间先打哪栏） ----
    def custom_column_order(self):
        """「栏目权重」解析成栏目名列表；没写的栏按默认顺序补在后面。"""
        text = str(self.config.get("栏目权重", DEFAULT_COLUMN_WEIGHT_ORDER) or "")
        order = []
        for part in COLUMN_ORDER_SPLIT_RE.split(text):
            name = part.strip()
            if name in COLUMN_NAMES and name not in order:
                order.append(name)
        if not order:
            order = list(COLUMN_NAMES)
        for name in COLUMN_NAMES:
            if name not in order:
                order.append(name)
        return order

    def column_order_for_pick(self, counts):
        """按权重模式给三栏排序，返回栏目下标列表（先打在前）。"""
        mode = self.config.get("权重模式", WEIGHT_MODE_DYNAMIC)
        if mode == WEIGHT_MODE_CUSTOM:
            return [COLUMN_NAMES.index(name) for name in self.custom_column_order()]

        def sort_key(index):
            count = counts[index] if counts and index < len(counts) else None
            # 持有数读不到时按最少算，别让它排在认真读到数字的栏前面
            value = count if isinstance(count, (int, float)) else -1
            return (-value, index)

        return sorted(range(len(COLUMN_NAMES)), key=sort_key)

    def weighted_columns(self, counts):
        return self.column_order_for_pick(counts)

    def column_weight_value(self, index, counts):
        """单栏权重数值（越大越优先）：动态=持有数，自定义=顺序越高数值越大。"""
        mode = self.config.get("权重模式", WEIGHT_MODE_DYNAMIC)
        if mode == WEIGHT_MODE_CUSTOM:
            order = self.custom_column_order()
            name = COLUMN_NAMES[index]
            return len(order) - order.index(name) if name in order else 0
        count = counts[index] if counts and index < len(counts) else None
        return count if isinstance(count, (int, float)) else -1

    @staticmethod
    def format_column_weights_text(order, counts):
        parts = []
        for index in order:
            count = counts[index] if counts and index < len(counts) else None
            parts.append(COLUMN_NAMES[index] if count is None
                         else "%s(%s)" % (COLUMN_NAMES[index], count))
        return ">".join(parts)

    def log_column_weights(self, counts):
        """在密函选择界面（列表）按权重重排栏目并刷新显示。

        这里会把排序结果锁进 `_weight_order_locked`；运行中只实时扣减持有数并刷新
        数字显示（refresh_live_column_weights），不按扣减后的数值重新排权重，避免
        打完一把权重就反转、在两个栏之间来回退本切换。
        """
        order = self.weighted_columns(counts)
        self._weight_order_locked = tuple(order)
        text = self.format_column_weights_text(order, counts)
        mode = self.config.get("权重模式", WEIGHT_MODE_DYNAMIC)
        signature = (mode, text)
        if signature == self._last_weight_logged:
            self._last_weight_info_text = text
            return
        self._last_weight_logged = signature
        self._last_weight_info_text = text
        self.log_info("栏目权重（%s）-> %s" % (mode, text))
        self.info_set("栏目权重", text)

    def estimated_column_counts(self):
        """实时扣减后的三栏剩余持有数：最近一次列表读到的值，当前栏减去已打轮次。

        只用于实时显示/状态；权重排序只在密函选择界面用列表读数重排。
        """
        counts = list(self._last_board_counts) if self._last_board_counts else [None] * len(COLUMN_NAMES)
        index = self._picked_column_index
        if index is not None and 0 <= index < len(counts):
            base = counts[index]
            if base is None and self._entry_letter_count is not None:
                base = int(self._entry_letter_count)
            if isinstance(base, (int, float)):
                done = max(0, int(self._entry_rounds_done or 0) + int(self.current_round or 0))
                counts[index] = max(0, int(base) - done)
        return counts

    def refresh_live_column_weights(self):
        """运行中实时扣减当前栏持有数并刷新「栏目权重」显示，顺序保持选择时锁定的。"""
        order = self._weight_order_locked
        if not order or not self._last_board_counts:
            return
        text = self.format_column_weights_text(order, self.estimated_column_counts())
        if text == self._last_weight_info_text:
            return
        self._last_weight_info_text = text
        self.info_set("栏目权重", text)

    # ---- 外部密函轮换数据（dna-builder 公开接口，每小时整点更新） ----
    def mihan_rotation_enabled(self):
        return bool(self.config.get("使用密函轮换数据", True))

    def get_mihan_rotation(self):
        """当前小时的密函轮换数据；关掉/没取到/过期都返回 None（后台拉取不阻塞主循环）。"""
        if not self.mihan_rotation_enabled():
            return None
        if self._mihan_rotation_source is None:
            self._mihan_rotation_source = MihanRotationSource()
        rotation = self._mihan_rotation_source.poll()
        if rotation:
            self._last_rotation_error = None
            self.log_mihan_rotation(rotation)
        else:
            error = getattr(self._mihan_rotation_source, "last_error", None)
            if error and error != self._last_rotation_error:
                now = time.time()
                if now - self._last_rotation_error_at >= ROTATION_ERROR_LOG_INTERVAL_SECONDS:
                    self._last_rotation_error_at = now
                    self.log_info(f"密函轮换数据暂时取不到（{error}），照常只用列表 OCR")
            self._last_rotation_error = error
        return rotation

    def log_mihan_rotation(self, rotation):
        signature = (rotation.get("id"), rotation.get("created_at_ms"))
        if signature == self._last_rotation_signature:
            return
        self._last_rotation_signature = signature
        created_ms = float(rotation.get("created_at_ms") or 0)
        stamp = time.strftime("%H:%M", time.localtime(created_ms / 1000.0))
        self.log_info("外部密函轮换（%s）-> %s" % (stamp, format_rotation_columns(rotation)))
        self.info_set("外部密函", format_rotation_columns(rotation, short=True))

    @staticmethod
    def rotation_expected_names(rotation, index):
        if not rotation:
            return None
        columns = rotation.get("columns") or ()
        if 0 <= index < len(columns):
            return columns[index] or None
        return None

    def check_mihan_rotation_switch(self):
        """整点轮换数据到了之后：最高权重栏本小时有驱离/探险/扼守，就整点撤离换栏。

        只在正在打别的栏时触发（已经在打最高权重栏就不用动）；触发后走现有的
        _leave_on_slot_switch 流程，处理完当前这一波/这一局回列表按权重重新挑。
        进了探险/扼守就尽可能打完这一栏，不中途按整点撤离；等退本回列表再重新选。
        权重用上次在密函选择界面读到的持有数（不按运行中实时扣减后的数值重新排权重，
        避免来回切栏）。每份小时数据只判断一次。
        """
        rotation = self.get_mihan_rotation()
        if not rotation:
            return False
        hour_start = rotation_hour_start_ms(rotation.get("created_at_ms"))
        if hour_start == self._rotation_hour_handled:
            return False
        self._rotation_hour_handled = hour_start
        if not self._picked_drive_away or self._picked_column_index is None:
            return False
        if self.is_walk_mode():
            self.log_info("整点轮换：当前在打探险/扼守，继续尽可能打完这一栏，退本回列表再按权重选")
            return False
        counts = list(self._last_board_counts) if self._last_board_counts else [None] * len(COLUMN_NAMES)
        selected = self.selected_columns()
        top_index = None
        for index in self.weighted_columns(counts):
            if COLUMN_NAMES[index] not in selected:
                continue
            count = counts[index] if counts and index < len(counts) else None
            if count is not None and count <= 0:
                continue
            top_index = index
            break
        if top_index is None or top_index == self._picked_column_index:
            return False
        names = self.rotation_expected_names(rotation, top_index) or ()
        supported = [name for name in names if mission_mode(name) in TASK_MODES]
        if not supported:
            self.log_info("整点轮换：最高权重栏「%s」本小时没有驱离/探险/扼守（%s），继续当前栏"
                          % (COLUMN_NAMES[top_index], "、".join(names) or "无"))
            return False
        self._leave_on_slot_switch = True
        self.log_info("整点轮换：最高权重栏「%s」本小时有可打的 %s，处理完当前这一波/这一局后回列表改打它"
                      % (COLUMN_NAMES[top_index], "、".join(supported)))
        return True

    # ---- 时段优先级：整点刷新，每小时一个循环，按小时内的分钟区间切换 ----
    def schedule_clock(self):
        """时段判断用的时钟：返回 (localtime, 是否模拟)。

        simulated_time 留空 = 系统实时时间；填了 HH:MM 就把时钟平移到那个时刻并照常往前走
        （跨过时段边界会自然切到下一段），方便不等到整点/40 分就能验证切换逻辑。
        """
        real = time.time()
        sim_text = str(self.simulated_time or "").strip()
        if sim_text:
            offset = self._sim_time_offset(sim_text, real)
            if offset is not None:
                return time.localtime(real + offset), True
        return time.localtime(real), False

    def pre_hour_reset_lead_minutes(self):
        """「整点前退本重进(分钟)」配置值，限制在 0~30；0 表示关闭。"""
        try:
            lead = float(self.config.get("整点前退本重进(分钟)", PRE_HOUR_RESET_LEAD_MINUTES_DEFAULT))
        except (TypeError, ValueError):
            lead = PRE_HOUR_RESET_LEAD_MINUTES_DEFAULT
        return max(0.0, min(float(PRE_HOUR_RESET_LEAD_MINUTES_MAX), lead))

    def current_hour_key(self):
        tm, _ = self.schedule_clock()
        return time.strftime("%Y%m%d%H", tm)

    def pre_hour_reset_window_left(self):
        """在整点前 lead 分钟窗口内返回距整点的秒数，否则 None。"""
        lead = self.pre_hour_reset_lead_minutes()
        if lead <= 0:
            return None
        tm, _ = self.schedule_clock()
        left = 3600 - (tm.tm_min * 60 + tm.tm_sec)
        if left < PRE_HOUR_RESET_MIN_LEFT_SECONDS or left > lead * 60:
            return None
        return left

    def should_pre_hour_reset(self):
        """临近整点且正在打探险/扼守、当前密函本小时仍开放同模式：提前退本重进重置轮次。

        只有本小时开放名单里还认得出同模式任务才做（用 dna-builder 轮换数据判断）——
        否则「再次进行」会像 10:25/11:14 那样选不到密函、直接报「任务无法继续」。
        """
        if not self.is_walk_mode():
            return False
        if self.pre_hour_reset_window_left() is None:
            return False
        if self.current_hour_key() == self._pre_hour_reset_hour:
            return False
        if self._picked_column_index is None:
            return False
        rotation = self.get_mihan_rotation()
        names = self.rotation_expected_names(rotation, self._picked_column_index) or ()
        if not any(mission_mode(name) == self.current_task_mode() for name in names):
            return False
        return True

    def _sim_time_offset(self, sim_text, real):
        """模拟时钟 HH:MM 相对系统时钟的秒数偏移（同一个值只锚定一次，之后跟着走）。"""
        if self._sim_clock_cache is not None and self._sim_clock_cache[0] == sim_text:
            return self._sim_clock_cache[1]
        offset = None
        match = SIM_TIME_RE.match(sim_text)
        if match:
            hour, minute = int(match.group(1)), int(match.group(2))
            if 0 <= hour < 24 and 0 <= minute < 60:
                real_tm = time.localtime(real)
                real_tod = real_tm.tm_hour * 3600 + real_tm.tm_min * 60 + real_tm.tm_sec
                offset = (hour * 3600 + minute * 60) - real_tod
        if offset is None:
            self.log_onetime_info(f"模拟时间格式不对（{sim_text}），改用系统实时时间")
        self._sim_clock_cache = (sim_text, offset)
        return offset

    def priority_schedule_rules(self):
        """解析 priority_schedule 时段表，返回 [(起始分钟, 结束分钟, (模式, ...)), ...]。"""
        text = str(self.priority_schedule or "")
        if self._schedule_cache is not None and self._schedule_cache[0] == text:
            return self._schedule_cache[1]
        rules = []
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            match = PRIORITY_RULE_RE.match(line)
            if not match:
                self.log_onetime_info(f"时段优先级这一行看不懂，已忽略：{line}")
                continue
            start, end = int(match.group(1)), int(match.group(2))
            if not (0 <= start < end <= 60):
                self.log_onetime_info(f"时段优先级分钟区间要 0 <= 起 < 止 <= 60，已忽略：{line}")
                continue
            picked = []
            for mode in PRIORITY_SPLIT_RE.split(match.group(3)):
                mode = mode.strip()
                if mode in TASK_MODES and mode not in picked:
                    picked.append(mode)
            if not picked:
                self.log_onetime_info(f"时段优先级没认出任何委托类型（驱离/探险/扼守），已忽略：{line}")
                continue
            # 没写全的委托按兜底顺序补在后面，保证三种委托都排得进优先级
            for mode in TASK_MODES:
                if mode not in picked:
                    picked.append(mode)
            rules.append((start, end, tuple(picked)))
        self._schedule_cache = (text, rules)
        return rules

    def current_priority_slot(self):
        """按当前时间算优先级，返回 (slot_key, priority, time_text, simulated)。

        slot_key = 命中的 (起始分钟, 结束分钟)；没命中任何时段时为 None（用 TASK_MODES 兜底）。
        """
        tm, simulated = self.schedule_clock()
        minute = tm.tm_min + tm.tm_sec / 60.0
        time_text = time.strftime("%H:%M:%S", tm)
        for start, end, priority in self.priority_schedule_rules():
            if start <= minute < end:
                return (start, end), priority, time_text, simulated
        return None, TASK_MODES, time_text, simulated

    def current_priority(self):
        return self.current_priority_slot()[1]

    @staticmethod
    def format_priority(priority):
        return ">".join(priority)

    def describe_slot(self, slot_key, priority, time_text, simulated):
        tag = "模拟时间" if simulated else "系统时间"
        span = f"时段 {slot_key[0]}-{slot_key[1]} 分" if slot_key else "没命中时段，用默认优先级"
        return f"{tag} {time_text}，{span}，优先级 {self.format_priority(priority)}"

    def log_priority_slot(self, slot_key, priority, time_text, simulated):
        """时段签名变了才打日志/刷信息栏（主循环每 0.1 秒都会调，别刷屏）。"""
        signature = (slot_key, priority)
        if signature == self._last_slot_logged:
            return
        self._last_slot_logged = signature
        self.log_info("当前时段优先级 -> " + self.describe_slot(slot_key, priority, time_text, simulated))
        self.info_set("当前优先级", self.format_priority(priority))

    def check_slot_change(self):
        """运行中检查时段是否切换了（整点循环里的分钟区间边界，如 13:40）。

        返回 True = 时段变了：这一栏是按旧优先级挑的，该处理完当前这一波/这一局回列表
        按新优先级重挑。第一次调用（还没从列表挑过任务）只记下当前时段，不算切换。
        """
        slot_key, priority, time_text, simulated = self.current_priority_slot()
        self.log_priority_slot(slot_key, priority, time_text, simulated)
        if self._picked_slot_key is _SLOT_UNSET:
            self._picked_slot_key = slot_key
            return False
        if slot_key == self._picked_slot_key:
            return False
        self._picked_slot_key = slot_key
        if self.is_walk_mode():
            # 进了探险/扼守就尽可能打完这一栏（打满持有数/密函开完），不在半分/整点
            # 中途撤离换栏；等退本回列表再按当前时段和权重重新选。
            self.log_info("时段优先级已切换 -> %s；当前是探险/扼守，继续打完这一栏，"
                          "退本回列表再按新优先级挑"
                          % self.describe_slot(slot_key, priority, time_text, simulated))
            return False
        self._leave_on_slot_switch = True
        self.log_info("时段优先级已切换 -> %s，处理完当前这一局后回列表重新选择"
                      % self.describe_slot(slot_key, priority, time_text, simulated))
        return True

    def current_task_mode(self):
        """这一把挑中的是哪种委托（驱离/探险/扼守）；还没挑过就按驱离算。"""
        return self._dungeon_mode if self._dungeon_mode in TASK_MODES else MODE_DRIVE

    def is_walk_mode(self):
        """这一把要不要判图 + 走位（探险 / 扼守 要，驱离不要）。"""
        return self.current_task_mode() in WALK_MODES

    def rounds_for_mode(self, mode):
        """该模式「进一次本打多少轮」；配置读不到就回落到默认 20，最大 98。"""
        key = ROUND_CONFIG_KEYS.get(mode, "探险轮次")
        try:
            rounds = int(self.config.get(key, DEFAULT_ROUNDS))
        except (TypeError, ValueError):
            return DEFAULT_ROUNDS
        if rounds < 0:
            return DEFAULT_ROUNDS
        return min(rounds, MAX_ROUNDS)

    def selected_columns(self):
        """「栏目选择」勾了哪几栏，按 角色/武器/魔之楔 的顺序返回。

        配置缺失（老的存档里没这个键）按三栏全勾算；返回空列表 = 一个都没勾，
        交给「等待刷新」那套等下次刷新。
        """
        selection = self.config.get("栏目选择", COLUMN_NAMES)
        if selection is None:
            return list(COLUMN_NAMES)
        return [column for column in COLUMN_NAMES if column in selection]

    def handle_no_drive_away(self):
        """三栏都没有可打的任务：等到"刷新倒计时 + 1 分钟"再扫一遍。

        等待是分段的（每段 NO_DRIVE_AWAY_POLL_SECONDS 秒就返回主循环重扫一次列表）：
        列表上一出现能打的任务马上就能接上，停任务也能立刻响应；而且等待期间任务照常在
        取帧/发输入（框架的"鼠标抖动"线程在 sleep 里也照跑）。

        光靠抖动不够：云游戏是按"长时间未操作"断会话的，所以每隔「空窗保活间隔(分钟)」
        再点进一个委托、ESC 退出来一次（见 keepalive_click_around）。
        """
        if not self.config.get("等待刷新", True):
            self.log_info_notify("委托密函列表里没有可打的委托，任务结束")
            self.soundBeep()
            raise TaskDisabledException
        rotation = self.get_mihan_rotation()
        now = time.time()
        if self._next_refresh_check is None or now >= self._next_refresh_check:
            data = self.scan_letter_board(force=True)
            detail = "  ".join("%s: 持有数=%s 任务=%s" % (column, data["counts"][index], data["tasks"][index])
                               for index, column in enumerate(COLUMN_NAMES))
            self.log_info("三栏现状 -> " + detail)
            seconds = self.read_refresh_countdown()
            if not seconds and rotation:
                # 列表倒计时没读出来时，用外部数据的小时边界兜底推算下次整点刷新
                remaining = rotation_remaining_seconds(rotation, now)
                if remaining:
                    seconds = max(1, int(remaining))
            wait = seconds + REFRESH_TOLERANCE_SECONDS if seconds else REFRESH_WAIT_FALLBACK_SECONDS
            self._next_refresh_check = now + wait
            self._next_keepalive = now + self.keepalive_interval_seconds()
            if rotation:
                playable = rotation_playable_entries(rotation, self.selected_columns())
                if playable:
                    self.log_info("外部密函数据里有可打的委托（%s），但列表上没认出来或持有数为 0，照常等刷新"
                                  % "、".join("%s/%s" % item for item in playable))
                else:
                    self.log_info("外部密函数据也显示本小时勾选的栏里没有驱离/探险/扼守，等刷新")
            self.log_info_notify(f"暂时没有可打的委托（驱离/探险/扼守），{int(wait)} 秒后（刷新后 1 分钟）再扫一遍")
            self.soundBeep()
        self.sleep(NO_DRIVE_AWAY_POLL_SECONDS)
        # 空窗期别让会话凉着：定期点进一个委托再退出来
        if time.time() >= self._next_keepalive:
            self.keepalive_click_around()

    def read_refresh_countdown(self):
        """读图1 右下角「xx分xx秒刷新密函委托」的倒计时，返回秒数；读不到返回 None。"""
        box = self.screen_box('LETTER_REFRESH')
        self.draw_boxes(box.name, box, 'blue')
        found = self.ocr(box=box, match=REFRESH_RE)
        if not found:
            return None
        match = REFRESH_RE.search(found[0].name)
        if not match:
            return None
        return int(match.group(1)) * 60 + int(match.group(2))
