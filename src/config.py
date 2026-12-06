import os

import numpy as np
from ok import ConfigOption, Icon
from src.process_feature import process_feature

version = "dev"
# 不需要修改version, Github Action打包会自动修改

key_config_option = ConfigOption(
    "Game Hotkey Config",
    {  # 全局配置示例
        "Interact Key": "f",
        "Combat Key": "e",
        "Ultimate Key": "q",
        "Geniemon Key": "z",
        "Dodge Key": "lshift",
        "HelixLeap Key": "4",
        "Normal Attack Key": "鼠标左键",  # 普攻，默认鼠标左键
        "Shoot Key": "鼠标右键",          # 射击，默认鼠标右键
        "Lock Key": "鼠标中键",           # 锁定目标，默认鼠标中键
    },
    description="In Game Hotkey for Skills",
    config_type={"Interact Key": {"type": "drop_down", "options": ["f", "e"]}},
    show_at_tab=True,
    icon=Icon.GAME,
)

sensitivity_config_option = ConfigOption(
    "Game Sensitivity Config",
    {  # 全局配置示例
        "Game Sensitivity Switch": False,
        "X-axis sensitivity": 1.0,
        "Y-axis sensitivity": 1.0,
        "Aim X-axis sensitivity": 1.0,
        "Aim Y-axis sensitivity": 1.0,
    },
    description="Game Sensitivity Description",
    show_at_tab=True,
    icon=Icon.APPLICATION,
)

afk_config_option = ConfigOption(
    "挂机设置",
    {  # 全局配置示例
        "提示音": True,
        "提示音次数": 2,
        "弹出通知": True,
        "防止鼠标干扰": True,
        "鼠标抖动": True,
        "鼠标抖动锁定在窗口范围": True,
    },
    description="挂机相关设置",
    config_description={
        "提示音": "在需要时发出声音提醒",
        "提示音次数": "单次提示响几次",
        "弹出通知": "是否弹出windows通知",
        "防止鼠标干扰": "启动任务时和特定场景下会将鼠标移动到安全位置",
        "鼠标抖动": "建议启用",
        "鼠标抖动锁定在窗口范围": "建议启用, 鼠标抖动时如果不在窗口范围则设置到窗口范围内",
    },
)

monthly_card_config_option = ConfigOption(
    "Monthly Card Config",
    {"Check Monthly Card": False, "Monthly Card Time": 5},
    description="Turn on to avoid interruption by monthly card when executing tasks",
    config_description={
        "Check Monthly Card": "Check for monthly card to avoid interruption of tasks",
        "Monthly Card Time": "Your computer's local time when the monthly card will popup, hour in (1-24)",
    },
)


def make_bottom_right_black(frame):  # 可选. 某些游戏截图时遮挡UID使用
    """
    Changes a portion of the frame's pixels at the bottom middle to black.

    Args:
        frame: The input frame (NumPy array) from OpenCV.

    Returns:
        The modified frame with the bottom-right corner blackened.  Returns the original frame
        if there's an error (e.g., invalid frame).
    """
    try:
        height, width = frame.shape[:2]  # Get height and width

        # Calculate the size of the black rectangle
        black_width = int(0.13 * width)
        black_height = int(0.025 * height)

        # Calculate the starting coordinates of the rectangle
        start_x = width // 2 - black_width // 2
        end_x = start_x + black_width
        start_y = height - black_height

        # Create a black rectangle (NumPy array of zeros)
        black_rect = np.zeros(
            (black_height, black_width, frame.shape[2]), dtype=frame.dtype
        )  # Ensure same dtype

        # Replace the bottom-middle portion of the frame with the black rectangle
        frame[start_y:height, start_x:end_x] = black_rect

        return frame
    except Exception as e:
        print(f"Error processing frame: {e}")
        return frame


config = {
    "custom_tasks": True,  # enable creating and editing custom tasks
    "debug": False,  # Optional, default: False
    "use_gui": True,  # 目前只支持True
    "gui": {"type": "qt"},
    "game_name": "二重螺旋",
    "config_folder": "configs",  # 最好不要修改
    "global_configs": [
        key_config_option,
        sensitivity_config_option,
        afk_config_option,
        monthly_card_config_option,
    ],
    "screenshot_processor": make_bottom_right_black,  # 在截图的时候对frame进行修改, 可选
    "gui_icon": "icons/icon.png",  # 窗口图标, 最好不需要修改文件名
    "wait_until_before_delay": 0,
    "wait_until_check_delay": 0,
    "wait_until_settle_time": 0,  # 调用 wait_until时候, 在第一次满足条件的时候, 会等待再次检测, 以避免某些滑动动画没到预定位置就在动画路径中被检测到
    "ocr": {  # 可选, 使用的OCR库
        "lib": "onnxocr",
        "params": {
            "use_openvino": True,
        },
    },
    "windows": {  # required  when supporting windows game
        "exe": ["EM-Win64-Shipping.exe"],
        "hwnd_class": "UnrealWindow",  # 增加重名检查准确度
        "interaction": "PostMessage",  # 支持大多数PC游戏后台点击
        "capture_method": [
            "WGC",
            "BitBlt_RenderFull",
        ],  # Windows版本支持的话, 优先使用WGC, 否则使用BitBlt_Full
        "check_hdr": False,  # 当用户开启AutoHDR时候提示用户, 但不禁止使用
        "force_no_hdr": False,  # True=当用户开启AutoHDR时候禁止使用
    },
    "browser": {
        "url": "https://dna.yingxiong.com/cloudgame/",
        # 云游戏窗口内容区尺寸（不是屏幕分辨率）。必须保持 16:9，
        # 且高度要留给 Edge 的标签栏/地址栏；1920x1080 屏幕用 1600x900 最稳。
        "resolution": (1600, 900),
        "nick": "云游戏(需要Win11并安装Edge)",
        # 云游戏自己会请求 pointer lock。假的 pointer lock 只会让页面以为锁上了，
        # 系统鼠标指针仍然可见，Alt/键盘焦点状态也会和真实浏览器对不上；
        # 这里关闭它，让页面走真实的 pointer lock。
        "fake_pointer_lock": False,
        # 云游戏在 pointer lock 期间会调用 navigator.keyboard.lock()，把 Alt+Tab /
        # Win / Ctrl 截给页面。这里假装锁成功，实际把键盘留给 Windows。
        "fake_keyboard_lock": True,
        # 幽灵模式：把云游戏窗口移到屏幕外，桌面上看不到，但 WGC 继续抓帧、
        # PostMessage 继续发按键。开启前先运行 tools/ghost_check.py 确认
        # “屏幕外”那一行能正常出帧；若显示冻结，说明该机器上 DWM 不合成
        # 屏幕外窗口，此时保持关闭即可。
        "ghost_mode": False,
    },
    "start_timeout": 120,  # default 60
    "window_size": {  # ok-script窗口大小
        "width": 1200,
        "height": 800,
        "min_width": 1200,
        "min_height": 800,
    },
    "supported_resolution": {
        "ratio": None,
        "min_size": None,
        "resize_to": None,
    },
    "links": {  # 关于里显示的链接, 可选
        "default": {
            "github": "https://github.com/YianBu/okdna_modified",
            "sponsor": "https://afdian.com/a/yianbu",
        }
    },
    "about": """
        <p style="color:red;">
        <strong>本软件是免费开源的。</strong> 如果你被收费，请立即退款。请访问 GitHub 下载最新的官方版本。<br>
        <strong>This software is free and open-source.</strong> If you were charged for it, please request a refund immediately. Visit GitHub to download the latest official version.
        </p>

        <p style="color:red;">
            <strong>本软件仅供个人使用，用于学习 Python 编程、计算机视觉、UI 自动化等。</strong> 请勿将其用于任何营利性或商业用途。<br>
            <strong>This software is for personal use only, intended for learning Python programming, computer vision, UI automation, and similar purposes.</strong> Do not use it for any commercial or profit-seeking activities.
        </p>

        <p style="color:red;">
            <strong>使用本软件可能会导致账号被封。</strong> 请在了解风险后再使用。<br>
            <strong>Using this software may result in account bans.</strong> Please proceed only if you fully understand the risks.
        </p>
    """,
    "screenshots_folder": "screenshots",  # 截图存放目录, 每次重新启动会清空目录
    "gui_title": "ok-dna-mod",  # Optional
    "log_file": "logs/ok-script.log",
    "error_log_file": "logs/ok-script_error.log",
    "task_category_icons": {
        "all": "grid",
        "onetime": "bolt",
        "trigger": "timer",
        "group:日常": "icons/groups/daily.svg",
        "group:活动": "icons/groups/activity.svg",
        "group:休闲": "icons/groups/leisure.svg",
        "group:小工具": "icons/groups/tools.svg",
        "group:任务设定": "gear",
        "group:测试": "bug",
    },
    "task_category_colors": {
        "all": {"light": "#526174", "dark": "#B5BECF"},
        "onetime": {"light": "#087C70", "dark": "#72D9CC"},
        "trigger": {"light": "#AC3652", "dark": "#F09AA8"},
        "group:任务设定": {"light": "#8C651A", "dark": "#E8C27C"},
        "group:小工具": {"light": "#1B6C8C", "dark": "#7FD3EA"},
        "group:测试": {"light": "#AC3652", "dark": "#F09AA8"},
    },
    "template_matching": {
        "coco_feature_json": os.path.join(
            "assets", "coco_annotations.json"
        ),  # coco格式标记, 需要png图片, 在debug模式运行后, 会对进行切图仅保留被标记部分以减少图片大小
        "default_horizontal_variance": 0.004,  # 默认x偏移, 查找不传box的时候, 会根据coco坐标, match偏移box内的
        "default_vertical_variance": 0.004,  # 默认y偏移
        "default_threshold": 0.8,  # 默认threshold
        "feature_processor": process_feature,
    },
    "template_tab": {
        # 默认是否生成标签枚举
        "generate_label_enum": True,
        # 默认标签枚举的相对路径
        "label_enum_relative_path": "src/Labels",
    },
    "version": version,  # 版本
    "my_app": [
        "src.globals",
        "Globals",
    ],  # 全局单例对象, 可以存放加载的模型, 使用og.my_app调用
    "tasks_page": ["src.gui.TaskPages", "MainTasksPage"],
    "custom_tabs": [
        ["src.gui.TaskPages", "TaskSettingsPage"],
        ["src.gui.TaskPages", "TestTasksPage"],
    ],
    "onetime_tasks": [  # tasks to execute
        # 全自动（日常）
        ["src.tasks.AutoExpulsion", "AutoExpulsion"],
        ["src.tasks.fullauto.Auto65ArtifactTask_Fast", "Auto65ArtifactTask_Fast"],
        ["src.tasks.fullauto.AutoExploration_Fast", "AutoExploration_Fast"],
        ["src.tasks.fullauto.AutoMediationTask_Fast", "AutoMediationTask_Fast"],
        ["src.tasks.AutoHedge", "AutoHedge"],
        # 全自动（活动）
        ["src.tasks.fullauto.AutoMijinTask", "AutoMijinTask"],
        ["src.tasks.fullauto.AutoDarkTask", "AutoDarkTask"],
        ["src.tasks.fullauto.AutoLetterOpenTask", "AutoLetterOpenTask"],
        ["src.tasks.fullauto.AutoTheatreTask", "AutoTheatreTask"],
        ["src.tasks.fullauto.AutoHuntMoonTask", "AutoHuntMoonTask"],
        ["src.tasks.fullauto.AutoEternalNightmareTask", "AutoEternalNightmareTask"],
        # 全自动（休闲）
        ["src.tasks.fullauto.AutoFishTask_Leisure", "AutoFishTask_Leisure"],
        ["src.tasks.fullauto.AutoFishTask", "AutoFishTask"],
        ["src.tasks.AutoSkill", "AutoSkill"],
        # 小工具
        ["src.tasks.fullauto.EquipmentFilterTask", "EquipmentFilterTask"],
        # 测试
        ["src.tasks.fullauto.CharacterRotationTestTask", "CharacterRotationTestTask"],
        ["src.tasks.fullauto.AutoRecordTask", "AutoRecordTask"],
        ["src.tasks.fullauto.AutoDungeonActionTestTask", "AutoDungeonActionTestTask"],
        ["src.tasks.fullauto.AutoActionLogicScriptTask", "AutoActionLogicScriptTask"],
        ["src.tasks.fullauto.AutoLeaveMissionTestTask", "AutoLeaveMissionTestTask"],
        ["src.tasks.fullauto.ImportTask", "ImportTask"],
        # 全局配置放在最后，打开任务页时默认选中第一个可运行任务
        ["src.tasks.config.CommissionConfig", "CommissionConfig"],
        ["src.tasks.config.CommissionSkillConfig", "CommissionSkillConfig"],
    ],
    "trigger_tasks": [],
    "scene": ["src.scene.DNAScene", "DNAScene"],
}
