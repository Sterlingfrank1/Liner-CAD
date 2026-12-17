---
name: linercad
description: 用 Liner-CAD（lcad）画和修改 2D 机械工程图（GB / ISO 制图标准，含公差、形位公差、粗糙度、规定画法、剖视断面、由 3D 模型投影、装配图）。新建图纸、按用户的话改尺寸/布局/公差/参数、撤销某一轮、导入 DXF、出 PNG 自检时使用。
---

# Liner-CAD 工程图 Skill

Liner-CAD 是一个 2D 工程图 harness：你写 Python，它负责画法、布局、检查、DXF 输出和 git 版本。
**一张图 = 一个目录**：`drawing.py`（构建层：参数、视图、几何、基础标注）+ `drawing.actions.jsonl`（修订层：你的临时脚本自动记下的操作）+ 可选的 `model.py` / 零件子目录（3D 来源）。产物在 `.linercad/build/`，不入库，不要手改。

所有命令都在图纸目录里运行（或加 `-C <目录>`），输出**一个 JSON 对象**；`"ok": false` 时看 `error`。
找不到 `lcad` 就用 `python -m linercad`。Windows 下用管道读输出时设 `PYTHONUTF8=1`。

## 1. 工作循环（每一轮用户请求）

1. `lcad context` —— 看图幅、参数、视图、所有元素 ID 和问题列表。细节：`lcad context D.L E.front.body.3`。
   用户说「这个 / 那个 / 我选中的 / 当前对象」而消息里没有 `@ID` 时，先 `lcad context "@sel"`（PowerShell 要加引号）读当前选中再动手；返回 `selection_stale`（无选择 / 版本落后 / 超时）时如实说「当前没有有效选中」，不要猜。
2. 决定改哪一层：
   - **参数值、视图、几何结构** → 直接改 `drawing.py`。
   - **标注、布局、公差文字、加删注释** → 写临时脚本 `.linercad/tmp/<名字>.py`，定义 `apply(d)`。
   - 一轮里两者都改也可以：先改 drawing.py，再 `lcad edit`，它们进同一个 commit。
3. 执行（修改 + 检查 + 出图放在同一次调用）：
   - 临时脚本：`lcad edit .linercad/tmp/x.py --png -m "<用户原话>"`；只改 drawing.py：`lcad build --png -m "<用户原话>"`。
   - `--png` 在同一个事务里顺带渲染，JSON 多一个 `png` 路径；修改、动作日志、commit 与不带 `--png` 时完全一致。
   - `--dry-run` 仍可用于试改（不写日志、不改源文件、不提交，返回预览），但正常交付轮直接 `--png`。
4. 读输出：`ok`、`edit`（本轮编号 eN）、`changed`、`errors`、`warnings`（全部 finding）、`png`。**一次收齐全部问题**，不要边看边逐条改。
5. 看图：看 `png` 一次；`lcad render --focus D.L` 只用于定位某个元素。用你的看图能力检查重叠、越界、表达是否合理。
6. 撤销某一轮：`lcad undo e3 -m "<用户原话>"`。历史：`lcad log`；两版对比：`lcad diff e2 e5`。

失败时（退出码 1）**什么都没改**：日志不变、没有 commit。按 `error.message / candidates / hint / where` 改脚本重试。
不要自己 `git commit`、不要改 `.linercad/build/`。每次成功的 build / edit / undo 自动 commit 一次，标题 `eN · 用户原话`。

## 1.1 交付轮与内层迭代（硬规则）

- **交付轮**：一次用户请求 = 1 个交付轮；达标才交付。
- **内层迭代**：收齐全部 finding → 先思考规划 → 写**一个**批量脚本（或一次改完 `drawing.py`）→ `edit --png` / `build --png` → 看一次图；未达标再来一次。**不设迭代次数上限**。
- 硬约束只有三条：每次修改必须**批量**（一个脚本装下本轮全部修复，不逐条改）；写之前必须**先收集全部 finding 并规划**；**达标才停**，不因为“看着差不多”就交付。
- **达标定义**：`errors` = 0；`warnings` 全部修复，或 `d.accept(rule, id, "理由")` 并在交付说明里逐条列出理由；图面完整（视图、尺寸、PMI、技术要求、参数表、标题栏、未注公差）。
- **首图一次写全**：视图方案、尺寸、公差、形位公差、粗糙度、技术要求、参数表、标题栏、未注公差全部在第一次 build 前写进 `drawing.py`；不要留“收尾阶段”。
- **零试探起步**：先读 `lcad skill api`，零件族卡片按零件用到的特征按需参考（可读 0 张、1 张或多张；跨族零件可组合参考多张；没有对应卡片时直接按 `lcad skill api` 与通用规则绘制），不要无关通读；禁止在图纸目录建临时参考目录、禁止翻 `.linercad/build/drawing.dxf` 或在首图前跑试探脚本。需画参数表时优先用 `d.table(name, rows, headers=..., title=...)`（默认右对齐叠放在标题栏 / 技术要求上方；需要手写位置 `at=(x, y)` 时从 `d.template["frame"]` 与 `d.template["title_block"]`（`origin`/`size`）计算；GB 档 A3 默认图框 `[25, 5, 415, 292]`、标题栏 `[235, 5, 415, 61]` 仅作默认示例，非默认图幅或 ISO 档勿照抄）；手工附加图元用 `d.raw_add("LINE", ...)` / `d.raw_add("TEXT", ...)`，图层 `THICK`/`THIN`/`TEXT`。
- **不重复调用**：`build --png` / `edit --png` 已返回全部 `errors` 与 `warnings`，内层迭代不重复跑 `lcad check`（仅交付前核验一次）；每轮用**一次**写全 `drawing.py` 或**一个**批量脚本完成修改，不拆成多次零散修改。
- **不自行抛光**：不做用户没要求、也不属于达标必需的改动；但达标所需的修复必须做完。
- **Viewer（所有 Agent 的交付门禁）**：交付轮一律 `lcad build --png --ensure-viewer` / `lcad edit ... --png --ensure-viewer`（静默起后台守护进程、不弹系统浏览器，且**覆盖** `LCAD_NO_VIEW` / `CI`）。回复的**第一行**固定是 `[Viewer：<viewer.url>](<viewer.url>)（端口 <viewer.port>）`；`viewer.url` 为空/缺失就是没交付，先按 `viewer.error` 修好 Viewer 再回复，不要省略。DSH 桌面版默认「Open chat links in: In-App Sidebar」，用户点一次后该 tab 常驻，后续 build/edit 自动刷新；若当前会话有「在侧边栏打开 URL」的工具（如 `open_url`）就直接调用，**没有这类工具时不要用 `Start-Process` / `webbrowser.open` 去开系统浏览器，也不要说“已自动打开”**，只给链接并请用户点一次。用户点选后用 `lcad context "@sel"` 读取；`lcad view --no-open` 仅作备用；抑制用 `--no-viewer` / `--no-view`。
- **工作目录**：在图纸目录里直接 `lcad ...`，不要读 Liner-CAD 源码仓库，也不要 `uv run`（除非本机没有全局 `lcad`）。

## 2. 临时脚本

```python
def apply(d):
    d["D.L"].place(side="top")          # 换侧
    d["D.d1"].tol = "k6"                # 改公差文字
    d["D.l2"].move(dy=-3)               # 微调；dx/dy 是图纸方向，右/上为正
    d["N.tech.2"].suppress()            # 删除元素
    d.notes.tech("去除毛刺锐边。")        # 加一条技术要求
    front = d.view("front")
    front.dim.linear("l9", "E.front.body.3:start", "E.front.body.3:end", side="top")  # 加尺寸（必须起名）
```

- 每个修改调用自动记进日志；查询到的元素记成具体 ID；`d.P.L` 这样的参数表达式记成表达式，改参数后重放仍然跟随。
- 参数在脚本里只读（`d.P.L` 可读；改值去改 drawing.py）。脚本里读到的布局值是本轮修改之前的。
- 被引用的几何都起名，日志里引用才稳定。

## 3. 按需再读（`lcad skill <页>`）

| 什么时候 | 读 |
|---|---|
| 写 / 改 drawing.py：几何、规定画法（螺纹、键槽、中心孔、花键）、视图（剖视、断面、局部放大）、尺寸与公差、形位公差、粗糙度、查询与元素操作、资源库 | `lcad skill api` |
| 想沉淀一张图成可复用模板，或按已有用户模板 / 内置范例出图（匹配即从模板起步） | `lcad skill api` 的「用户模板」 |
| 用户开着 Viewer、说“这个 / 我选中的 / @sel”、在拖参数滑块；或首次 build/edit 自动打开了 Viewer（`--ensure-viewer` / `--no-viewer`） | `lcad skill viewer` |
| 有 3D 模型（`model.py` / STEP），或要由模型投影出视图、剖视 | `lcad skill 3d` |
| 画装配图（组件、标准件、序号、明细栏） | `lcad skill assembly` |
| 读懂 `error.code`、检查规则包（drafting / dimensioning / tolerancing / surface / layout） | `lcad skill checks` |
| 别人给的 DXF：`lcad inspect x.dxf`、`lcad init <目录> --from-dxf x.dxf` | — |
| 别人给的 PDF：`lcad inspect x.pdf` → 首页整页 PNG + 文字层提取 + 2–4 张高分辨率局部裁剪（主视图 / 局部细节 / 右下标题栏与公差表），存 `.linercad/tmp/inspect`（非图纸目录存系统临时目录） | — |
| 正式出档：`lcad export --to <目录> --formats dxf,pdf`（`rev-A`…） | — |

## 3.1 项目模板与自检（v0.1.3）

- **沉淀规范**：模板保存前线性参用 `unit="mm"`、角度用 `unit="deg"`、计数用 `unit=""`；**禁止**硬编码派生常量、`detail(center, r)`、引线锚点与注释/技术要求里的旧数值（全用 f-string 绑定参数）。在工作区设 `LCAD_PROJECT_ROOT` 或 `--project <根>` 执行 `lcad template save <名> --scope project [--tag r1]`，将在项目根写 `linercad.project.toml` 与 `lcad-templates/<名>/`（绝不建在图纸目录内），自动跑边界 + 整体缩放 + 旧字面量泄漏自检（`--dry-run` 仅预览，`--no-probe`/`--force-probe-fail` 跳过或强制）；`--tag` 仅写入 `template.json`，不打 git tag。
- **实例化与快车道（90% 正常换参）**：拿到「已有模板 + 新参数」直接跑一条 `lcad init <新目录> --from <名> [--scale <倍率>] [--set 参数=值 …] --png --ensure-viewer [--export <目录>]`（不先读 `lcad skill api` 或 `drawing.py`；`--set` 默认自动放宽软范围并记录 `relaxed_bounds`，`Param.rule` 硬约束不放宽，`--strict-bounds` 严格拦截）。只要 `errors=0` 且 `warnings=[]`，**只看 1 张整页 PNG** 确认文字无旧值、视图无重叠即可 `export` 交付，**禁止**写裁剪脚本或解析 `model.json`；仅当触犯硬约束、出现告警或整图有视觉缺陷时才打开实例 `drawing.py` 做 1 轮定点修正。
- **基线与信任**：`init --from`（优先级 项目 > 用户 > 范例）合并 `baseline.actions.jsonl` 进 `drawing.actions.jsonl`（`undo e0` 拒绝）并校验无参 `model_hash`；返回带 `trust`（`local`/`builtin`/`external`）与 `lcad_version`，外部来源需确认后再用，详情见 `lcad skill api`。

## 4. 零件族参考卡片（按需查阅）

以下卡片是常见形状的表达经验（视图方案、基准、标注要点、常见错误），**不是开工前必须归类的门禁**；按零件实际特征可读 0 张、1 张或多张（跨族零件组合参考，各取适用部分）：

| 零件族 | 卡片 | 范例 |
|---|---|---|
| 轴套类（轴、套筒、衬套、花键轴） | `lcad skill shaft` | `lcad init <目录> --from shaft` 等，见卡片 |
| 盘盖类（法兰、端盖、带轮、手轮） | `lcad skill disc` | `--from flange` 等，见卡片 |
| 叉架类（支架、拨叉、连杆） | `lcad skill fork` | `--from shift_fork` / `bearing_support` / `bracket` |
| 箱体类（箱体、箱盖、泵体、阀体） | `lcad skill box` | `--from gear_cover` / `pump_body`（3D 来源） |

- **没有对应卡片的零件**（齿轮、弹簧、钣金、焊接件等）：直接按 `lcad skill api` 与通用规则绘制，不要硬套近似卡片，也不要停下来询问用户。
- **冲突优先级**：卡片与零件实际形状或用户要求冲突时，以零件实际形状和用户要求为准。
- **几何来源**：按实际输入选择，2D 手写与 3D 投影均可；3D 投影工作流统一参见 `lcad skill 3d`。

`lcad init <目录>` 得到最小模板。
