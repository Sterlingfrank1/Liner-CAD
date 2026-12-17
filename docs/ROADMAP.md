# Liner-CAD v0.1 路线图与开发流程

> 范围：完成 `DESIGN.md` §10 的 M0–M3。§10 的“之后”一行（齿轮蜗杆、弹簧、轴承、钣金、焊接件等）是持续推进的工作，不在 v0.1 内；v0.2 的方向见第 6 节。
> 组织方式：一个**监督会话**负责调度和复核；每个里程碑由一个独立的**里程碑会话**负责从 Spec 到交接的全过程。里程碑严格串行：上一个通过监督复核后，下一个才开始。

## 1. 里程碑看板

| 里程碑 | 内容（详见 `DESIGN.md` §10） | GitHub milestone | 状态 | tag |
|---|---|---|---|---|
| M0 骨架 + 索引 | 元素模型、三级索引、标注布局、XDATA、构建层 + 修订层、事务、git、全剖视和剖面线 | #1 | 完成 | `v0.1-m0` |
| M1 专业深度 | 轴套类、盘盖类；尺寸 / 公差 / 形位公差 / 粗糙度 / 技术要求 / 尺寸链；模板与标准档；Checks v1；规定画法第一批；其余剖视与断面；L1、L2 评测集；3D 几何对照工具 | #2 | 完成 | `v0.1-m1` |
| M2 Viewer v0 | 画布、点选、检查器、@ID、selection / snapshot 桥、问题着色、自动刷新、参数滑块 | #3 | 完成 | `v0.1-m2` |
| M3 3D 来源与复杂零件 | 3D 投影正式来源、叉架类、箱体类、装配图、DXF 导入、版本对比、Skill 完善、L3 与跨 Agent 评测 | #4 | 完成 | `v0.1-m3` |
| 发布 | 全量回归、发布说明 | — | 完成 | `v0.1.0` |
| v0.1.1 | v0.1.0 缺口与人工评审项收口：出图与尺寸排布、评测指标体系、资源库核对、DXF 导入评测、Viewer（计划见 `docs/milestones/v0.1.1/PLAN.md`） | #5 | 完成 | `v0.1.1` |
| v0.1.2 | 一次请求 = 一次达标交付：全局 `lcad` + DSH skill、`build` / `edit --png`、`d.table` 语义参数表，并用计时复跑验证（计划见 `docs/milestones/v0.1.2/PLAN.md`） | — | 完成 | `v0.1.2` |
| v0.1.3 | Viewer 闭环全量、项目级模板（语义基线固化 + 边界自检）与表格样式 / 标题栏 Logo（REQ / SPEC / CARDS 见 `docs/milestones/v0.1.3/`） | #6 | 完成 | `v0.1.3` |
| v0.1.3.1 | 零件族按需参考、PDF 检视与详图父视图引用易用性、模板防硬编码自检与一键复用直通（见 `docs/releases/v0.1.3.1.md`） | — | 完成 | `v0.1.3.1` |

## 2. 里程碑生命周期

```
BRIEF（监督会话写）
  → SPEC（里程碑会话写；PR 合并即通过 Spec 门禁）
  → 卡片（GitHub issue，label `card`，挂到对应 milestone）
  → 逐卡 TDD 开发（一卡一 PR，评审后 squash 合并）
  → 里程碑验收（从干净 clone 跑 BRIEF 的验收场景，独立验证）
  → HANDOVER + tag
  → 监督会话复核，记入第 5 节 → 下一个里程碑
```

发布与打标签按 `docs/RELEASING.md` 执行：版本号、发布说明、annotated tag、Release workflow 一步不落。tag 受 ruleset 保护，推上去就不能移动，所以打之前先确认 `main` 全绿。

文档都放在 `docs/milestones/Mx/`：

| 文件 | 谁写 | 内容 |
|---|---|---|
| `BRIEF.md` | 监督会话 | 范围、验收标准、约束、留给 Spec 决定的问题、Goal 条件 |
| `SPEC.md` | 里程碑会话 | 详细设计：模块与接口、数据结构、验收项 → 测试 / 演示的映射、卡片清单、风险、偏离记录 |
| `HANDOVER.md` | 里程碑会话 | 交付了什么、怎么验证、证据、已知缺口、偏离与决策、待用户人工评审项、给下一里程碑的说明 |
| `evidence/` | 里程碑会话 | 验收日志、少量渲染图、Agent 对话修改的记录 |

**卡片**（GitHub issue）写清：目标、范围、接口、先写哪些测试、完成定义、执行档位（见第 4 节）、依赖的卡片。

## 3. 质量门禁

| 门禁 | 时点 | 通过条件 | 证据 |
|---|---|---|---|
| G1 Spec | 开发前 | SPEC 覆盖 BRIEF 的全部验收项，每一项都映射到测试或演示；卡片拆好；一个新上下文的 agent 独立评审一轮，意见已处理 | SPEC 的 PR |
| G2 Red | 卡片开工 | 先提交会失败的测试 | PR 里第一个 commit |
| G3 Green | 开 PR 前 | 全量 `pytest` 和 `ruff` 通过，新代码有测试覆盖，CI 通过 | CI 记录 |
| G4 Review | 合并前 | **只对核心卡片**：非作者的 agent 独立评审一轮，没有未处理的正确性问题。其余卡片 CI 通过 + 作者自查即可 | PR 正文或评论 |
| G5 Milestone | 交接前 | 从干净 clone 跑完 BRIEF 的验收场景；一个独立的验证 agent 复现结果；HANDOVER 写完并合并 | `evidence/` + HANDOVER |
| G6 监督复核 | 下一里程碑前 | 监督会话复核 G5 的证据，并在干净 clone 上抽查 | 第 5 节 |

原则：不接受“应该能用”；不为了通过而削弱检查或测试；失败要回到源头修。

## 4. 执行方式

- **Goal 模式。** 每个里程碑、每张卡片都写出可以独立评估的 Goal 条件（不超过 500 字符）。会话里能用 Claude Code 的 `/goal`（或 `ProposeGoal` 工具）时，用它设定里程碑 Goal；不能用时，Goal 条件就是硬合同：没满足就不结束回合，除非卡在只有用户才能做的决定上。
- **执行档位。**
  - 里程碑会话：Opus，负责设计、集成和门禁把关。
  - 核心卡片（数据模型、布局引擎、动作日志与重放、事务、HLR 对照、Viewer 桥）：Opus。
  - 简单卡片（数据表录入、CLI 薄封装、模板、范例、文档、补测试）：Sonnet 5.5 + xhigh（Agent 工具传 `model: "sonnet"`、`effort: "xhigh"`）。
  - 评审和验证：新上下文的独立 agent，只给原始材料，不给“预期答案”。
- **并行。** 互不依赖、不改同一批文件的卡片可以并行（子代理用 `isolation: "worktree"`）。同一文件不并行写。
- **人工评审。** `DESIGN.md` 中要求“人工评审 / 专家评分”的验收项，v0.1 先用多模态模型按评分表评审，结果写进 HANDOVER 的“待用户人工评审”一节，不阻塞推进。

### 4.1 精简规则（2026-11-08 起）

用户反馈 M0 开销过大。目标是保障核心功能和出图质量，不做过度防御性的设计。以下规则优先于前文：

- **代码只写当前验收需要的。** 不为不可能出现的输入写校验，不预留扩展点。错误处理放在 Agent 会碰到的边界上（Python API 入口、CLI），给出 ID、原因和候选；内部代码信任调用方。
- **测试以行为为主。** 每个验收项、每条主路径、真实会发生的关键边界各有测试即可；不写穷举式的参数校验测试。一张卡片的测试代码一般不超过实现代码。
- **评审只给核心卡片，一轮为限。** 核心卡片指数据模型、布局引擎、动作日志与重放、事务、HLR 对照、Viewer 桥；只看正确性和对 `DESIGN.md` 的偏离，不看风格。
- **PR 可以合并。** 堆叠的分支、几张简单卡片可以放进一个 PR 一起合并。
- **少开子代理。** 每开一个都要重新读一遍上下文。只在真正并行的大块工作和里程碑门禁的独立验证时用；实现优先交给 Sonnet。
- **文档写短。** SPEC、HANDOVER 只写决定、接口和证据，不写过程叙述。
- **Windows CI 本地化。** Windows 平台测试改以本地开发机运行为准，不再占用远端 CI（开 PR 前本地必跑全量 `uv run pytest` 与 `uv run ruff check`）；远端 CI 门禁保留 Ubuntu 3 项（`lint` / `test (ubuntu-latest, 3.11)` / `test-3d`）。
- **不省的：** G5 里由独立 agent 只看 `SKILL.md` 完成的多轮对话修改、出图评审。这两项直接验证核心竞争力。

### 4.2 额度与自动续跑

账户是 Pro 计划，5 小时额度和每周额度都可能用完。里程碑会话额度用完时，把进度写进进度笔记，最后一条消息以 `Mx BLOCKED — usage limit` 开头。监督会话在每个 5 小时窗口重置后约 10 分钟自动检查一次：里程碑会话停了就让它从进度笔记继续；里程碑完成了就做 G6 复核并启动下一个。

**v0.1.1 起（2026-11-14）：**

- 组织：supervisor 会话（Opus 5.5 / xhigh，用户 2026-11-14 调整）只规划、派活、核验、验收；开发会话一律 Sonnet 5.5 + xhigh，按工作流（W1–W4）顺序处理卡片，同时运行不超过 3 个。开发会话的最后一条消息以 `CARD <id> DONE — PR #n merged` 或 `CARD <id> BLOCKED — <原因>` 开头。
- 状态在仓库外 `Liner-CAD-refs\v0.1.1-supervisor\`：`status.json`（`state`: planning / running / waiting_limit / waiting_user / done，`resumeAfter`，`sessions`，`lastNote`）、`progress.md`（人读）、`progress\<流>.md`（各开发会话）。
- 会话内看门狗（`CronCreate`，只留一个）：任一额度窗口 ≥ 90% 或有会话因额度停下时，定在该窗口 `resetsAt` + 10 分钟；否则 ≤ 3 小时心跳。触发后确认额度恢复，给因额度停下的会话发“继续”，再设下一个。
- 兜底：桌面计划任务 `liner-cad-watchdog-backstop` 每 6 小时检查 `status.json`，停滞 ≥ 3 小时或已过 `resumeAfter` 就唤醒 supervisor；`v0.1.1` 发布后停用。
- 桌面应用不允许在由其它会话消息或自动触发的回合里开新会话，所以全部开发会话在用户回复“开始”的那个回合一次开出，之后只用消息推进。
- 跨 Agent 验证（E7、F1、V1）自 2026-11-21 起用 DeepSeek Harness（dsh）与 Codex，豆包工作不再使用；#69 的 A1 / A3 已在原分支核对后合并。

## 5. 交接记录（监督会话维护）

| 里程碑 | 交接日期 | 会话 | HANDOVER | 监督复核结论 |
|---|---|---|---|---|
| M0 | 2026-11-08 | m0-skeleton | `docs/milestones/M0/HANDOVER.md` | **通过。** 干净 clone：516 个测试全绿，ruff 通过。临时目录抽查 `init → edit → undo`：每轮恰好一个 commit，只跟踪 4 个源文件。三张范例图表达正确（第一角三视图支架、全剖法兰、链式尺寸留空一段的阶梯轴）。转入 M1：PNG 粗细线对比弱、Φ 文字位置不一致、简化标题栏、`build` 缺 `changed`、SKILL 修订后未重跑 agent 实测 |
| M1 | 2026-11-08 | m1-depth | `docs/milestones/M1/HANDOVER.md` | **通过。** 干净 clone（`uv sync --extra 3d`）：824 个测试全绿，ruff 通过，评测 30 / 30（零 error，几何对照 1.0）。临时目录抽查 pulley：`init` → 两轮 `edit` → `undo e1` → 失败事务回滚（`not_found` 带候选），每轮恰好一个 commit，只跟踪 4 个源文件。看图 shaft / end_cover / pulley / flange_iso：规定画法、断面、局部放大、GB / ISO 标题栏和 PMI 表达正确。转入 M2：形位公差框格和粗糙度引线在拥挤处交叉（pulley 右侧 Φ28H7 / Φ60 / 基准 A 挤在一起），ISO 档技术要求自动追加的第 4 条字号与前几条不一致，构建失败时 `context` 不可用。缺 GB/T 3、GB/T 6403.5 和 B 型中心孔数据，留给 v0.2 的资源库内化 |
| M2 | 2026-11-08 | m1-depth（续用，见下） | `docs/milestones/M2/HANDOVER.md` | **通过。** 干净 clone：849 个测试全绿，ruff 通过，评测 30 / 30。临时目录用 shaft 范例实测 `lcad view`：在内置浏览器里点选后写出 `selection.json`（未命名几何给出 `d.q` 选择器），`lcad context @sel` 读到同一元素；另一个进程 `lcad edit` 后 Viewer 自动刷新到 e1，状态栏显示原话。看了 G5 截图和界面评审：主流程通，界面评分多为 3 / 5。无新增依赖。转入 M3：初始视图适配、违规时写回按钮、预览态标示、内孔引线穿越。说明：桌面应用不允许监督会话在自动触发的回合里新建会话，所以 M2 在 M1 的会话里继续执行（已改名），M3 同样 |
| M3 | 2026-11-09 | m1-depth（续用） | `docs/milestones/M3/HANDOVER.md` | **通过（一项外部阻塞的偏离）。** 干净 clone（`uv sync --extra 3d`）：947 个测试全绿，ruff 通过，评测 40 / 40（零 error，几何对照与完整性对照 1.0）。临时目录抽查：`gear_cover` 纯 3D 投影出图零 error，三轮 `edit` 后 `lcad log` / `diff e1 e3` 正确（增 2、版面移动 5，出叠加 SVG），只跟踪 5 个源文件；L3 bearing 零 error，改零件 `seat` 的 `L` 120→130 后装配重建同步（`A.seat` 参数与配合尺寸随之变化，一个 commit）；`init --from-dxf` 导入样例后用 `d["D.dim_3"].move()` 改一轮成功；`lcad inspect` 给出结构摘要和渲染图。看图 gear_cover、bearing 与 Viewer 版本对比截图：表达正确，装配图序号拥挤、尺寸排布弱，与出图评审 2–3 分一致。偏离：跨 Agent 评测的 Codex 部分因服务商 403 余额不足未运行（监督会话决定按外部阻塞记录，重跑命令在 HANDOVER §5）。转入 v0.2：尺寸布局与序号对齐、装配螺纹画法与局部放大、明细栏合并、投影边按拓扑稳定命名（现在参数一变 `diff` 里边号大面积变化）、第三方 DXF 样例 |
| v0.1.1 | 2026-11-23 | dsh-lead（DSH 团队章程：w1–w4 常驻成员 + Codex 评审 + glm 二道） | `docs/milestones/v0.1.1/HANDOVER.md` | **通过。** 33 张卡（issue #73–#102、#104–#108，A1/A3 随 #69 关闭）全部经 PR squash 合并、CI 四项绿。干净 clone 全量回归 1515 passed / 1 skipped、`--baseline` regressions 空、mutation 39/39 检出 1.0 误报 0、place_scores 五范例达标。G5 独立 Agent 四路：dsh 法兰变体 3 轮 check 0/0（dry-run 预览与最终渲染 SHA256 一致）、dsh 磨头参照图两轮 0/0（dry-run 与真实提交 ops 一致）、Codex conversation 双轮 0/0（修改轮 ~4.5× 提速）、图像评审 PASS WITH NOTES。验收发现如实追踪：#145 全剖端面线贯通通孔、#146 形位公差符号渲染、#147 V1 发现汇总（均记 v0.2）；PLAN §9 偏离 10–16。转入 v0.2（ROADMAP §6） |
| v0.1.2 | 2026-11-25 | supervisor（全自动执行） | `docs/milestones/v0.1.2/HANDOVER.md` | **完成待打 tag。** C1–C3 / V1（C1 #151/#152、C2 #153/#154、V1 #155/#157、C3 #158/#159）已通过 Codex 评审与 CI 4/4 合并，R1 (#160) 完成版本 0.1.2 收口与全量验证（`1556 passed / 1 skipped`、`evals/run.py --baseline` 40/40 regressions 空且 G 族新增 `table_overflow` 指标、`evals/mutate.py` 38 规则 / 41 变异检出 1.0 误报 0、`%TEMP%` 全局 `lcad --version` = 0.1.2）；V1 隔离目录复跑（跨 harness 对照，仅方向性参考）Run 2 `623.0 s / 41 tool calls`（vs DSH `2269.6 s / 174 tool calls`）、0 源码读取、4 次看图、终态 0 error / 0 warning（PLAN §9 偏离 17）；摩擦点汇总 `#156` 与 DSH 校准转 v0.1.3。tag `v0.1.2` 与 Release 留用户执行 `scripts/release.py 0.1.2` |
| v0.1.3 | 2026-11-26 | agy（Orchestrator + 独立 Hydrogen 只读评审） | `docs/milestones/v0.1.3/HANDOVER.md` | **收口待发布。** C1（#164/#165）、C1b（#166/#167）、C3（#168/#169）、C2（#170/#171）已通过独立只读评审与 CI 4/4 合并：C1 实现 Viewer `--ensure-viewer`/`--no-viewer`、端口回退、可调面板与窄屏适配、左键两态框选、`@sel` 50 截断/摘要、标题栏 16 格点选与无副作用下载；C1b 去除底部 `#hint`；C3 落地 `Cell.set()`/`Table.set()`、`title_style_gb`/`table_style_gb`/标题栏 `table_overflow`（40 参考图 0 误报，`mutate.py` 41 规则 / 45 变异检出率 1.0、`evals` 40/40 regressions 空）与 `d.logo()`（四端对齐偏差 ≤ 0.2 mm）；C2 落地 `linercad.project.toml` 项目根解析链、语义基线 `baseline.actions.jsonl` 与 `model_hash` 校验、保存前有界参数探测及 `trust` 提示（合并后基线 `1590 passed / 1 skipped`）。R16（#172）完成 `0.1.3` 收口文档与全局 CLI 验证，PR-4 合入且 `main` CI 全绿后执行 `scripts/release.py 0.1.3` |
| 发布 v0.1.0 | 2026-11-09 | 监督会话 | `docs/releases/v0.1.0.md` | 全量回归即 M3 的干净 clone 复核（版本号改为 0.1.0 后 CI 再跑一遍）；发布说明汇总四个里程碑、已知缺口和全部“待用户人工评审”项；tag `v0.1.0` 与 GitHub Release |

## 6. v0.2 方向（v0.1 不做，但设计不能堵死）

| v0.2 方向 | 对 v0.1 设计的要求 |
|---|---|
| **图形效果和标注专业度的进一步强化**：更深入地内化资源库能力，用大量零部件图纸做评测 | 资源库按“机器可读、注明标准号、可批量扩充”组织；评测集和评测脚本能批量跑、能出汇总指标（一次通过率、违规数、修改轮数），加用例不改代码 |
| **3D 格式输出：STEP**，进一步表达产品制造信息 PMI | 尺寸、公差 / 配合、基准、形位公差、粗糙度的意图保持语义化（类型、数值、基准引用、所依据的标准分字段存放，不只拼成文字），并能关联到被测几何；这样 v0.2 才能映射到 STEP AP242 的语义 PMI。M3 引入的 3D 来源（build123d）也是 STEP 输出的基础 |

**优先级（2026-11-10，v0.1.0 人工评审定，见 `docs/releases/v0.1.0-review.md`）：** 图形效果这条的第一优先是**尺寸 / 序号布局**——放射状直径引线、多层尺寸避让、序号对齐与最小间距，入口 `layout.py` 的候选生成与代价函数，以评测集几何对照做护栏。装配螺纹啮合画法、3D / 装配局部放大、明细栏合并相同零件、投影边按拓扑稳定命名排在其后，先后另议。资源库内化时，GB/T 10609.1 标题栏与 GB/T 14692 投影符号需对照标准原文，GB/T 1095、ISO 5459 也要读原文（现状与核对点见评审记录）。大样本评测同时用来验证跨 Agent 定位（v0.1 每格 n = 1，属初步结论）。

**v0.1.1 的补充（2026-11-10）：** 出图质量与尺寸排布也放 v0.1.1 优化；Viewer 的 6 条界面缺口、DXF 导入评测、评测指标方案（`docs/proposals/benchmark-metrics.md`，已通过）同在 v0.1.1。拆分与先后见 `docs/milestones/v0.1.1/PLAN.md`（2026-11-14）。

**v0.1.1 的补充（2026-11-13，用户本机试用后）：** 再加三件事——首次出图自动打开 Viewer；Viewer 选择同步到对话（复制引用对所有 Agent，Claude Code 另装提示钩子）；后续迭代提速（`lcad template save` 把画好的图沉淀成参数化模板、`lcad edit --dry-run`、迭代速度并入评测指标 P 过程）。已定：参数化模板由用户自己 `template save` 沉淀；钩子只装 Claude Code，dsh、opencode 等其余 Agent 先走复制引用。方案与验收见 `docs/releases/v0.1.0-review.md` “Viewer 自动打开、选择同步到对话、迭代速度”；拆分与先后见 `docs/milestones/v0.1.1/PLAN.md`（卡片 H1 / H2 / H3 / H4、E7，2026-11-20 并入）。

**2026-11-21 更新（选择同步范围决策）：** “Viewer 选择同步到对话”按用户当日决定收敛——B2（Claude Code 提示钩子）转 v0.2（回到 Claude Code 宿主时再启用）；B1 保留并细化为两条路径：① 点选 / Ctrl 多选后“复制引用”一行粘贴进任何 Agent；② 自然语言指代——用户在 Agent 对话里直接说“修改什么…”，Agent 经 `lcad context @sel` / `selection.json` 知道针对与相关的修改对象，选择过期时如实报告。卡片 H4（#107）范围同步更新。

**v0.2 余项（v0.1.1 不做）：** 标题栏 GB/T 10609.1 图 2 与 GB/T 14692 投影符号原文对照；GB/T 1095-2003 遗留（松联结 H9/D10、36×20 以上行、(d−t1)/(d+t2) 符号约定）；ISO 5459 原文；Viewer 令牌加固；大样本评测验证跨 Agent 定位；STEP AP242 语义 PMI。3D 来源的阶梯剖 / 旋转剖 / 移出断面已确认转 v0.2（用户 2026-11-14）；`lcad edit --dry-run` 已确认放入 v0.1.1（卡片 H1，#104）。

