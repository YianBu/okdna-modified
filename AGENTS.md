# AGENTS.md

给在本仓库工作的 AI 助手的规则。

## 绝不触碰上游（硬性）

- `origin` = `https://github.com/BnanZ0/ok-duet-night-abyss.git` 是上游。**永远不要** push 到
  `origin`、不要向上游开 PR、不要改上游的分支或远程配置。
- 所有提交只推 `mine` = `https://github.com/YianBu/okdna_modified.git` 的 `master`：
  `git push mine master`。本地 `master` 仍跟踪 `origin/master`，只为 `git pull` 拉上游更新；
  仓库已设 `remote.pushDefault = mine`，所以不带参数的 `git push` 也只会打到 `mine`。
- 本地 `origin` 另设了 `remote.origin.tagOpt = --no-tags`：`git pull/fetch` 只拉上游的提交，
  不会把上游那一百多个 tag（`v0.0.x`/`v1.0.x`/`v1.1.x`…`v1.6.x`）抓回本地。这是刻意设的
  **本地**配置（不改上游任何东西、也不影响推送 tag），不要删。
- 永远不要 `git push mine --tags`：`git pull` 之后本地会重新带回上游的 `v1.6.x` 等标签，
  全推上去会让 Launcher 把 `v1.6.5` 当成「新版本」推给用户。推发布 tag 要指名道姓，
  一次只推要发的那一个。

## Git 提交、版本与发布

- 提交信息只写「这个版本增加了、改了哪些内容」，一两句（一到三行）说清就行。不要把实现细节、
  排查过程、踩过的坑、设计取舍写进提交信息；那些留在与用户的对话里，需要留档就写进代码注释
  或本文件。
- 本仓库的版本号（`v1.x`）与上游完全独立，不要拿上游的 tag 做比较或参考。本仓库自己的发布
  序列到目前是 `v1.0.1`…`v1.4.0`（另有 CI 用的 `launcher-base-v1.0.1`，在远端，不是版本号）。
  本地 tag 已清理过，只剩本仓库自己的 `v1.x`；万一又看到上游 tag（换了机器、重新克隆等），
  别照它们编号，本地删掉即可。
- 版本号**逢 10 进 1**：`v1.0.9` 之后是 `v1.1.0`（不是 `v1.0.10`），`v1.1.9` 之后是 `v1.2.0`，
  以此类推。`v1.1.3` 这个号之前打过一次又被删掉了（`v1.1.2` 第一次的 CI 挂在「Run tests」
  步骤，Release 被跳过），后来作为新版本正式发出，现在已经在用。
- **「传云」的含义**：用户说「传云」（或「传云 git」「推送更新」）时，默认理解为「提交改动 ->
  本仓库版本号 +1 打 annotated tag -> 推送」：即 `git push mine master` 加
  `git push mine <下一个版本号>`（当前下一个是 `v1.4.1`），让 CI 出 release 给 Launcher 用户。
  推完把下一个版本号记住（再次「传云」时就再 +1）。**只推这一个 tag，绝不 `--tags`。**
- **说「传云」时这一版已经实测过、是稳定版**：用户说「传云」时，不要再去跑测试、也不要回头质疑改动，直接提交 + 打 annotated tag + 推送就行。
- 发布 = 打 `v*` tag 推到 `mine`：CI 按 tag 改写 `src/config.py` 的 version 并发布 release，
  Launcher 用户就是靠这个 tag 才拿得到更新的。
- 一次发布约 12 分钟，其中约 9 分钟是 PyAppify 最后 `makensis` 压缩 ~590MB 的离线 payload
  （Python 环境 + 依赖 + 源码快照）。这是已知且**已接受**的成本，不要再为了「省时间」把它改成
  只发 online 安装包、或省掉打包。
- `use_release` 复用已编译的 Launcher（action 用自己的 YianBu/pyappify-action fork：基于上游 v1.1.10 并恢复了 use_release；上游 v1.1.9 起删掉了这个输入，直接跟 @master 会重新编译 Rust、多 7~10 分钟；实测 v1.1.8 约 11.6 分钟/569MB，fork(v1.1.10) 约 16 分钟/551MB，多出的时间花在 64MB NSIS 字典上），依赖 `launcher-base-v1.0.1` 这个**已公开发布的预发布**
  release：action 是去下载它的资产，draft 的下载地址取不到（会 404）。改了 `icons/` 或
  `pyappify.yml` 之后这个 zip 就失效了，需要重新出一个包并更新里面的 tag。

## 文案与界面语言（i18n）

- 文案**只维护中文**：新增用户可见配置/文案时，往 `i18n/zh_CN/LC_MESSAGES/ok.po` 加 `msgid`
  就行（该文件 `msgstr` 惯例留空 = 回落到中文原文）；其它五种语言不用再动。
- **界面显示的是 `.mo` 不是 `.po`**：App 运行时读编译后的 `ok.mo`，只改 `ok.po`，界面上的英文
  msgid（如 `Normal Attack Key`）不会变中文。仓库没装 polib：用 `gettext.GNUTranslations` 读出
  `_catalog`，手写 `.mo` 二进制（struct）合并新条目，再读回逐条比对。改完记得把 `ok.mo` 一起
  同步到 ok-dna（见「部署到本地」）。

## 测试

- **不必**跑测试：用户明确说过「这些测试没有跑的必要」。CI 在打 tag 之后会逐个执行
  `tests/test_*.py` 兜底；`build.yml` 的「Run tests」已逐项检查 `$LASTEXITCODE`，任何一个
  测试失败都会终止、不打包也不发 Release（2026-12-25 修复了此前被吞掉的 4 个失败用例）。
  需要本地自查时命令是 `python -m unittest tests/test_ui_labels.py`、
  `tests/test_theatre_task.py`、`tests/test_heavy_attack.py`（`ok` 没装进环境时先设
  `PYTHONPATH=<仓库>\vendor`）。本地自查多个测试文件要**逐个跑**：
  一起跑会因共享 ok 运行时互相踩而误报。

## 看图片（直接看，看不清再 OCR）

- 助手**能直接看到图片**（视觉通道可用），用户发的截图正常按图聊就行，不要凭文件名或描述
  猜内容。只有图太小、太糊，或需要逐字的精确坐标时才走下面的 OCR。
- 命令：`python tools/ocr_image.py <图片路径> --out 结果.txt`，输出每行
  `x1,y1,x2,y2 <TAB> 置信度 <TAB> 文本`（坐标是图片像素）。
- 引擎是本机 Python（`C:\Users\67400\AppData\Local\Programs\Python\Python313`，也就是 ok
  源码版用的那个）里随 `ok` 装好的 PP-OCRv5（`onnxocr` 包，模型随包离线可用）。默认走
  `use_openvino=True` 的 OpenVINO 后端（和 ok 源码版一致）；`onnxruntime` 和 `rapidocr` 也已
  装好，可用 `--backend onnxruntime` 或改用 rapidocr 对照。
- 终端是 GBK，中文直接打印会乱码：加 `--out` 写成 UTF-8，再用 `Get-Content -Encoding UTF8`
  读回来。
- **沙箱里跑 OCR 报 `UnicodeDecodeError`（`ov.Core().set_property('CPU', {'CACHE_DIR'...})`
  那一行）是 Codex 沙箱环境问题，不是代码 bug**：Windows 错误串是 GBK，pybind11 转 UTF-8
  失败把真实错误吞了。加沙箱免提权跑就全部正常（`cache\openvino` 有缓存产物），用户机器和
  CI 都没事，别为这个改代码；需要对照时用 `--backend onnxruntime`。

## 验证图像判据（截图当帧喂给仓库代码）

- 新写或改一个 OCR/找图判据，不要只靠目测推断：把用户给的截图当成一帧，直接在仓库代码上跑
  对应的任务方法（如 `find_target_wave()`、`is_in_combat()`、`in_team()`）。「判据该成立的图」
  和「不该成立的图」各跑一遍，一真一假才算判据成立。
- `tests/images/` 里的几十张现成帧是回归底片：新判据应在所有非局内帧上为 False、只在局内
  HUD 帧上为 True，全量过一遍再收工。
- 探针要复用仓库自己的类（import 仓库的 Task 来跑），不要另写一套识别逻辑，否则验证的不是
  将要发布的那份代码。一次性探针脚本写到 `C:\Users\67400\.codex\visualizations\...`
  （沙箱可写目录），别进仓库。
- **定框按 1600×900 基准**：用户发的截图常是 1920×1080，云游戏实际跑 1600×900，定框定坐标
  一律按 1600×900 换算，别直接抄截图像素。先用 `tools/ocr_image.py` 拿文字像素框，再按图片
  长边换算；`SCREEN_BOX` 元组最后一项 `True` 表示相对框。左侧任务面板这类会随窗口比例平移的
  区域，框要像 `FISH_CHANCE` 那样左锚定，不要用居中相对框。

## 部署到本地（默认自动做）

- 用户本地跑的是**源码方式**：`C:\Users\Administrator\Desktop\ok-dna` 里放了一份
  `main.py` + `src` + `vendor`，和现成的 `assets`/`i18n`/`mod`/`configs` 共用；启动器是目录里的
  `start-source.bat`（用本机 Python 的 `pythonw` 跑源码）。目录里那个 `ok-dna.exe`
  是旧的冻结包，只在需要冻结版时才用。
- **UI 壳层**：`vendor/ok` 是从 ok-ww 3.8.9 本地化的新版 ok（顶部运行栏、左侧分组导航、
  任务列表/详情页）。`main.py` 会把 `vendor` 插到 `sys.path` 最前面，优先于环境里的旧版 ok。
  同步和打包时必须连 `vendor/ok` 一起带上；`.gitignore` 已放开 `vendor/**`。
- **改完代码就自动同步过去**，不用等用户说「部署」：整份替换该目录下的 `src`、`vendor`，再覆盖
  `main.py`；动了中文文案就把 `i18n/zh_CN/LC_MESSAGES/ok.po`（和重编译的 `ok.mo`，见
  「文案与界面语言」）也覆盖过去。只动这几处，别碰 `configs`（用户配置）、`logs`、以及
  `mod` 里用户自己加的东西。
- 同步是秒级的文件拷贝；Python 不会热加载，**要重启那个源码版程序**新代码才生效，
  同步完在回复里提醒用户重启（只改任务配置的话，重新开始任务即可）。
- 同步脚本**别写成带中文的 .ps1**：apply_patch + GBK 终端写含中文的 ps1 会编码报错。用纯 ASCII
  的 Python 脚本（中文 key 用 \u 转义，shutil.rmtree + copytree + copy2），跑完把临时脚本删掉，
  别留在仓库里。
- 手动备份统一放到 `C:\Users\Administrator\Desktop\okdna备份`，不要新增到 `ok-dna\backups`。
- **云游戏窗口分辨率锁定**：globals.py 给 BrowserCaptureMethod.start_browser 打了补丁，并在 Globals 起一个后台线程，每 2 秒把 BrowserCaptureMethod 自己的 Edge 窗口锁回 config 里的 browser.resolution（1600×900）。原因是 ok 框架会把手动缩小后的实际尺寸写回 _size，之后一直停在缩小尺寸；窗口最小化时不动，最大化会先还原再改回。
- **只剩 vendor/ok 一份**：ok-script 已从依赖里移除（requirements/pyproject 用显式依赖代替），CI 不再 inline ok，测试和构建都用 vendor；tools/set_version.py 负责把 tag 写进 src/config.py。
- **云游戏采集补丁（vendor/ok）**：browser.py 允许 page.goto 超时后继续、页面标题为空时回退到最大的 Chromium 窗口、页面已开但没挂上 WGC 会自动重连；DeviceManager 先刷浏览器设备（不再枚举 PC 窗口）。
- **只使用云游戏，不启动本地客户端**：`src/config.py` 没有 `windows` 段（原来的 `EM-Win64-Shipping.exe` 客户端配置已删）；`StartController.start_device` 只等云游戏浏览器就绪，不再启动客户端 exe、不回退 PC 窗口、不需要管理员权限；找不到浏览器设备时提示「未找到云游戏窗口…」。云游戏模式下 `DeviceManager.hwnd_window` 指向 `browser.py` 的 `BrowserWindowAdapter`（提供任务/覆盖层会用的 HwndWindow 接口，`is_foreground()` 恒为 False），`GenshinInteraction` 在浏览器采集下不发 `WM_ACTIVATE`；`DeviceManager.stop_hwnd` 不会去杀 Edge。`BaseDNATask` 的鼠标锁定/抖动在浏览器模式下不挪系统鼠标（云游戏点击是页面级输入）。
- **云游戏 ESC 焦点**：浏览器页面加 focus 模拟（CDP 焦点仿真 + window.focus，不把窗口拉到前台）并关掉假 pointer lock；press_esc_until 第一次 ESC 没反应会点一下画面取焦点再重试，退本/开菜单/密函回列表都走它。数字配置最小值改为 0（0 = 关闭/不限制），需要非 0 的用 min: 1 显式声明。
- 本地打包（PyInstaller，约 3~5 分钟）只在用户明确要求、或要出冻结版/发布时做；
  打包脚本是仓库里的 `build_exe.spec`。

## 各任务留档（踩过的坑）

### 委托/防御任务的状态机

- **状态复位靠 `Mission.START` 交还**：`CommissionsTask.handle_mission_interface` 的
  「开始任务」分支必须 `return Mission.START if self.in_team() else None`。游戏内开
  自动确认时弹窗被跳过、没有后续界面把状态交回去；返回 None 则 `do_run` 里的
  `init_all()` 不执行，`current_round`/`skill_tick`/`_mission_started` 不复位。
  症状：打到目标轮次结算后，新一轮开局立刻被判定「已到轮次」直接撤离、脚本卡住
  （99 波结算不重开的根因）。
- **局内 ESC 菜单不是「可重开/已完成界面」**：`give_up_mission` 判断是否已到可重开界面
  （含「已完成」判据）时别把 `find_esc_menu()` 算进去。菜单盖住 HUD 时 `in_team()` 为假，
  会被当成「已到能重开的界面」提前返回，永远不去点「放弃挑战」。
- **1.7 的 ESC 菜单判据要认「放弃挑战」文字**：旧版右下角「设置」齿轮在新版菜单里
  实测会漏（云游戏帧糊时更明显），只认齿轮会把「ESC 已经把菜单打开了」误判成
  「没打开」→ 继续按 ESC 把菜单又关掉，整晚在局内空转。`find_esc_menu()` 现在同时认
  旧齿轮和新版 `syr_esc_giveup_17`（右下角「放弃挑战」文字），`leave_mission_once()`
  命中新版时点 `COORD.SYR_GIVEUP`。两种模板都漏时再用 `ESC_MENU_BUTTONS` 小框 OCR
  「继续游戏 / 放弃挑战 / 角色技能」兜底；点「放弃挑战」优先点 OCR 到的文字本身，
  固定坐标只用 `COORD.SYR_GIVEUP`（旧版 y812 在新版按钮上沿会落空）。每次 ESC 后等
  4 秒确认，别 2 秒没读完就再按一次把刚打开的菜单关掉。自动开密函另加了连续 2 次
  退不出副本就停任务的上限；打不开时还会存 `screenshots/esc_menu_open_failed.png`。
- **波次判据别用老的 `get_wave_info()` 框**：那个相对框在新 HUD 上只能 OCR 出「0/」，
  `\d/\d` 永远匹配不上。现在的开战判据是左侧任务面板整行匹配 `TARGET_WAVE_PATTERN`
  （`波次\s*\d+\s*/\s*\d+`，框是 `SCREEN_BOX.DEFENCE_TARGET_WAVE`）：只认「波次 x/y」
  这一行的存在，不写死总波次（不同防御本的波次上限不同）。
- **开局走位先判图、再走对应路线**：`Auto65ArtifactTask_Fast` 继承 `DungeonActionMixin`，
  判图和走位跟「自动开密函」的扼守共用 `DungeonActionLogic.DUNGEON_MAPS`（扼守斜走 /
  扼守直走；直走不设框、当兜底）。配置「地图选择」默认全勾，判出来的图不在勾选里就抛
  `MapDetectionError` 重开一轮。直走路线是按住 W 轮询开战判据
  （`hold_w_until_combat`，判据委托 `AutoDefence.is_in_combat`），判到开战后再多走
  `HOLD_W_EXTRA_TIME`（1 秒），20 秒没判到就松手，交给已有的「等待战斗开始超时→重开」
  流程处理。
- **放技能的 in_combat 和波次计时是耦合的，别单独换**：`handle_in_mission` 里放技能仍用
  `current_wave != -1` 当 in_combat，且 `wave_start_time` 只在 `current_wave` 变化时
  刷新。想把放技能也换成 `find_target_wave()` 判据时，必须连同波次计时一起改，否则
  `time.time() - wave_start_time` 会立刻超过「超时时间」，误判超时撤退。
- 已知小缺口：`i18n/zh_CN/LC_MESSAGES/ok.po` 还没有任务名「自动扼守/无尽」
  （`Auto65ArtifactTask_Fast`）的 msgid（「自动扼守」「自动探险」已有），下次动文案时补上。

### 迷津任务（AutoMijinTask：整屏 OCR 判界面）

- **界面判据全部用整屏 OCR 文案**（TEXT_* 常量 + 主循环节流缓存），不用找图模板：用户跑的是
  云二重螺旋（1600×900），实拍帧糊、模板分低，假阴性很多。判据文字挑各页面唯一、互不重叠的
  短句（「坠入深渊」「开始探索」「获得烛芯」「复苏」「时之纺线」…）。
- **点击优先点 OCR 到的文字位置**，固定坐标只做兜底（`click_text(fallback_coord, name, *needles)`）：
  「点击空白处关闭」点空白区域坐标时常没反应，点这几个字本身才稳；这套文案会连续出现在
  道具弹窗、二次确定后的过场、结算页，规则是「见到就点」。
- **COORD 放点击坐标、SCREEN_BOX 放 OCR/搜索框，别放错类**（都在 `src/dna_ui/Defs.py`）：
  把框错放进 COORD 会直接崩任务（`type object 'SCREEN_BOX' has no attribute ...`）。
- **放技能直连「游戏快捷键设置」**：`send_key(get_combat_key()/get_ultimate_key()/get_geniemon_key())`。
  不要走角色对象 —— 角色对象拿不到会整段静默 return，症状就是「技能一个都不放」。用户在
  游戏里改键后，只要 App 里的快捷键设置跟着改，技能序列不用动。
- **循环技能手法：每进一次主循环只走一步**（`run_character_skill` 的 loop 分支），不要
  for 循环整串阻塞 —— 阻塞期间整屏 OCR 判不了界面，打完一关的弹窗就漏了；一次型角色才整串放完。
- **打完一关的判据要加闸门**：进本画面上也会出现「前往下一层深渊」，只看它会把刚进本误判成
  打完。现在的闸门是 `sequence_done`（已放过技能序列）+ 进本满 `WAVE_DONE_MIN_ROUND_SECONDS`。
- **阵亡退本**：局内 OCR 到「复苏」即死亡，延迟 `REVIVE_EXIT_DELAY`（1 秒）后按 ESC，走和
  打完一关相同的退出流程（菜单「退出结算」-> 确认「确定」-> 点「点击空白处关闭」）。
- **结算收益**：结算页 OCR「时之纺线」读其上方数字累加（框 `SCREEN_BOX.MIJIN_SPINLINE`），
  `info_set("累计时之纺线")` 显示在信息栏，任务停止时清零；每局用 `settlement_counted`
  保证只计一次。
- **改默认配置要连本地 configs/*.json 一起改**：用户配置项会盖住 `default_config` 的默认值
  （改了「进本等待(秒)」默认值，本地 json 里的旧值仍优先生效）。只改用户明确要改的那一项，
  别动其它（configs 目录原则上不碰，见「部署到本地」）。
- **整屏 OCR 要节流**（`OCR_INTERVAL=0.5`，缓存 boxes/texts 复用）：每帧都跑整屏 OCR 会把
  主循环拖到秒级。
- log 里不要刷「认不出当前界面」这类兜底日志（用户嫌吵，已删）。

### 狩月人之阶任务（AutoHuntMoonTask）

- **1.7 改了活动页和结算页**：活动页的「开始挑战」换了位置/图标，新模板是
  `syr_start_btn_17`（1600×900 合成图只保留 ◯ 图标；旧 `syr_start_btn` 在新界面只有
  0.39）。结算页成功/失败共用 `syr_hud_restart` 箭头，靠位置区分：成功页在左下角单独
  图标按钮（`RESULT_WIN_BOX`）、失败页在「重新开始」按钮里（`RESULT_FAIL_BOX`），阈值
  0.8；点成功页左下角图标、失败页「重新开始」。**启动不再要求停在活动页**：活动页/
  结算页/局内任意一步都能接手，已经在战斗中会跳过走位直接按技能。
- **1.7 战斗判据用顶部「挑战剩余时间」文字**（`syr_combat_label_17`）：左上角红菱形在
  1.7 已经没了，那个位置现在是「巅峰排名 / 时限内击败高危敌人」；继续用红菱形会在整场
  战斗里判成没进战斗，30 秒后误触发重开。不要用 Boss 血条判（颜色/填充不稳定）。
- **1.7 局内 ESC 菜单没有「重新开始」**：现在是「继续游戏 / 设置 / 角色技能 / 放弃挑战」；
  关菜单/重开用 `syr_esc_giveup_17` 检测、点 `COORD.SYR_GIVEUP` 放弃挑战，再等菜单消失，
  回结算页/活动页交给主循环处理。
- **进本后的固定流程**：认 `syr_start_btn_17`（开始挑战按钮里的 ◯）开局 -> `in_team()`/
  菱形判进本（30 秒）-> 稳 `RUN_SETTLE` 1 秒 -> 判地图 -> 按该图的时间轴走位 -> 主控角色手法
  （opening 起手序列放一遍 -> 循环序列，菱形变红才放技能）-> 结算认 `syr_hud_restart`
  「重新开始」。**「等开战」那一步已删掉**：开战判据试过血条和 `x30` 都不稳，走位完直接
  靠菱形变红开打。
- **两张图靠黄色追踪点图标判**（和「自动探险」同一套）：`MOON_MAPS` 里两张图各有一个
  检测框：平地 `MAP_FLAT_TRACK_POINT`（图标中心约 `(0.623,0.308)`）、高台
  `MAP_HIGH_TRACK_POINT`（图标中心约 `(0.495,0.306)`），横向差 0.13、框互不重叠；
  两个都没命中才按平地兜底。判图放在
  `RUN_SETTLE` 之后，取新帧重试 6 次（每次 0.5 秒）；高台走位是
  `WALK_SCHEDULE_HIGH`（来自 `mod/行动逻辑/4-2.json`，录制的开头 alt/等待和末尾
  esc 不重放），平地在 `WALK_SCHEDULE_FLAT`。改判图框后把用户实拍帧丢进
  `track_point` 模板做一次 matchTemplate 验证（平地 0.97 / 高台 0.98，
  交叉帧都在 0.36 以下）。
- **走位时间轴来自录制回放**（`mod\示例-脚本工具\回放和录制软件`，录制器 F9，教程
  `emt自录方法.pdf`）：录制 JSON 是 `key_down/key_up` + 绝对秒，转成相对等待写进
  `WALK_SCHEDULE_FLAT/HIGH`。走位/回放期间不能动鼠标视角，所以全程按住 `lalt`。
- **主控角色 = 两段式手法表**：`opening`（走位后放一遍）+ 循环序列（`spam` 连打 +
  `timed` 按真实秒数插入，或 `steps`+`loop` 定序循环）。`spam` 写字符串 = 不加
  额外间隔，节奏由主循环 ~0.3s/次决定，别再叠冷却（用户实测「普攻之前间隔太长」就是
  叠出来的）。锁定只写在角色手法里（法露茜 opening 的「锁定」），任务流程里不再自动
  按锁定键；高台走完两下空格后稳 500ms 直接进起手/循环。
- **技能按太快会被游戏整串吃掉**：锁定后 88ms 就按终结技，一次都没放出来；起手序列里
  每个动作之间留 0.1~0.5 秒、进循环前留 1 秒才稳。排障看 `ok-dna\logs\ok-script.log`
  的时间戳最直接（日志中文是 GBK，读时 `errors='ignore'`）。
- **认不出的画面别立刻放弃**：`wait_screen_back` 每 30 秒警告一次、第一次警告时存
  `hunt_moon_unknown_screen` 截图、连续 `UNKNOWN_SCREEN_GIVE_UP`（180 秒）才报错停。
  曾经「log 一直卡在等待界面切换」就是这个自愈逻辑在跑，不是卡死。注意 `screenshots`
  目录每次重启程序会清空，诊断截图要在重启前看。
- **鼠标键热键**（BaseDNATask）：`MOUSE_HOTKEY_BUTTONS` 认中英文鼠标键名，配
  `press_hotkey/hotkey_down/hotkey_up`；游戏快捷键设置里有 `Normal Attack Key=鼠标左键`、
  `Shoot Key=鼠标右键`、`Lock Key=鼠标中键`。热键值要 strip —— 配置里带空格的
  `" e"` 曾抛 `HotkeyConfigException` 把任务打死；现在 `_hotkey_ok` 把非法键降级成
  「提示一次 + 跳过」，不再崩任务。
- **判据素材优先用上游的**：合并上游同类任务时，上游模板是原生 1600×900，比用户截图
  缩放版准；自己的重复素材直接删（本次删了 `hunt_moon_start_icon`/
  `hunt_moon_restart_icon`/`boss_hp_bar` 和对应 png），`coco_annotations.json` 只追加、
  不挪旧条目。

### 角色循环表（src/char/CharacterRotation.py）

- **唯一出处**：所有角色的 `opening/loop/timed/spam/charge_shot` 都集中在这里，任务用
  `rotations_for("模式")` 取自己模式那份；下拉里仍显示短名（戏剧里就叫「止流」）。
- **执行逻辑**在 `CharacterRotationMixin`（同目录）：四个任务都已继承它，
  opening-only / 循环 / timed / spam / 蓄力都走同一套，任务里不用再写收尾保护。
  迷津表里还保留 `steps` 兼容字段，但实际执行走 `opening`。
- **测试页入口**：`CharacterRotationTestTask`（名字「角色循环」）不跑副本流程，
  进战斗后启动就能单跑选中的角色/模式；只勾「只在战斗中」时看左上角红菱形。
- **同一角色不同模式写法不同**时用「角色/模式」命名：`止流/戏剧`、`止流/迷津`、
  `伊薇/戏剧`、`伊薇/迷津`。法露茜以永恒梦魇为准（每 20 秒补一次终结技），
  狩月人也直接用这份。
- 下拉选项按角色名的**拼音首字母**排序（`_INITIALS` 里补首字母）；同首字母再按完整名字排。
  黎瑟只放一次终结技，当前挂在戏剧视图（`opening`）；狩月人视图只有法露茜 / 黎瑟SP。
- **黎瑟SP** 的蓄力是开镜后自动涨的，终结技会自动开镜；前 3 发读准星下方的
  百分比文字（`SCREEN_BOX.SYR_CHARGE_PERCENT`），OCR 到 `100%` 1 帧就按普攻键
  （为了快，不再等 2 帧）。**不要用蓄力环的颜色判满蓄**：皮肤会改环色。文字 ROI
  原生约 40×24，OCR 前放大 2 倍；蓄力阶段主循环 0.05 秒、OCR 间隔 0.1 秒。
- 黎瑟SP 时间轴：起手终结技 -> 长按战技 0.4 秒（第 1 次刷新）-> 等百分比 100%
  按普攻；之后每 1 秒长按战技 0.4 秒，每次单次；开局 6 秒
  放一次魔灵支援。**刷新战技和魔灵支援不会打断蓄力**，蓄力只会在关镜时中断；
  动作结束后主循环本来就会取新帧，不需要重置蓄力状态或强制重读。读不到百分比时
  也不自动按右键：终结技已经开镜，再按右键会把镜关掉。
  前 3 发走 OCR；3 发之后固定 1.2 秒射击一次，**不再 OCR**。固定射击马上到点时
  会先射击、稍后再补长按战技，避免 0.4 秒长按把射击点盖过去。
- 刷新战技用 `hotkey_down/hotkey_up` **非阻塞**长按：0.4 秒按住期间 OCR/射击继续跑，
  到点松手；射击后的 `recover` 固定 0.1 秒，不再等百分比掉下去（旧逻辑最多等 1.5 秒，
  会把第三枪拖成 2~3 秒）。

### 自动调停/老道（AutoMediationTask_Fast）

- 继承 `AutoExpulsion` 的委托状态机：开始 / 委托手册 / 密函 / 结算 /「再次进行」都复用，
  所以结算后自动重开下一局，一直循环到手动停止。
- 进本后固定跑 4.json 的 F 之前移动段；Alt/W 起手参考自动探险：先稳 1 秒，
  Alt 按住，100ms 后按 W；然后 W 2.653s（0.262s 后 Shift 按住 2.243s，Shift 松开后
  再走 148ms），W 松开后
  立刻松 Alt；
  然后反复 F 解锁，左侧目标变成
  「破坏“大烟花”的引信，阻止爆炸」就停（图1「破解机关，暴露…」不算）
  （这是解锁完成的文字；「可前往撤离点」是打完柱子后的目标），再按终结技；
  终结技后只看文字：目标变「可前往撤离点」（柱子打完）就延迟「撤离点延迟(秒)」
  （默认 1 秒）按魔灵支援；文字超时也继续使用（这一步不能跳过）。绿色图标判据已去掉。
  4.json 里固定两下 F 不再使用。每局只跑一次，`init_all` 时清标志。
- 队伍备注：使用黎瑟 + 巧手 + 老道，可以带两个高伤 C 打柱子（只放在任务描述里，配置项已去掉）。
- **局内处理每局只执行一次**：`do_run` 只在 `in_team()`、`_steps_done_this_mission` 为
  false、且不在结算界面（`find_result_again_btn()` 为 false）时调用 `play_route_once()`；
  跑完就只轮询 `handle_mission_interface()`。结算界面即使 `in_team()` 仍为 True 也不会
  重跑开场；点「再次进行」返回 `Mission.START` 后 `init_all()` 清标志，新一局再跑一次。
- **超时重开**：进本开始计时（`mission_started_at`），满「超时时间」（默认 90 秒）
  且不在结算界面就 `give_up_mission()` 按 ESC 放弃并重开；`Mission.START`/放弃后计时清零。
- **退本前必须松键**：Alt 按着时 ESC 会变成 Alt+Esc，菜单打不开。`release_all_keys`
  会停掉 fidget 的 `hold_lalt` 并松开 Alt/Shift/Ctrl/WASD/空格/技能键；`leave_mission_once`
  每次执行前都先松键，`give_up_mission` 每 0.2 秒循环重试 ESC，直到回到结算/开始界面或超时。
- **场次统计**：`do_run` 里检测到结算界面（`find_result_again_btn`）时 `session_count += 1`，
  `_settlement_counted` 防止同一结算页反复计数；新一局开始/重新跑开场时清标志。
- 进本可控后先等「进本等待(秒)」（默认 1 秒）再开始；`do_run` 每局入口只走一次这个等待。
- 和自动驱离一样，从「调停/老道」的开始界面启动；不自动在委托/密函列表里选任务。

### 自动开密函任务（AutoLetterOpenTask：驱离/探险/扼守三合一）

- **结构**：`AutoLetterOpenTask(DungeonActionMixin, AutoExpulsion)`。原来独立的「扼守探险
  开密函」已并入，**没有「模式」配置**：到密函任务列表界面（三栏：角色/武器/魔之楔）先按
  **栏目权重**挑栏，栏内再按**模式优先级**（见下「模式优先级」，默认全天 扼守>探险>驱离）
  自动挑还剩下的类型。地图登记表在
  `DungeonActionLogic.DUNGEON_MAPS`（地图名 -> mode / track_point 检测框 / 行动函数），
  行动序列的执行器在 `DungeonActionMixin`（`execute_exploration_ground`/
  `execute_exploration_high`/`execute_defence_diagonal`/`execute_defence_straight`）。
- **判地图跟原版同款**：进本第一帧看 track_point（追踪点）图标落在哪个固定比例框
  （探险平地/探险高台/扼守斜走各一个框；**扼守直走不设框、当扼守的兜底**）。框是拿原版
  `track_point` 模板定的。
- **判图必须重试，别单次判**：进本后 HUD/镜头要淡入一两秒，原来只睡 2 秒再匹配一次，
  实测 19 次判图只中 5 次；没中就走 `default_map_for_mode`（探险 = 平地），于是高台被
  当成平地。现在 `detect_current_map_stable` 在 10×0.5 秒内反复匹配，**每轮用
  `next_frame()` 取新帧**（`self.frame` 是缓存帧，不取新帧等于反复看同一张图）；命中即停。
  彻底失败才回默认，并打「每框最高分 / 全屏追踪点候选」日志 + `screenshots/map_detect_fail`
  截图。改框时按这条日志里的实际坐标定，别凭记忆。
- **走位每局一次，不是每波一次**：`_walked_this_mission` 标志控制；波次间「继续挑战」
  不能复位它，只有真正开新局才复位。
- **探险机关 = F 交互后反复按 F 破解到开战**（`solve_exploration_mechanism`，参考自动
  沉浸式戏剧的做法）；「前进到开战」是按住 W 轮询开战判据、判到后再走 1 秒
  （`hold_w_until_combat`，和自动扼守/无尽共用）。
- **游戏内「自动轮次」开关会干扰轮次计算**：进难度选择界面后、点「选择密函」前必须关掉
  （`ensure_auto_rounds_off`）。判据是开启时多出的「轮次x/99」行
  （`LETTER_AUTO_ROUNDS_STATE` 框）加标题行上移约 95px；开关在标题行**右侧**的滑块。
  **点开关的 x 用 1600×900 基准固定值 1500，不要按 OCR 标题框宽度等比缩放**：标题框
  宽度抖几十像素就会把点击算到面板外，2026-12-02 的日志里连续 6 次没关掉就是这个原因。
  每次点完先 `next_frame()` 取新帧再判，别拿旧帧当结果（否则会再点一下又把开关打开）；
  没关掉才换左右/上下候选位置重试，失败后隔 15 秒再试，别每 2 秒 toggle 一次。
- **轮次体系是两层**：配置轮次（探险轮次/扼守轮次，默认 20，**上限 98**，`MAX_ROUNDS`
  在配置界面限制并在 `rounds_for_mode` 截断）= 每局打几轮；任务列表各栏
  的「持有数」= 总上限，进列表挑任务时读最新的。每局打完在结算界面累加
  （`account_mission_rounds`）；**驱离单独按「进一次结算界面 = 一轮」计**
  （`account_drive_away_round`），它没有波次概念。信息栏「轮次计算」显示 已打/上限，
  回列表重挑时归零并重读最新持有数（`update_rounds_info`）。
- **密函开完判据（`letter_exhausted`）要防抖**：读密函卡行的持有数角标
  （`LETTER_CARD_ROW`，已放宽到 y370-470），角色密函的立绘格角标单帧可能读不到 ——
  连续 `LETTER_EXHAUSTED_CONFIRM_SECONDS`（2 秒）读不到才算开完，防止单帧误判提前撤离。
- **已去掉「按刷新倒计时到点撤离」**：以前读图1/图2 的刷新倒计时、到点就回列表
  （`refresh_deadline`/`usable_deadline`/`_leave_after_rounds` 那套已删）。现在一个时段内
  一直打当前这一栏，直到打满持有数 / 密函开完 / 时段切换（`_leave_on_slot_switch`）/
  卡住 / 被踢回列表。刷新倒计时只还用在「列表没得打时等待刷新」（`handle_no_drive_away`）。
- **撤离走统一状态机 `CommissionsTask.leave_mission_once()`**（`quit_mission`/
  `give_up_mission` 共用，都不抛异常；`give_up_mission` 的 ESC 菜单坑见「委托/防御任务的
  状态机」）：按顺序判 行动抉择弹窗 -> 点「撤离」（`COORD.ACTION_RETREAT`）；二次确认
  弹窗 -> 点「确定」（判据失效兜底固定坐标 `COORD.RESET_TRANSPORT_OK`）；局内 ESC 菜单
  -> 点「放弃挑战」（`COORD.ESC_GIVEUP`）；都不在 -> 局内按 ESC 等菜单。密函副本和委托
  副本的撤离是同一套。
  - **行动抉择弹窗就是每一小波打完的那个弹窗**（左侧已完成轮次列表 + 底部「撤离」），
    不是特殊界面。它的「撤离」绿色门形图标判据（`DISCRIMINATORS` 里的
    `ACTION_DIALOG_RETREAT`）在实拍上偶发匹配不上 —— 所以加了文字兜底
    `find_retreat_button()`：认说明行「选择撤离则直接结算当前奖励」，再点它下面
    「撤/撒+离」按钮 OCR 到的实际位置。
  - **OCR 常把「撤」认成「撒」**：`RETREAT_BUTTON_RE = [撤撒]离`。
- **测试模块两个，分工不同**（都在左栏「半自动」下方的「测试」板块）：
  - 「行动逻辑测试」（`AutoDungeonActionTestTask`）：判地图 -> 跑 `DUNGEON_MAPS` 里
    登记的行动序列，用来验证正式逻辑；配置里也可以指定地图。
  - 「行动逻辑脚本测试」（`AutoActionLogicScriptTask`，默认热键 F8）：原样跑
    `mod/行动逻辑/*.json` 里自由填的 steps，用来**试新序列**；试好的序列再固化进
    `DungeonActionMixin` 的 `execute_*` 方法。正式逻辑**不读 json**，别把两者搞混。
- **挂机模式在自动开密函里是死配置**：`move_on_begin` 被注入 external_movement
  （`walk_to_aim`）时整段跳过挂机模式。自动扼守/无尽（`Auto65ArtifactTask_Fast`）的
  「挂机模式」同理失效，但自动扼守直接跑时仍生效，所以共享定义没删。
- **结算界面要补最后一轮**（`account_result_round`）：最后一波打完有时不再出行动抉择、
  直接进结算，`current_round` 会少 1。判定条件：不是本任务主动撤离、且
  `_round_counted=False`（刚在行动抉择数过就不加），才 `current_round += 1` 再累加；
  `_round_result_counted` 防同一个结算页每帧重复加。
- **结算界面「再次进行」要加文字兜底**：`find_result_again_btn()` 先匹配金色环形图标，
  云帧糊时图标模板可能只有 0.7 多；用 `RESULT_AGAIN_TEXT` 小框 OCR「再次进行」兜底
  （0.5 秒缓存，别每帧跑）。漏了这个兜底时，驱离会在结算界面卡满 45 秒
  `LETTER_FLOW_STALL_TIME_OUT` 再回列表，日志表现就是「选择密函奖励 -> 密函任务无法继续进行」。
- **回列表只在认得出的界面按 ESC**（`press_esc_back_to_board`）：图2 最多按
  `MAX_BOARD_ESC_PRESSES` 次，认不出界面（大世界/过场/遮罩）就进 `_lost_flow`
  改走菜单导航（见下一条）。以前 `press_esc_until(is_letter_board)` 会多按，把游戏
  从图1 再退一层到大世界，然后在没有判据的大世界里无限按 ESC（日志表现：每 70 秒一轮）。
- **正常回列表不经过主菜单/大世界**：局内 ESC 菜单 -> 放弃挑战/退出结算 -> 结算界面
  ->「退出委托」-> 图4（图4 就是「选择密函」页，**不用再按 ESC**）。只有停在新任务的
  开局界面/密函选择弹窗时才按 ESC 往上一页退。主菜单、大世界只是启动/被游戏踢出去
  时的兜底，不是每次都要走。
- **启动时也不要求先手动打开列表**：`wait_for_start_state` 认不出图4/图2/结算时只提示
  一次、把 `_lost_flow=True`，交给 `wait_letter_flow_back` 从大世界/菜单自己走回图4；
  不再空等 300 秒或抛异常。
- **落在大世界后自己走回列表**：大世界 --ESC--> 主菜单（`MAIN_MENU_TILES`，点
  「历练」）--> 委托页 --点「委托密函」子页签（`COMMISSION_SUBTABS`）--> 图1。
  日常奖励没清时「历练」进的是「备忘手记」页（图5），子页签条停在「入门指南 /
  备忘手记」，先点最上面的「委托」切回委托页，再直接点「委托密函」子页签（不用 D
  翻页）；主菜单判据用「商店/活动」+「委托密函/周边商城」同时命中，单看「历练」会误判。
- **点委托密函前先点最上面的「委托」当保险**：两层页签容易串（图5 的子页签停在
  「入门指南/备忘手记」），所以每回到委托页先用 `TOP_NAV_TABS` 的 `find_top_nav_tab('委托')`
  点一次最上层页签，再找/点「委托密函」；每个委托页只点一次（`_top_commission_clicked`）。
- **模式优先级（同一栏里挑哪种副本；全天统一，不做成界面配置）**：写死在任务类的
  `priority_schedule`（默认 `0-60 扼守>探险>驱离`；每行「起始分钟-结束分钟 模式>模式>模式」，
  分钟按小时内的分钟数，整点循环；没命中/解析失败回落 `TASK_MODES` 驱离>探险>扼守）。
  实测驱离每轮加载/结算多约 11 秒（扼守 27.4s、探险 28.9s、驱离 40.7s），所以同栏里排最后；
  不再按 0-40/40-60 分段切换。调试时给任务类的 `simulated_time` 填 HH:MM 可把判断时钟锚
  到那个时刻（留空 = 系统实时时间）。自定义 `priority_schedule` 跨过时段边界时
  `run_letter_missions` 的 `check_slot_change()` 仍会置 `_leave_on_slot_switch`，但探险/
  扼守只记新时段不中途撤离（驱离结算后回列表）。
- **栏目权重（角色/武器/魔之楔 三栏之间先打哪栏，优先于模式优先级）**：配置
  「权重模式」两种：`动态权重`（默认，`column_order_for_pick` 每次按列表读到的
  「持有数」从多到少排）；`自定义权重`（按配置「栏目权重」的 `>` 顺序，默认
  `角色>武器>魔之楔`，没写的栏按默认顺序补后）。`pick_drive_away` 跨栏**始终以栏目
  权重为准**（不因为别的栏有扼守/探险就跳过持有数更多的驱离栏 —— 魔之楔还剩几百张时
  就算只开驱离也要按动态权重先打，小时刷新不是每次都能刷到能打的模式）；**两栏持有数
  一致（权重相同）时按该栏能打的最高模式 扼守>探险>驱离 排**，再按栏序。同一栏里挑
  模式才按上面的全天模式优先级；信息栏「栏目权重」显示当前排序。
  **运行中可实时扣减当前栏持有数刷新显示，但权重顺序锁定到下次密函选择界面才更新**
  （防来回切栏：打一把扣了数量权重反转就退出去打另一栏、再打一把又反转切回来）。
  实现：`log_column_weights` 在列表选择时把排序锁进 `_weight_order_locked`；运行中
  `estimated_column_counts` 用 `_last_board_counts` 扣掉 `_entry_rounds_done + current_round`，
  `refresh_live_column_weights`（`update_rounds_info` 里调）只按锁定顺序刷新数字显示，
  不重排；`check_mihan_rotation_switch` 仍用上次选择时的 `_last_board_counts` 原始值。
  **进了探险/扼守就尽可能打完当前这一栏，不中途撤离换栏**：`check_slot_change` 对探险/
  扼守只记新时段不置 `_leave_on_slot_switch`，`check_mihan_rotation_switch` 对探险/扼守
  也不触发；等退本回列表后 `pick_drive_away` 再按列表最新持有数重排权重并重新选。
- **整点前退本重进（延长无尽模式能打的时间）**：配置「整点前退本重进(分钟)」默认 10
  （即每小时 :50 起，0 关闭，上限 30）。`should_pre_hour_reset()` 条件：正在打探险/扼守、
  当前在窗口内且 `left >= PRE_HOUR_RESET_MIN_LEFT_SECONDS`（60 秒，离整点太近不冒险）、
  本小时还没触发过、`dna-builder` 当前小时该栏开放名单里仍有同模式任务（否则「再次进行」
  会像 10:25/11:14 日志那样选不到密函报「任务无法继续」）。命中时 `letter_stop_func`
  返回 True，走 `finish_letter_round` 的「撤离到结算界面重新开始」→ `quit_mission` →
  结算点「再次进行」→ 选择密函重进同一任务，`Mission.START` 的 `init_all()` 把每局
  98 轮计数重置，从而跨整点刷新继续「继续任务」；每小时只触发一次（`_pre_hour_reset_hour`
  记 `YYYYMMDDHH`，窗口内 98 轮打满重启也会标记本小时，下轮选任务时清零）。
- **外部密函轮换数据（`MihanRotation.py`）**：dna-builder（pa001024/dna-builder）的公开
  GraphQL `https://api.dna-builder.cn/graphql`，`missionsIngame(server:"cn")` 免登录，
  返回当前小时 角色/武器/魔之楔 三栏开放的副本名（游戏整点刷新，社区约整点后 1~2 分钟
  上报，`createdAt` 整点后落到对应小时，过了整点旧数据立即失效）。`MihanRotationSource`
  后台线程拉取、`poll()` 只读缓存；配置「使用密函轮换数据」（默认开）关掉就不拉。
  只做辅助：OCR 认糊/认错字时按该栏当前候选纠偏（`match_ocr_mission`），但「驱逐」等
  另一个已知任务名绝不被改认成「驱离」；列表倒计时读不到时用小时边界兜底等待。
  每份小时数据到达后 `check_mihan_rotation_switch()`：若**最高权重栏**本小时有
  驱离/探险/扼守且正在打别的栏，置 `_leave_on_slot_switch` 整点撤离换栏（每份数据
  只判一次）；最高权重栏没有可打模式就继续当前栏。`run_letter_missions` 每圈会调它。
- **每轮平均耗时**：`record_round_time(rounds)` 在行动抉择数出轮次（`letter_stop_func`）、
  结算补计最后一轮（`account_result_round`）、驱离结算（`account_drive_away_round`）时调用，
  日志打「本轮耗时（模式，轮数）；平均每轮耗时：驱离 … | 扼守 … | 探险 …」，信息栏「平均每轮
  耗时」同步显示三列（`_mode_round_stats` 按模式分开累计）；`_round_clock`
  在进本第一帧（`handle_in_mission`）或 `handle_mission_start` 起算，回列表/重新挑栏时清零，
  累计统计在 `do_run` 开头重置。**驱离按「上一次结算 -> 下一次结算」算一把耗时（含加载/
  选密函）**：`pick_drive_away` 给驱离起算第一把，`handle_mission_start`/`handle_in_mission`
  不会重置驱离的时钟，`account_drive_away_round` 记完后把时钟拨到本次结算时刻当下一次起点。

### 暗黑任务（AutoDarkTask：活动组，模式下拉 探险/扼守/驱离）

- **仍然是原来的局内逻辑**：探险 / 扼守 复用 `DungeonActionMixin` 的判图 + 走位，驱离
  复用 `AutoExpulsion` 的站桩放技能；行动抉择 / 结算 / 再次进行都走 `CommissionsTask`。
- **只有「识别进本」不同**：新页面底部有四张模式卡（探险 / 扼守 / 驱离 / 避险），
  「开始挑战」在 y≈661（旧密函开始界面在 y≈820）。判据是 `SCREEN_BOX.DARK_MODE_CARDS`
  底部文字条 + `DARK_START_TEXT`，点选卡再点开始挑战；页面上方的大标题也有
  「探险/更多升华经验」，别把搜索框放大到那里。点完卡再用 `DARK_TITLE` 的大标题
  确认确实切到了配置的模式，没切过去就换卡片固定坐标重试。
- **新 HUD 的 in_team 要补文字判据**：用户给的新实拍里，右下角没有 Q 终极技图标、
  左下角 `lv_text` 模板也匹配不上（实测 `in_team` 为假）。`AutoDarkTask.in_team()`
  在基类之后补认左上角「当前轮次」这一行（`DARK_HUD_ROUND`），0.3 秒缓存；
  行动抉择弹窗上这行被盖住，实测为假，不会卡住「继续挑战」。
- **开打前自动关「自动轮次 / 自动连战」**：和自动开密函共用 `AutoRoundsMixin`
  （`ensure_auto_rounds_off`）。暗黑页的开关位置会随模式变：探险 / 扼守标题在 y≈586，
  驱离在 y≈518（实测三张截图都开着，状态行「轮次x/99」都能读到）；所以先切模式卡、
  再关开关，避免按上一模式的位置点空。
- **大世界兜底**：认不出界面时走 大世界 -> ESC 主菜单（图4）-> 点顶部「活动」瓦片 ->
  活动页（图5/6）-> **点中间的「委托」节点**进入暗黑委托页；不要走「历练 / 委托」
  那条路（那是自动开密函的列表入口）。左侧「步入梦乡」卡通常已经选中，再点卡不会前进
  （2026-12-06 实机就是卡在这里）。`enter_activity_first_item` 现在优先用模板
  `activity_commission_entry` 点中间节点；模板没命中就点固定 (344,487)。连续点不进去
  才点一下左侧卡确保活动选中，再点委托；5 次失败会存 `screenshots/activity_entry_stuck`
  （活动页本身不含 UID/玩家名）。两个模板只裁无 UID/玩家名的活动页区域。
  活动页判据是左上角标题「活动」
  （`ACTIVITY_PAGE_TITLE`），主菜单的「活动」瓦片在 y≈270，用 `MAIN_MENU_TILES` 区分。

### 定期分解装备（EquipmentCleanupMixin）

- **触发**：暗黑任务配置「定期分解」（默认开）+「分解间隔」（默认 20）。探险 / 扼守
  按结算时这一局实际打完的轮次累计；驱离每进一次结算界面算 1 次副本。达到间隔后
  在结算页先点「退出委托」，回暗黑页（图13）再 ESC 回活动页（图6），跑分解流程。
- **20 轮后可能没有结算页**：实机日志里满 20 轮撤离后直接回到暗黑页（图13），
  `handle_result` 根本没执行，分解进度一直是 0。现在 `do_run` 在暗黑页看到
  `_entered_mission=True` 时调用 `account_returned_to_dark()` 补记：探险/扼守按
  `current_round` 计，驱离每次回页算 1 次副本；用 `_round_result_counted` 防重复。
  补记后达到间隔就直接从图13 ESC 回图6 跑分解。
- **新版结算页（图15）**：底部是「再次进行 / 退出委托」文字按钮，旧 `RESULT_AGAIN_BTN`
  模板可能漏。`AutoDarkTask.find_result_again_btn()` 先走基类，再用
  `DARK_RESULT_BUTTONS` 小框 OCR「再次进行」兜底；分解时用 `find_dark_result_quit()`
  点「退出委托」，不要直接按 ESC。结算页也有「自动轮次」开关，点「再次进行」前同样
  确认关闭，否则下一局会连续挑战。
- **关着的「自动轮次」不能误判成开着**：状态行「轮次x/99」在关着时也会显示，标题位置
  也不可靠（关闭时也在上半部分）。`AutoRoundsMixin.find_auto_rounds` 现在只看标题行
  右侧开关的白色把手位置：把手在左 = 关，在右 = 开；差值不明确时按关闭处理、绝不乱点。
  图13/15 实拍都是把手在左（关），已用像素均值验证。
- **流程**（图6-14）：活动页点右下「背包」-> 图7 点「仓库/改造」-> 图8 点「装备改造」
  -> 图9 点「一键选择」-> 图10 点「确定」-> 图11 点「确定分解」-> 图12 二次确认
  -> 回到图7 -> 点「临时背包」-> 图14 -> 关闭 -> 图7 -> ESC 回图6。
- **判据全部用 OCR 文字**，不用截图模板，避免把玩家名/UID 带进代码或资源：
  `DISMANTLE_BAG_BUTTONS`（仓库/改造 + 临时背包）、`DISMANTLE_REWORK_TITLE`、
  `DISMANTLE_RECYCLE_PANEL`（一键选择）、`DISMANTLE_AUTO_SELECT_DIALOG`、
  `DISMANTLE_SELECTED_COUNT`、`DISMANTLE_CONFIRM_DIALOG`、`DISMANTLE_TEMP_*`。
- **临时背包（14）目前只处理「暂无物品」**：有物品时只记录日志/通知并关闭，第二遍
  分解先不跑；等用户再给「拿出装备」的后续界面再补 TODO。
- **探险平地走位可选旧版**：任务配置「平地走位」= 新版（当前 Alt+Shift 4.498s 路线；
  0.569s 后 Shift 1.829s，再 2.1s 松 W）/
  旧版（W 4.0s -> W 4.6s -> A 0.5s -> F 0.5s -> wait 1.0 -> 反复 F；两次空格跳和
  中间的等待已按用户要求删除）。旧版来自 b54f1d3 的 `execute_exploration_ground` 初始实现。
- **失败兜底**：任何一步没认出来就逐级 ESC 回背包页；`handle_unknown_screen` 也会
  识别背包/改造/临时背包页并 ESC，避免流程失败后卡在界面里空等。

### 自动迷津入口（大世界 -> 迷津）

- 路径：大世界 --ESC--> 主菜单（点「历练」）--> 委托页 --点最上面「歧路足音」-->
  图6（歧路足音页）--点「前往」--> 迷津入口。之后照原来的「坠入深渊 / 开始探索」跑。
- 主菜单、最上层页签、ESC 开菜单三步在 `src/tasks/DnaMenuNavigationMixin.py`，
  自动开密函 / 自动迷津共用（搜索框 `MAIN_MENU_TILES`、`TOP_NAV_TABS`）。
- **大世界不能用 `in_mijin_mission()` 判**：大世界左下角也有 `Lv.xx`，和迷津局内一样。
  大世界判据用**右上角那排图标里的音乐图标**（`Ui.OPEN_WORLD_TOP_UI`，模板
  `assets/images/19_open_world_ui.png`；实测大世界 0.98、局内 HUD 0.003、菜单页
  最高 0.58，阈值 0.7）。不要用底部 UID 判：涉及玩家隐私，截图/模板里出现名字和
  UID 时要先打码。

### 子会话（Child Session，云游戏在 Windows 子会话里运行）

- **入口**：侧栏「子会话」页（`vendor/ok/ui/qt/child_session/child_session_page.py`，
  `custom_tabs` 注册；`CustomTab` 用 `add_after_log = True` + `section = 'run'`，
  在「运行」栏排第三：任务 / 日志 / 子会话）；配置 `src/config.py` 的
  `child_session: {resolution: (1920,1080)}`。
  页面状态：启用 Windows 子会话（需管理员一次）、启动/停止、内嵌 RDP 画面、仅观看开关、
  登录密码（Credential Manager + DPAPI 兜底文件）、代理以管理员运行、子会话内关闭的开机启动程序。
- **架构（移植 ok-script 的 child_session，改成云游戏）**：宿主 ok-dna 留在主会话；
  `vendor/ok/child_session/agent.py`（+`agent_server.py`）由 `launcher.launch_agent_in_session`
  作为管理员/普通权限直接拉进子会话（SYSTEM 计划任务或宿主 UAC helper），
  在子会话里用 `start_browser` 启动 Edge/Chrome（`--remote-debugging-port=0`，独立 profile
  `cache/child_session_browser`，`DevToolsActivePort` 文件回传端口）；宿主 Playwright 用
  `connect_over_cdp` 连上去，输入仍走原来的 `BrowserInteraction`（CDP）；画面由子会话里的
  代理用 WGC 抓浏览器窗口并按 `Chrome_RenderWidgetHostHWND`（页面视口）裁剪后经 localhost TCP
  传给宿主（`ChildSessionBrowserCaptureMethod(BrowserCaptureMethod)`，`is_child_session=True`）。
- **切换**：页面状态轮询到代理可用后 `runtime.set_ready(True)` 并触发
  `DeviceManager.start()`；`DeviceManager.do_start` 的 browser 分支在 `runtime.is_ready()` 时
  创建 `ChildSessionBrowserCaptureMethod`；**默认只用子会话**：配置了 `child_session` 但还没
  就绪时直接保持未连接并返回（不再创建本机 `BrowserCaptureMethod`，不在主会话另起本地 Edge），
  等子会话就绪后由页面再触发 `device_manager.start()`。换了 `capture_method` 对象时必须同时
  把 `BrowserInteraction.capture` 指到新 capture（否则点击/按键仍发往已关闭的旧页面，画面
  在刷新但点什么都没反应；这是启动先建了本机 capture 再切子会话时点击失效的根因）。
  页面停止/断开轮询会把 ready 置回 False。
- **启动自动连接 / 退出注销**：`ChildSessionPage` 启动 2 秒后自动 `start_session()`（配置
  `auto_start` 默认 True，设置里的「启动时自动连接」可关）；关闭 ok-dna（含托盘退出）
  `aboutToQuit` 调 `_sign_out_on_close` → `host.sign_out_child_session()` 注销子会话。
  冷启动时要等 RDP 登录 + 代理拉起约 10 秒；`StartController.start_device` 会等子会话
  capture 连上，不再走本机浏览器。
- **代理重启浏览器先清旧进程**：`agent_server.start_browser` 在 `close_browser()` 之前就设
  `_browser_exe`，按 exe 名清掉子会话里残留的 Edge/Chrome；新 agent 没有上一轮的 pid，
  旧 Edge 占着同一 profile 时新 Edge 会把启动交给旧实例直接退出，`DevToolsActivePort`
  不写出来，Playwright 就报「子会话浏览器启动超时（未拿到调试端口）」。
- **只在子会话代理里能做/不能做的事**：代理必须 **per-monitor DPI aware**（agent.py 启动时设），
  否则 win32 坐标是 0.8× 逻辑像素、和 WGC 物理帧对不上；`fit_viewport` 把浏览器窗口调到
  页面视口正好 = 配置分辨率（不要用 CDP `set_viewport_size` 做 emulation，overlay 改不了
  窗口大小，之前的做法会让视口和被抓帧尺寸不一致）；宿主不能对子会话里的 hwnd 调 Win32：
  `src/globals.py` 的 `BrowserResolutionLock` 和 `BrowserInteraction._watch_modifiers` 的前台
  检测都对 `is_child_session` 跳过（`hwnd` 恒 0）。`ghost_mode` 在子会话模式下不生效。
- **RDP 画面**：`rdp_view.py` 用 comtypes 把 `MsRdpClient9NotSafeForScripting` 放进 AtlAxWin
  子窗口，`ConnectToChildSession=True`；`AspectView` 保 16:9。RDP 连接在页面对象存活期间保持
  （切换页面只隐藏不销毁）；代理就绪后默认「仅观看」禁止宿主键鼠进子会话，需要手动操作云游戏
  （如首次登录）先关掉仅观看。
- **日志**：宿主 `logs/ok-script.log`；代理写到 `logs/child_session_agent.log`；启动引导
  `%LOCALAPPDATA%\ok-dna\child_session\agent-boot.log`；凭据目标
  `ok-dna/child-session/localhost`；状态文件在 `%LOCALAPPDATA%\ok-dna\child_session\<key>.*.json`。
- **焦点 / mouseleave / pointer-lock 兜底（`page_guard.py` + `BrowserInteraction`）**：子会话里
  页面被 Playwright 的 CDP 事件驱动，宿主鼠标并不在子会话页面上；真实光标/RDP 重连/最小化会
  让页面收到 `mouseleave`，窗口失焦时 Chromium 也会自己丢掉真实 pointer lock（不是页面调的
  `exitPointerLock`）。`page_guard.INSTALL_JS` 在 attach 时注入页面（被导航清掉时由守护 tick
  自动重装），只记录状态：`exitPointerLock` 被包一层区分「页面自己退出」和「浏览器掉锁」，
  记录最后一次鼠标位置与 `mouseleave/mouseout`；`setActive(true)`（有任务在跑时）下，收到
  游离的 `mouseleave` 100ms 后在最后一次鼠标位置补发 `pointerenter/pointerover/mouseenter/
  mouseover/mousemove`，把页面的「鼠标在画面内」状态拉回来。`BrowserInteraction._watch_modifiers`
  在 `is_child_session` 下不做宿主前台检测，改为每 0.5 秒（空闲 2 秒）调
  `_child_session_guard_tick`：`involuntaryUnlockAt` 有值就清标记并用 CDP `userGesture`
  重锁（`_reacquire_pointer_lock_async`），`hasFocus` 为假就重开焦点仿真。没任务在跑时不修，
  不影响手动操作子会话。注意指针锁定「掉锁」判定依赖 t=0 的 `lastLockedAt`，所以只在曾经锁过
  之后才可能触发。
- **窗口/DPI 守护（代理 `watch_window` 线程，每 1s）**：RDP 重连、显示/DPI 变化或误最小化/
  最大化会改变浏览器窗口（视口尺寸随之变化），宿主会收到错尺寸或没有帧。代理线程检测
  `IsIconic`/`WS_MAXIMIZE`、`GetDpiForWindow`、屏幕分辨率和 `viewport_rect()` 与配置视口
  （`window.viewport`，1600×900）不一致时，先 `restore_for_resize()`（先还原再改，最大化时
  `SetWindowPos` 会被忽略）再 `fit_viewport`；`fit_viewport` 加了 `_fit_lock`。宿主
  `ChildSessionBrowserCaptureMethod.do_get_frame_wait` 也会拒收尺寸不等于配置分辨率的帧并
  限频调 `fit_viewport`（不会把错尺寸帧喂给按 1600×900 定框的任务）。`agent.py` 优先
  `SetProcessDpiAwarenessContext(PER_MONITOR_V2=-4)`，失败再退回 shcore。
- **只认自己启动的浏览器窗口**：`BrowserWindow.launched_at` 在 `start_browser` 里 Popen 前记下时间，
  `_matches` 只接受 exe 匹配且进程创建时间不早于 `launched_at - 1s` 的窗口；没启动过
  （`launched_at=0`）一律不匹配。**不能按 Popen 的 pid 认**：代理跑在子会话里是提权的，Edge 会
  经一个短命 launcher 重新拉起自己，Popen pid 一秒内就退出，真正持有窗口的 msedge.exe 进程
  其 ppid 已不存在（2026-12-27 实机踩到：按 pid/父链都匹配不到窗口，`fit_viewport` 返回
  `ok: False`、抓帧全失败）。按创建时间过滤后，`--any-session` 测试或子会话里有别的
  Edge/Chrome（创建时间早于 `launched_at`）时也不会被误抓或误改窗口。
- **异常重连**：宿主 capture 在页面关闭/CDP 断开（`is_closed()` 为真，1.5 秒宽限）、代理报
  `browser window not found`（浏览器进程没了，同样按 1.5 秒宽限）或超过 12 秒没有合格帧
  （页面还活着则等 24 秒让 WGC 自愈）时，`_schedule_recover` 在 Playwright 循环里
  `_close_async` → `_start_browser_async`（经代理重拉浏览器并重新 attach/装 guard），
  冷却 20 秒；`close()` 会把 `_closed` 置真、取消还在跑的 `_recover_task`，避免收尾和重连互相踩。
  **WGC 窗口关闭回调不能同步 close**：浏览器窗口被关/崩时 WGC 的 Closed 回调在 GraphicsCapture
  线程里，旧代码直接把 `self.close` 当回调，在回调里释放最后一个 WinRT 对象会让
  GraphicsCapture.dll 在自己回调栈上被卸载，报 `GraphicsCapture.dll_unloaded` 0xC0000005，
  把整个子会话代理一起带崩（2026-12-27 实机杀浏览器复现，代理 PID 当场消失、Page 只能重新拉
  代理）。现在 `WindowsGraphicsCaptureMethod._on_capture_item_closed` 只另起线程调 `close`，
  并保留 delegate 引用（`_closed_handler`）。`ChildSessionPage` 另有两条自愈：子会话连着但代理
  连续 3 次轮询（约 6 秒）无响应就自动重新 `_start_agent_launcher()` 拉代理；已登录运行中 RDP
  画面意外断开（`_on_disconnected` 且 `was_logged_in`）按 3/6/9/12/15 秒退避自动 `start_session()`，
  最多 5 次（`_signing_out`/`_stopping`/`_disposed` 时不触发）。
- **帧率 / 传输优化**：代理 WGC 的 `EdgeWGC.read_mapped_frame` 先在映射的 BGRA 缓冲里裁出
  视口再 `cvtColor`，只转换游戏区域且结果本身连续，`frame` 命令不再 `np.ascontiguousarray`/
  `tobytes()`；`protocol.send_message` 头行与 payload 分开 `sendall(memoryview)`（payload
  可以是 numpy 数组），`read_message` 用 `bytearray` + `readinto` 原地填，宿主
  `np.frombuffer` 零拷贝且可写；两端设 `TCP_NODELAY`、宿主加大 socket 缓冲。代理每分钟
  在 `child_session_agent.log` 记一行 `frame stats: N in 60s (x fps), avg frame command ...`。
  本机同会话 30fps 测试页实测：帧请求往返 p50 ~33ms（跟显示节奏走）、p90 从 ~49ms 降到 ~34ms。
- **验证状态与后续**：本机做过「同会话 + `--any-session`」端到端验证：代理拉起 Edge →
  CDP 连接 → `fit_viewport` 视口 800×600 → WGC 抓帧 800×600 颜色正确 → `close_browser` 收尾；
  另有真实子会话实机日志（暗黑驱离连续跑、整点退本重进正常）。2026-12-27 真实子会话（提权
  代理 + RDP session）实测通过：启动/attach 后 MCP `screenshot` 拿到新的 1600×900 云游戏画面；
  主动 `fit_viewport 1200x700` 后 0.4s 被看门狗拉回 1600×900；杀掉子会话里的 msedge 进程后
  代理不崩、同代理 1.8s 重拉浏览器并重连（`browser reconnected`，截图恢复）；MCP 跑一个只读
  测试任务 15s：469 帧 31.2fps、0 坏帧，任务运行时页面 guard `active: True`、注入 `mouseleave`
  后 `enterDispatched` +1，任务结束 ~2s 内 `active: False`；任务中途 `restart` 代理（换新 pid），
  1.6s 内经新代理重拉浏览器恢复，30s 任务 447 帧 0 坏帧成功结束。同会话本地测试页还验证过
  模拟掉锁 0.6s 重锁、最小化 0.7s 恢复、最大化还原、页面 reload 0.8s 重装 guard。
  尚未在真实云游戏「开始游戏」进局后验证的：真实 pointer lock 被浏览器/RDP 掉锁后的重锁、
  长时间挂机；需要实跑一晚看 `child_session_agent.log` 的 `frame stats` 和 `ok-script.log`。

### MCP（本地任务开发接口）

- 项目根目录 `.mcp.json` 注册 `ok-dna`：`http://127.0.0.1:8765/mcp`，
  `Authorization: Bearer <token>`（token 与本地 `ok-dna/start-source.bat` 里的
  `OK_SCRIPT_MCP_TOKEN` 一致；不要推到公开仓库）。
- 本地 ok-dna 的 `configs/Basic Options.json` 里 `"Enable MCP Server": true`（框架默认关闭）；
  Python313 环境装了 `mcp==2.4.1`、`uvicorn==0.58.0`。启动后连接记录在
  `logs/mcp/connections/<pid>-<port>.json`。工具：`list_skills / get_skill / list_tasks /
  reload_tasks / run_task / get_run_status / stop_task / exit_process / screenshot`。
- 当前会话的 Claude 工具列表不会热加载 `.mcp.json`；调试时可直接用 Python 走
  streamable HTTP JSON-RPC 调这些工具。

### 暗黑活动页「委托」节点

- 新版「步入梦乡」活动页里「委托」节点**只有点图标本身才触发跳转**：模板
  `activity_commission_entry`（bbox 300,420,90,85）匹配分 0.974，但点文字（y≈486）无反应；
  图标中心 (345,447)/(345,462) 都能进。`AutoDarkTask.enter_activity_first_item` 的
  `commission_point` 已统一点图标中部（`node.y + node.height * 0.45`，兜底 (345,458)）。
  该点击走子会话 `BrowserInteraction`，前提是交互已跟到新的 capture（见「子会话」）。
