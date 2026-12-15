# Research-Assistant · 科研小助手

## 0.16.0 · Windows 桌面版（2026-12-15）

[下载 Windows x64 版](https://github.com/Moon-mast/Research-Assistant/releases/tag/0.16.0) · 需要 WebView2。新版首页可直接打开论文库、论文精读和多篇图谱。升级前请关闭旧版并备份程序旁的 `data/` 目录，模型权重和密钥不随程序分发。

[公开交互演示](https://research-evidence-tkm4.zai.site) · [操作与验收指南](docs/reader-upgrade.md) · [27 份 PDF 实测](docs/contest-corpus.md)

网页使用自制示例文献和本地计算展示检索、引句、引用关系、对比及图表，不接入桌面文件或付费模型。真实 PDF 处理、模型推理和写作工作流请使用 Windows 桌面端。

**桌面架构**：WebView2 离线页面 → Python Bridge → 论文库、混合检索和可恢复科研任务 → 本机或用户配置的兼容模型 → 引句检查与 PDF / Word 导出。源码环境建议 Python 3.12，安装 `requirements-desktop.txt`，启动 `assistant_web.py`。请勿公开 `.env`、本地论文库、访问凭据或模型权重。

- 论文库：选择来源论文后展开「参考文献提取与核验」，只将确认可公开的题名或编号发送给 Crossref / arXiv。勾选核验成功的 arXiv 项后可批量入库。按顺序勾选两篇即可比较版本差异。
- 发现与下载：科研雷达默认关闭，可按日或按周刷新公开主题；只在应用运行期间检查，不自动下载。数据图表支持柱状、折线和定量图注。公式提供原图和 LaTeX 候选，专业引擎需要单独安装。


- 在「论文理解图 → 目录与正文」划选原文，点击「翻译」「AI 解释」或直接提问。可连续追问、回到引句、清除本篇记录。双栏按段落双向同步，点击「翻译本页」才翻译缺失段。支持本机术语库、数值疑点定位及单页版面检查。
- 在「科研助手 → 科研任务」中，论文问答、学术事实核验及多篇对比可以先在本机预览检索证据。协作研究可按证据补检或退回修订。查看成果时可点击「对照本地原文复核」。
- 以上功能已纳入 0.16.0；旧版 0.15.3 不包含本次改动。详见[研究工作流](docs/research-workflows.md)与[增量开发和隔离验证](docs/reader-upgrade.md)。

## 0.15.3：翻译段落对齐与自动恢复

- 译文优先按原文标识对齐，同一原文拆成多段译文时自动合并。
- 无法确认对应关系时，仅逐段重译当前分块，不直接因段落数量差异判整项失败。
- 保留原文证据、公式及代码保护，拒绝空译文和缺失保护标记的结果。
- 翻译请求估算包含逐段恢复预算；取消与总调用上限继续生效。
- 6 项对齐测试、25 项科研工作流测试及 16 项结构化输出测试通过，包含合并段落后恢复中英对照的回归案例。未调用真实付费模型接口验收。

## 0.15.2：论文下载与上游断流恢复

- PDF 下载增加有限重试、官方备用地址、进度和完整性检查；失败及取消后清理临时文件。
- 结构解析遇到连接中断或上游流式提前结束时，尝试内部缓冲流式恢复当前分块；每块最多 3 次请求。
- 不接收缺少完成标记的半成品，不重放已经展示的普通聊天回答，保留既有阶段成果。
- 53 项相关回归测试和 5 项下载异常测试通过；真实 arXiv 下载测试成功。
- 使用 computer use 在原生隔离窗口注入两次相同上游错误，第三次恢复并保存结构解析成果。未调用付费接口验证。

## 0.15.1：论文精读 JSON 稳定性修复

- 科研请求启用 JSON 模式，服务商明确不支持时有限降级；所有提示词使用合法 JSON 示例。
- 区分输出截断、JSON 语法及字段结构错误，仅重生成当前失败分块一次，不自动重跑完整工作流。
- 连接重试、兼容性降级和格式恢复统一计数；每块最多 3 次请求，一键流程各步骤共享 2048 次总上限。
- 恢复结果继续核对原文证据；错误显示步骤和分块位置，保留已保存阶段成果。
- 新增 12 项本地 HTTP / SDK 回归检查；云端真实论文生成仍需按用户实际端点测试。

基于 **Agent 工具循环 harness** 的 **AI 科研助理**（Python 实现）：接入任意 **OpenAI 兼容接口**大模型，
通过独立侧栏「科研助手」提供论文库、证据问答、多篇对比、翻译、发现下载、综述、写作草稿、CSV 图表以及 PDF/Word 导出。
底层是一个可扩展的最小 agent 工具循环——模型自主决定调用工具、结果回填后继续推理，直到给出最终答案（Claude Code / Agent 类应用的核心闭环）。

## 多论文图谱与近期改进

- 科研助手可一次处理 2–30 篇论文，生成库内引用网络、局部节点指标、证据综述及待验证的未来方向，并导出 PDF / Word。
- 扫描页导入时自动本机 OCR；相同文件去重，疑似重复版本可选择保留。识别结果和引用语义仍需核对原文。
- 相同内容的引用图谱复用；保存列表显示时间，支持直接删除和预览清理重复图谱。中间阶段成果可在“成果文档”中查看。
- 图谱使用编号对应右侧完整论文标题；工具栏支持窄窗口换行，避免文字和按钮重叠。
- 改进模型连接错误提示、受限次数的连接恢复，以及 DeepSeek 论文任务的流式接收。

源码仓库不包含本机 API 配置、论文库、聊天记录、训练语料或本地模型权重。桌面打包产物位于本机 `dist/`；可选本地论文模型需另行部署在应用工作目录的 `models/paper-assistant-1.5b/`。

## 论文理解图（0.14.2）

侧栏「论文理解图 → 导入 PDF → 生成总结与理解图」，在原 PDF、论证关系和总结/证据/问答之间联动阅读。

- 按研究问题、方法、模块、公式、实验设置、结果、结论、假设和局限生成节点；连线标注关系，跨段归纳使用虚线。
- 点击节点或连线，查看绑定的原文引句、页码，并在文本证据中高亮及跳转 PDF 页。没有坐标级 PDF 高亮；双栏/复杂公式的文本提取质量仍需人工检查。
- 生成时对引句与对应文本块逐一匹配，丢弃未知块、原文不匹配的引句和无效关系。位置匹配不等于语义正确，所有 AI 节点/关系默认待核验。
- 围绕选中内容及一跳关系流式提问，提供 `[E1]` 等证据入口；未知/缺失引用会提示核验。问答不假称已检索全部全文。
- 支持搜索、速览/全部节点、缩放、人工改名/说明/关系纠正、核验标记；修正后提示原自动总结可能过时。重新生成前需确认覆盖人工修正。
- 「删除论文」经确认后移除应用内 PDF 副本、提取文本、总结、图谱、人工修正和关联问答，原始导入文件保留。执行中的论文禁止删除；临时被占用的文件会在重启时继续清理，期间不再对外提供原文。
- 「删除已保存图谱」经确认后删除当前论文的总结、图谱、人工修正及关联问答，保留 PDF 和提取文本；执行中的论文不能删除。
- 图谱、修正和最近 30 条节点问答保存在应用数据目录 `papers/`，托管 PDF 副本在 `paper-files/`。同字节内容去重；不自动删除原文件，也不被聊天归档清理移除。

使用「模型接入」中的 OpenAI 兼容 API 和模型，独立于 Codex 账号登录。导入只在本地解析，点击生成/提问才把相应文本发送到已配置服务。生成逐块请求，单次最多提取 4 个关键节点；支持最大 50 MB、120 页、168000 文本字符及 24 个分析分块，超过限制明确报错，不静默截断全文。扫描版需先 OCR；混合 PDF 会标注未提取文本的页面。

取消时会等待当前操作结束，生成失败保留旧图谱。首次生成需要配置模型，结果和原 PDF 可以在本地重新打开。图谱节点追问沿用带证据的结构化抽取和一跳问答。混合检索的入口在科研任务中。

验证：`python -B examples/paper_workspace_check.py`、`node examples/paper_workspace_ui_check.cjs`。使用真实 PDF、真实 Python Bridge/SDK、本地模型服务测试导入、生成、证据、问答、修正及重启恢复；不代表真实云模型的科学内容准确率已验收。

## 桌面界面与设置

桌面端采用中性配色、项目侧栏与自适应对话区，支持浅色、深色、跟随系统和 12–20 px 字号。
在「设置」中配置模型接入、推理强度、上下文预算、任务步数、超时及多模型审查；推理参数的支持范围由服务商和模型决定。

- **主动协助**：对用户发起的任务先规划，再调用工具推进、尝试替代办法并验证结果。执行效果取决于接入的模型；应用关闭后不会继续执行。
- **项目与对话**：左侧按工作目录分组显示对话；目录旁的 `＋` 新建该项目的对话。支持重命名、置顶、全文搜索和草稿保存。切换对话会恢复原有模型消息、工具记录与压缩存档；重启后恢复上次打开的对话。
- **项目归档**：项目目录旁 `⋯ → 归档项目及其对话` 可整体收起目录和对话，在「已归档 → 项目」恢复。归档不移动、压缩或删除磁盘文件；恢复项目保留原先单独归档的对话状态。执行中的项目不能归档，已归档项目不会执行本地自动任务。
- **聊天分支**：输入框上方「创建分支」或对话 `⋯ → 创建聊天分支` 复制完整上下文并打开独立对话，兼容模型与 Codex 后端均支持。后续消息互不影响；执行中的对话须等任务完成。
- **归档**：对话右侧 `⋯` 菜单或顶栏「归档」可收起整段对话，在「已归档」中查看、恢复并继续。归档保留内容，不执行删除。
- **任务记录**：本机保留任务状态、工具步骤和结果，可单独归档、恢复或继续处理，不再按最近 50 条自动淘汰。重启后未完成的任务标为中断。旧版任务记录自动导入「未分组」对话；旧记录未保存的工作目录不会被猜测补填。
- **记忆**：手动编辑全局/项目记忆，或让模型调用 `remember` 并经确认后保存。开启记忆时，新任务读取全局与当前项目的记忆，优先载入较新内容，最多 24,000 字。删除记忆移除的是持久记录，已有对话里出现过的内容仍在当前上下文中；新对话会使用最新记录。
- **Git**：查看状态、工作区/暂存差异及最近提交；安装 Git for Windows 后，可直接打开当前项目的 Git Bash。查看不会提交或推送代码。

EXE 的设置、记忆和任务记录位于 EXE 同级 `data/`；源码运行时位于忽略提交的 `.desktop-data/`。
「设置 → 模型接入 → 清除已保存的 API」经确认后移除本机保存的地址、模型和密钥，保留对话/记忆/论文。清除标记阻止重启时从环境配置自动补回；重新保存 API 配置即可启用。此操作不注销服务商端密钥，也不退出独立的 Codex 账号。
桌面端保存的 API key 使用 Windows DPAPI 加密，与当前 Windows 用户绑定，不再写入 `.env`。
CLI 仍可使用环境变量和 `.env`；桌面保存的连接设置优先于环境变量。
记忆会随任务发送给已配置的模型服务。清空当前对话不会删除长期记忆。

离线验证：`python -B examples/desktop_check.py`、`python -B examples/conversations_check.py`；布局检查：`node examples/ui_layout_check.cjs`。
真实后端的界面验收：`node examples/conversations_ui_check.cjs`，使用隔离目录与本地假模型，检查切换、归档、草稿和重启后的上下文续接（需 Playwright 与 Edge）。

## Codex 执行引擎与开发工作区（0.13.0）

在「设置 → Codex 引擎」连接已安装的 `codex.exe`，使用 ChatGPT 登录或单独提供 API key，然后选择「用于新对话」。原有 OpenAI 兼容服务仍可使用，两种后端按对话保存，切换后端请新建对话。

Codex 使用本应用数据目录下独立的 `codex/`，不会读取或迁移现有 Codex 应用的登录与聊天记录。可执行文件可自动检测，也可手动指定。协议对照本机 CLI 0.173.0-alpha.4.1；版本不同导致的不可用方法会显示引擎错误。

| 功能 | 当前实现与依赖 |
|---|---|
| 流式任务 | 官方 app-server stdio；多对话同时执行、停止、补充指令、工具详情、Token 用量 |
| 计划与目标 | 只读计划模式、步骤状态、持续目标/预算、暂停/恢复、上下文整理 |
| 对话历史 | 官方线程恢复、分支、历史轮次和会话回退；回退不撤销磁盘文件 |
| 审批 | 命令、文件、权限、结构化提问、MCP 交互；等待用户答复，不自动同意 |
| 工作区 | 文件树、UTF-8 编辑、并发修改检查、Windows 换行/BOM 保留、AGENTS.md、图片/PDF/HTML 预览 |
| Git | 状态、差异、暂存/取消暂存、提交、分支、Worktree、Fetch/Pull/Push；用户点击执行 |
| 终端与审查 | 引擎沙箱下的命令、流式输出、标准输入、终止和代码审查 |
| 扩展 | Skills、Hooks、插件/市场、MCP 配置/OAuth、实验功能；取决于引擎版本及账号权限 |
| 浏览器与电脑 | 提供 Playwright MCP 配置入口；需 Node.js 和工具依赖。电脑控制需另接兼容服务，未内置 Windows 视觉驱动 |
| 本地主动任务 | 一次性/周期任务、手动运行、暂停、结果通知；仅应用运行期间执行，关闭后不会持续工作 |
| 媒体 | 已配置兼容服务的图片生成、音频文件转写、文字转语音；需自行填写该服务支持的模型名与权限 |
| 网站预览 | 沙箱 iframe 与仅监听本机的项目静态服务；不提供云托管 |

这些能力并非完整复制官方产品。官方云端任务、手机同步、Dot 云电脑及消息渠道、Sites 托管、Space 协作、宠物、实时语音和专用硬件服务尚未实现；应用的「自动化与工具 → 功能与服务依赖」逐项列出状态。扩展接入入口不代表对应服务已安装或授权。

消息支持 Markdown、表格与代码复制，使用随包携带的 Marked 17.0.5 和 DOMPurify 3.5.1；原始 HTML 被转义，不自动下载消息中的远程图片。第三方声明见 `assets/vendor/` 与应用功能面板。

打包环境：`python -m pip install -r requirements-desktop.txt`，然后执行 `python -m PyInstaller --noconfirm assistant_web.spec`。产物为 `dist/科研小助手.exe`，需要 Windows WebView2 Runtime；Codex CLI、Git、Node.js 与外部 MCP 服务不捆绑进 EXE。

验证：`examples/codex_check.py`、`examples/scheduled_tasks_check.py` 使用隔离目录和真实 stdio 测试进程验证执行与调度；`examples/features_ui_check.cjs` 通过真实 Python Bridge 与本地接口验证前后端。媒体和模型测试使用本地假服务，不能替代真实账号、云端调用和第三方连接器验收。

## 流式输出、权限模式与归档清理（0.13.2）

兼容模型的桌面回答默认请求 SSE 流式传输，逐段显示文字；工具调用的参数在接收完整后执行。已输出文字后发生断连，不会重发整个请求；界面保留片段并提示未完成。服务商忽略流式请求而返回普通 JSON 时兼容显示整段结果。多模型协作显示主答的各轮文字，审查模型的内部判定不作为答案流展示。

输入框底部的权限选项会持久保存，默认「请求批准」，运行任务期间不能切换：

- **请求批准**：兼容模型需要确认的工具逐次询问用户；Codex 使用用户审批与已设置的沙箱。
- **帮我审批**：兼容模型通过独立、无工具的模型请求审查普通项目文件写入，失败/不确定/敏感工具仍请用户确认；会产生额外模型请求。Codex 使用引擎的 `auto_review` 审批员。自动审批不是一律放行。
- **完全访问**：兼容模型文件工具允许项目之外的绝对路径，需要确认的工具不再逐次询问；Codex 使用 `danger-full-access` 与 `never` 审批策略。仍受操作系统权限限制；Codex 计划模式继续只读。该选项不会使兼容后端的 Python 工具成为安全沙箱。

「已归档 → 一键清理」先展示范围，确认后永久移除本地归档项目条目、对话、关联任务、草稿和通知，保留未归档对话。归档集合变化后需要重新确认；项目磁盘文件、共享附件和 Codex 引擎自己的历史不会删除。

新增验证：`python -B examples/stream_access_cleanup_check.py`、`node examples/stream_access_cleanup_ui_check.cjs`。后者使用真实 Python Bridge、SDK 与本地 SSE 服务验证完成前可见输出、无重复答案、权限选项和清理确认流程。

## 原生科研助手（0.15.0）

侧栏「科研助手」复用论文理解图的论文库。勾选文献，进入科研任务选择工作流、页码、问题和输出语言，先估算请求次数，再生成成果。成果支持原文证据定位、PDF/Word 另存为、打开导出文件和删除本地成果。扫描页可用 Windows OCR。检索结合 BM25、子词向量、本地 LSA 和特征重排。公式及表格的版面还原需对照 PDF 确认。

- 批量 PDF 入库、字节去重、arXiv 版本与近似文本候选，不自动覆盖或删除。
- 总结、结构解析、词项检索问答、多篇对照表、分块翻译/中英对照、综述、未来方向和写作框架。
- arXiv 官方元数据查询、最新排序、轻量推荐理由、兴趣反馈、选择下载公开 PDF；下载检查主机、跳转、体积及文件头。
- CSV 描述性统计和折线图，图表与原文证据随成果导出为原生 DOCX 或分页 PDF。绘图代码仅作为文本草稿，不任意执行。
- Word/PDF 导出无需 Office 应用；DOCX 使用可编辑段落与表格，PDF 在 Windows 使用宋体嵌入。图表为本地生成的图片。

旧 research-assistant 技能已从 `skills/` 移除，其他技能保留；旧对话中的机器注入说明在恢复时迁移，不删除用户消息。改进与能力边界见 [科研工作流说明](docs/research-workflows.md)。

验证：`python -B examples/research_workspace_check.py`、`node examples/research_workspace_ui_check.cjs`。测试使用隔离 PDF、CSV 和本地模型服务，不能替代真实模型的学术准确性验收。

## Harness 本体能力

- 切换厂商零改代码：`base_url` / `api_key` / `model` 全部由环境变量 / `.env` 驱动。
- 工具即函数：`@tool` 装饰一个带类型注解 + docstring 的函数，pydantic 自动生成 schema 并校验入参。
- 错误自愈：工具抛异常 / 参数不对 / 超时，都以清晰文本回传模型，让它自己纠错。
- 内置无副作用示例工具：时间/日期/安全计算器（`ast` 白名单求值）。
- 本地技能（Skills）：检测到 `skills/` 即自动启用，把素材库/说明书封装成模型可按需拉取的能力包。
  开箱自带 `galaxy-ui`——套用本地 **Galaxy（Uiverse.io）3800+ 组件库**做网页 UI，生成单文件 HTML 并在浏览器预览。

## 目录结构

```
Research-Assistant/
├── harness/
│   ├── config.py        # 环境变量 + .env -> HarnessConfig
│   ├── providers.py     # 厂商预设目录(各家 base_url/推荐模型) + 写 .env
│   ├── select.py        # CLI 厂商选择向导（python -m harness.select）
│   ├── tools.py         # @tool 装饰器、注册表、签名->schema、安全执行(超时/异常)
│   ├── skills.py        # 本地技能系统：SKILL.md 解析、技能清单注入、use_skill/library_* 工具
│   ├── client.py        # openai 官方 SDK -> 任意兼容 base_url 的封装
│   ├── context.py       # 上下文压缩纯逻辑：token 估算/预算/旧轮折叠/会话回顾/recall 检索（省 token）
│   ├── agent.py         # Agent：tool_calls 循环、历史管理、压缩、迭代守卫、inject_system
│   ├── team.py          # 多模型协作：主答 + 审查改进（Collaboration）
│   ├── workspace.py     # 选定工作目录 -> list_files/read_file/write_file 文件工具(带越界防护)
│   ├── builtin_tools.py # 内置工具：calculator / get_current_time / get_current_date
│   ├── cli.py           # 交互式 REPL（python -m harness.cli，/skills /skill 命令）
│   ├── gui.py           # 桌面窗口版（pythonw -m harness.gui，零第三方依赖，顶栏「技能」）
│   └── __init__.py      # 对外 API：Agent / tool / get_builtins / discover …
├── assistant_web.py    # 科研小助手桌面入口（pywebview + Edge WebView2，渲染 assets/assistant_ui.html）
├── run-assistant.bat   # 双击启动科研小助手桌面版
├── run-gui.bat         # 双击启动 tkinter 窗口版
├── assets/             # assistant_ui.html（整窗界面）+ assistant.ico（图标）
├── examples/
│   ├── quickstart.py    # 最小程序化用法（含自定义工具示例）
│   ├── self_check.py    # 离线自检：工具/schema/执行路径（无需 API key、不联网）
│   ├── skills_check.py  # 离线自检：技能系统 + galaxy-ui（发现/解析/越界防护/激活）
│   └── mock_e2e.py      # 离线端到端：本地假服务跑完整条 agent 循环（无需密钥）
├── skills/              # 本地技能目录（检测到即自动启用）
│   ├── galaxy-ui/       # 技能：用本地 Galaxy 组件库做网页 UI
│   │   ├── SKILL.md     #   说明书：何时用/素材库浏览/标准工作流/质量要求
│   │   └── references/  #   CATALOG.md(分类+风格索引) + ADAPT.md(搬运细则)
│   └── _TEMPLATE/       # 新技能模板（目录以下划线开头会被自动跳过）
├── scripts/
│   └── build_galaxy_catalog.py   # 重扫 galaxy-main -> 重写 skills/galaxy-ui 的 CATALOG.md
├── galaxy-main/         # Uiverse.io Galaxy 组件库素材（galaxy-ui 技能只读引用，MIT）
├── .env.example         # 复制为 .env 使用
├── requirements.txt
└── README.md
```

## 快速开始

> Windows 下建议用 `py -3.12`（其它平台用 `python`，下同）。

```bash
cd "D:\my harness"

# 1) 建虚拟环境并安装依赖（仅首次）
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-desktop.txt

# 2) 选厂商、只填密钥（cc-switch 式预设，自动写 .env，无需手动编辑）
#    命令行向导：
.venv\Scripts\python -m harness.select
#    或在 GUI 里点顶栏「设置」选厂商填密钥

# 3) 离线验证（无需密钥）
.venv\Scripts\python examples\self_check.py   # 工具/schema/执行路径
.venv\Scripts\python examples\skills_check.py # 技能系统 + galaxy-ui
.venv\Scripts\python examples\mock_e2e.py     # 本地假服务跑完整条 agent 循环

# 4) 启动交互界面
#    科研小助手桌面版（推荐；首次需装 pywebview，或直接双击 run-assistant.bat）：
.venv\Scripts\python -m pip install -r requirements-desktop.txt
.venv\Scripts\pythonw assistant_web.py
#    命令行版：
.venv\Scripts\python -m harness.cli
#    tkinter 桌面窗口版（零第三方依赖）：
.venv\Scripts\pythonw -m harness.gui
```

## 厂商一键接入（像 cc-switch 一样，只需填密钥）

内置多家厂商预设，每家的 `base_url` 与推荐模型都已配好，**你只需填 API key**（本地 Ollama 连密钥都不用）：

- **GUI**：打开窗口点顶栏「设置」→ 下拉选厂商 → 填密钥 → 保存并应用。保存即时生效（重建 Agent 并清空上下文），同时写入项目 `.env`，CLI 下次启动用同一份配置。
- **CLI**：运行 `python -m harness.select`，按序号选厂商 → 填密钥 → 完成。

已内置：**OpenAI / DeepSeek / 通义千问 / Kimi / 智谱 GLM / 硅基流动 / 本地 Ollama**，另加「自定义」手填任意 OpenAI 兼容端点。

**模型版本不固化，老模型保留**：设置面板的模型下拉实时调用该端点的 `GET /models`（GUI 里点「🔄 实时获取」；CLI 向导在填完 key 后自动拉取），展示**当前最新**的可用模型；**每次启动也会后台自动同步**一次（厂商上新模型无需任何操作即出现在下拉里）。下拉列表 = 实时最新 + 静态预设旧模型 + 当前已用模型 合并去重——换到前沿模型（如 `deepseek-v4-flash-1017`、`chatgpt-6-sol`）的同时，老模型仍然可选。模型框留空保存＝自动选用实时列表的第一个（即该端点当前默认的最新模型）。

面向 **agent / 多智能体协作**的模型已预置：DeepSeek 含 **`deepseek-v4-pro`（主答）+ `deepseek-v4-flash`（轻量/审查）**，其它厂商也各标了一个轻量模型用于协作里的审查角色。

对应实现：`harness/providers.py` 的 `PROVIDERS` 目录 + `apply_credentials()`（保留 .env 里的注释和其它配置项）。想加厂商，往目录里加一条 `Provider(...)` 即可。

## 多模型协作：「主答 + 审查改进」

一个任务让**两个不同模型配合**：主模型（可调工具）完整作答 → 审查模型（轻量、无工具）检验；
不通过就给出具体修改意见并打回主模型重做，最多 N 轮，直到审查通过。

- **开启**（GUI：设置面板勾选「多模型协作」，可另选审查模型；CLI：`/collab on`，`/collab off` 关闭）。
- 两个角色**共用同一厂商/同一密钥**，只是模型不同——审查建议用便宜快速的轻量模型，
  例如 DeepSeek 主答 `deepseek-v4-pro` + 审查 `deepseek-v4-flash`（厂商预设里已自动给出）。
- 状态会写入 `.env`（`COLLAB_ENABLED` / `COLLAB_CRITIC_MODEL`），单模型/协作两种模式随时切换。
- 实现：`harness/team.py` 的 `Collaboration`。主答模型 = 你当前选的模型；审查默认取该厂商的 light 模型（可用 `/collab on` 时或 GUI 里覆盖）。

```python
# 程序化用法：两模型协作完成一条任务
from harness import Collaboration, HarnessConfig
team = Collaboration(HarnessConfig.from_env())            # 审查默认同厂商轻量模型
ans = team.run("写一个快速排序并解释复杂度")                # 内部：主答→审查→(打回修改…)→通过
```

```python
# 库用法：程序里也能直接切厂商（写 .env + 同步环境变量）
from harness import apply_credentials, HarnessConfig, Agent
apply_credentials("https://api.deepseek.com/v1", "sk-xxx", "deepseek-chat")
agent = Agent(HarnessConfig.from_env())
```

## 模型调用方式：仿 DeepSeek Harness（dsh-llm）

参照 DeepSeek 官方桌面 harness（`@deepseek-ai/dsh-llm-deepseek` + `dsh-llm-retry`）的调用方式实现：

- **模型 id 直通**：请求里的模型名原样发给端点，厂商上新模型无需改代码（配合「🔄 实时获取」的 /models 同步）；
- **推理控制**：请求体注入 `thinking: {type: enabled|disabled}` 与 `output_config: {effort: off|low|high|max}`
  （默认 `enabled` + `high`，`LLM_THINKING` / `LLM_REASONING_EFFORT` 可调）；
  `auto` 模式只在 DeepSeek 端点注入——其它厂商不认识这些字段会报 400；
- **输出上限**：`LLM_MAX_TOKENS` 对应 dsh 的 `max_tokens`（0=不传，交给服务端默认）；
- **分类重试**：`RATE_LIMIT / SERVER(5xx) / TIMEOUT / TRANSPORT / EMPTY_RESPONSE` 五类错误自动重试，
  指数退避 500ms→10s + 10% 抖动（`LLM_RETRY_MAX` 控制次数），与 dsh-llm-retry normal 模式一致；
  不可重试错误（如 400 参数错）立即抛出，空响应耗尽后交还原响应而不是中断循环。

## 上下文压缩：多轮会话省 token（参考 headroom）

长会话是 token 消耗的大头：每一轮都会把**整段历史（含旧的工具输出）原样重发**，历史越积越重。
本 harness 参考 [headroom](https://github.com/headroomlabs-ai/headroom)（开源"上下文压缩层"）的思路，
内置了一层**零依赖、确定性**的压缩，默认开启：

- **旧轮折叠**：新一轮开始时，若历史估算 token 超过预算，把**更早、已完成**的轮次折成一条很短的
  「会话回顾」小结（`用户问 → 结论`，免费、不额外调用模型）；最近 1 轮全文保留、当前轮绝不动。
- **单轮中途也自动压（`CONTEXT_COMPRESS_MID=1`）**：同一问题里的多步工具调用还没跑完、但这轮历史已
  超预算时，自动折叠**更早、已被模型消费**的工具回合（只保留最近几个回合 + 正在进行的这步），
  避免一轮长任务越跑越贵甚至超窗。
- **CCR 可检索存档**：被折叠轮次 / 回合的**原文**存入会话内存档；模型拿不准早先某次工具调用的精确
  输出 / 路径 / 数字时，可调用 `recall_history(关键词)` 取回原文片段，而不是臆造。
- **只在实际省钱时折叠**：折叠不省 token（例如都是很短的轮次）会被跳过，不会越压越大。
- **前缀稳定 → 命中厂商缓存**：折叠之间已发消息保持不变，请求前缀稳定，能命中 DeepSeek / 通义 /
  Kimi / GLM 等厂商的**自动前缀 KV 缓存**（前缀相同的部分按缓存折扣价计费）。

压缩只发生在轮次边界（新一轮 user 之前）或工具回合间隙，**绝不打断进行中的工具执行**，也绝不破坏
`tool_calls ↔ tool` 配对；上一轮若因超迭代/失败留下悬空工具块，会自动愈合，保证历史始终合法。

相关配置见文末「配置项」表（`CONTEXT_*`，默认开启）。想完全回到旧行为：`CONTEXT_COMPRESS=0`。
程序化用法里 `agent.context_stats` 存有最近一次压缩统计（是否触发 / 省了多少 token），`verbose` 会打印。

> 估算器是启发式的（无外部 tokenizer），预算只是"闸门"而非精确计费；
> `CONTEXT_BUDGET_TOKENS=0` 时按模型窗口自动取值（约 55%，如 moonshot-v1-8k 会自动取更小预算）。

## 选定文件夹：让模型读写你目录里的文件

点一个文件夹，把它变成 agent 的工作区，模型就能在对话里**浏览、读取，并写入**其中的文件
（每次写入前都会先征求你的确认）——比如让它按你的要求在这个目录里生成/改写代码。所有访问都限定在该目录内：

- 顶栏「**选择文件夹…**」打开系统目录选择框；选定后模型获得完整工作区工具包：
  - `list_files(path=".", recursive=False)` —— 列出目录内容；
  - `read_file(path, max_chars=12000)` —— 读取文本文件（UTF-8，超长自动截断）；
  - `pdf_info(path)` / `pdf_extract(path, first_page, last_page)` —— 读取论文 PDF：pypdf 自动解压
    FlateDecode 压缩流、带页码标记分页抽取，`pdf_info` 还能给页数/标题/作者并识别扫描图片页
    （PDF 是二进制压缩格式，不能直接 read_file）；
  - `python_exec(code)` —— 执行一段 Python 并返回 print 输出（**执行前必须经你确认**），
    兜底数据处理/格式转换/调用第三方库等场景；
  - `write_file(path, content)` —— 把文本/代码写入文件：不存在则新建（缺失子目录自动创建），已存在则覆盖。**执行前必须经你确认**。
- **写入前确认（Claude Code 式、不弹窗）**：GUI 会把「目标路径 + 将要写入的代码」**内联展示在聊天区**，输入区上方出现确认条——三个按钮 **✔ 允许写入 / 本会话都允许 / ✘ 拒绝**；或直接像回消息一样操作：**空白回车=允许，输入理由后回车=拒绝并说明**。拒绝时你的理由会回传给模型，让它按意见改。CLI 同理会先打印内容再问 `y/n`。
- **越界防护**：`..` 逃逸、指向目录外的绝对路径、目录外符号链接都会被拒，并以错误文本回传模型。写操作只落在所选目录内、绝不删除文件。
- ⚠ `write_file` 会**覆盖同名文件**：请选一个专门的输出目录，模型只会动它选中的那个文件夹。
- 切换厂商、单模型↔协作模式后，文件夹工具会自动保持。
- CLI 等价命令：`/folder D:\某目录`（协作主模型同样可用）。

```python
# 库用法：把文件夹工具挂到任意 Agent 上
from harness import FolderWorkspace, build_folder_tools, Agent, HarnessConfig
ws = FolderWorkspace(r"D:\my project")
agent = Agent(HarnessConfig.from_env())
agent.add_tools(build_folder_tools(ws))        # 之后模型即可 list_files / read_file / write_file
ws.set_root(r"D:\another")                       # 换个目录，同一批工具自动跟随新根
```

### 命令行版（CLI）
进 CLI 后直接提问，例如：

```
你 > 现在几点了？顺便帮我算一下 sqrt(2026) 保留 4 位小数
```

会看到它自主完成「调工具 → 拿结果 → 回答」的过程（`⚙ 调用 …`），支持 `/tools`、`/config`、`/clear`、`/help`、`/exit`。

### 桌面窗口版（GUI）
基于 Python 自带的 tkinter，**零第三方依赖**。聊天界面会实时回显每一次工具调用与结果；顶栏按钮对应命令，Enter 发送、Shift/Ctrl+Enter 换行。Agent 的阻塞请求跑在后台线程，界面不会卡死。

复制粘贴：对话区（只读）**鼠标拖选 + Ctrl+C** 或 **右键菜单**（复制选中 / 复制全部 / 全选）即可复制回答；下方输入框右键可剪切/复制/粘贴；设置面板的 base_url、api_key 输入框支持右键粘贴（密钥那格还可右键「复制密钥原文」——显示的是 ••••，复制的才是真值）。

安全性：**窗口每次启动都会清空 `.env` 里已保存的 `LLM_API_KEY`**，设置面板的密钥框也每次打开都保持空白——即密钥不长期留在磁盘上，每次会话都要重新粘贴才可用（厂商/模型等其它配置不受影响）。

聊天区壁纸：设置里可换背景——预设/自定义**颜色**（深色自动切浅字）、**从文件夹选图片/GIF**（png/jpg/bmp/webp，GIF 自动播放），或 **选 mp4/avi 等视频当动态壁纸**（OpenCV 后台解码、自动循环铺满、气泡浮在画面上）。均支持任意缩放、写 `.env` 持久化、下次启动自动恢复（视频>图片>颜色）。

## 模型中途向你提问（ask_user）

不只写文件，模型在**任务中途**也能停下来问你问题——需要澄清、补充信息或在几个方案里做选择时，
它会调用 `ask_user(question, options)`：

- **GUI**：问题以内联消息出现在聊天区（`💬 模型提问：…`），带可选项提示；你在**输入框**直接回答后回车，它拿到回答继续。
- **CLI**：打印 `💬 模型提问：…` 后等你输入 `你的回答 >`。
- 单模型、协作主模型都带此能力；`options` 用 `/` 分隔仅供展示，你仍可自由输入任意答案。
- 可在问题前直接要求它先问你，例如：“写个 Python 脚本到工作目录，但**先问我**要脚本风格/技术选型，别擅自决定。”

```python
# 库用法：自定义如何应答模型提问
def my_ask(name, args):
    return input(f"模型提问：{args.get('question')} → ")   # 返回用户回答，继续任务
agent = Agent(HarnessConfig.from_env(), ask_handler=my_ask)
agent.add_tools([build_ask_tool()])
```

## 本地技能（Skills）：把素材库/说明书封装成 agent 能力包

技能 = `skills/<名字>/SKILL.md`（Markdown：`---` 前端 + 正文，可带 `references/*.md`），
本质是一份“教模型怎么做”的说明书，外加可选的一个**只读素材库**。检测到 `skills/` 目录时
CLI / GUI 每个会话都会**自动启用**：给主模型注入一份极简技能清单，并注册一批技能工具——
技能正文**只在模型需要时**通过 `use_skill` 拉取，平时不占上下文。

### 界面里怎么用

- **GUI**：顶栏多了一个「**技能**」按钮，点它把当前技能列进聊天区；要立刻预载某技能，
  输入 `/skill <名>`（如 `/skill galaxy-ui`）。启动时若检测到技能会提示。
- **CLI**：`/skills` 列出全部技能；`/skill <名>` 把某技能说明书预载进当前会话。
- 更常见的是**不需要你动手**：模型发现任务命中某个技能（如“做个好看的登录卡片”命中
  galaxy-ui）时，会自己在工具循环里调用 `use_skill` 拉取说明并照做。

自动注册的技能工具（模型可用，宿主只读）：

| 工具 | 作用 |
|---|---|
| `list_skills` | 列出已安装技能与用途 |
| `use_skill(name)` | 把某技能完整说明书（正文+参考）拉进上下文，随后按它行事 |
| `library_list_<技能>` | 只读列出该技能素材库目录（如 `library_list_galaxy_ui`） |
| `library_read_<技能>` | 只读读取该技能素材库里的文件（不会写库、不碰工作目录） |
| `preview_html(path)` | 用系统默认浏览器打开**工作目录内**的本地 HTML 预览 |

### galaxy-ui：用 3800+ Galaxy 组件做网页 UI（开箱自带）

`skills/galaxy-ui` 把仓库里的 `galaxy-main`（Uiverse.io 组件库，MIT）封装成了一个技能。
要做按钮/卡片/表单/输入框/开关/加载动画等“好看的界面”时，模型会：

1. 先看 `CATALOG.md`（自动生成的分类索引：11 类、纯 CSS / Tailwind 比例、示例文件），
   用 `library_list_galaxy_ui` / `library_read_galaxy_ui` 翻素材、读原文件；
2. 挑贴合风格的组件，按 `references/ADAPT.md` 的规则**改造合并**成**单文件自包含 HTML**；
3. 用 `write_file` 写进你选定的工作目录（写入需你确认），再调 `preview_html` 在浏览器打开预览，
   按你反馈迭代。

> 提醒：galaxy 素材库是**只读**的（`library_*` 只读工具），生成的文件落在**工作目录**。
> 做 UI 前最好先选好一个输出目录（CLI `/folder D:\...` / GUI 点“文件夹”）。

```python
# 库用法：把技能系统挂到任意 Agent（离线无副作用）
from harness import Agent, HarnessConfig, activate_skills, discover
skills = discover()                        # 扫描 skills/
agent = Agent(HarnessConfig(api_key="sk-dummy"), tools=[])
activate_skills(agent)                     # 注册技能工具 + 注入技能清单
# agent 现在带 list_skills / use_skill / library_*（preview_html 需再传 get_workspace/open_html 回调）
```

### 新增一个自己的技能

照 `skills/_TEMPLATE/` 复制一份到 `skills/<你的名字>/SKILL.md` 填好即可（下划线开头的目录会被
自动跳过，用来放模板很安全）。`SKILL.md` 前端支持：

```yaml
---
name: my-skill              # 技能名（目录名或 name）
description: 一句用途简介      # 必填，会进技能清单
when_to_use: 何时该用它        # 可选：命中它的需求信号
library: ../../my-assets     # 可选：只读素材库，相对本 SKILL.md；声明后自动生成
                             #   library_list_my_skill / library_read_my_skill 两个只读工具
version: 1                   # 可选
---
正文：教模型“什么时候用、怎么一步步做、验收标准”，细节可放 references/*.md。
```

保存后下次会话即自动出现。重扫/刷新 galaxy 的 `CATALOG.md`：
`.venv\Scripts\python scripts\build_galaxy_catalog.py`（幂等，可反复跑）。

## 厂商配置对照

编辑 `.env`（模板见 `.env.example`）。`base_url` 需保留各厂商要求的路径前缀（`/v1`、`/v4`、`compatible-mode/v1`），不能统一省略：

| 厂商 | LLM_BASE_URL | LLM_MODEL 示例 | 备注 |
|---|---|---|---|
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` | `deepseek-reasoner` 亦可 |
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` / `qwen-max` | 必须是兼容模式路径 |
| Kimi (Moonshot) | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` | |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | `glm-4-flash` | 注意是 `/v4` |
| 本地 Ollama | `http://localhost:11434/v1` | `qwen2.5:7b` | api_key 填任意占位如 `ollama` |

## 写自己的工具

任何「带类型注解 + docstring」的普通函数都能变成工具：

```python
from harness import tool

@tool   # 也支持 @tool(name="别名", description="覆盖描述")
def fetch_price(symbol: str, market: str = "CN") -> str:
    """查询某只股票的当前价格。

    Args:
        symbol (str): 股票代码，如 "600519" 或 "AAPL"。
        market (str): 市场，CN 或 US，默认 CN。
    """
    return f"{symbol}@{market} 当前价格 168.50"  # 换成真实数据源即可
```

约定：
- **必填**：有类型注解、无默认值的参数 → schema `required`；有默认值 → 可选。
- **描述**：docstring 第一段是工具描述；`Args:` 段每行 `参数名 (类型): 说明` 会挂到对应字段（Google 风格子集）。
- 返回值 `str / dict / list / pydantic 模型 / None` 都会被序列化，超过 4000 字符自动截断；抛异常会被捕获并以 `[错误] …` 文本回传模型。

在库代码里使用：

```python
from harness import Agent, get_builtins

agent = Agent(tools=[*get_builtins(), fetch_price])   # 不传 tools 则默认内置工具
agent.reset()                                          # 清空本轮历史
answer = agent.run("茅台今天多少钱？")                   # 完整跑完工具循环，返回最终文本
```

> 注意：工具在**独立线程带超时执行**（默认 30s），函数体内不要依赖线程局部状态；入参是普通值，返回要可 JSON 序列化。

## 配置项（环境变量）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `LLM_BASE_URL` | `https://api.openai.com/v1` | 任意 OpenAI 兼容端点 |
| `LLM_API_KEY` | 空 | 密钥（Ollama 填任意占位） |
| `LLM_MODEL` | `gpt-4o-mini` | 模型名 |
| `LLM_TEMPERATURE` | 不传 | 采样温度，省略则交给服务端默认 |
| `AGENT_MAX_ITERATIONS` | `40` | 单轮最多迭代步数（防死循环闸门）；论文解析/综述等长任务建议 `60~200` |
| `LLM_THINKING` | `auto` | 思考模式：`auto`=仅 DeepSeek 端点注入；`enabled`/`disabled` 全局强制 |
| `LLM_REASONING_EFFORT` | `high` | 推理力度 `off/low/high/max`（仿 dsh `output_config.effort`） |
| `LLM_MAX_TOKENS` | `0` | 每请求输出上限；`0`=不传（仿 dsh 的 max_tokens，dsh 默认 256000） |
| `LLM_RETRY_MAX` | `5` | 限流/5xx/超时/断连/空响应重试次数（仿 dsh-llm-retry normal 模式） |
| `COLLAB_ENABLED` | `0` | 是否启用「主答+审查」多模型协作 |
| `COLLAB_CRITIC_MODEL` | 该厂商 light | 协作里审查角色的模型（默认取厂商预设的轻量模型） |
| `CONTEXT_COMPRESS` | `1` | 上下文压缩总开关（0=关闭，回到"从不压缩"） |
| `CONTEXT_COMPRESS_MID` | `1` | 单轮任务中途超预算时也自动折叠更早的已消费工具回合 |
| `CONTEXT_BUDGET_TOKENS` | `0`=自动 | 历史估算 token 超此值即折叠旧轮；0=按模型窗口约 55% 自动 |
| `CONTEXT_MODE` | `gist` | 小结生成方式（现实现 gist：免费确定性折叠） |
| `CONTEXT_RECALL` | `1` | 折叠后注册 `recall_history` 取回工具（可检索折叠前原文） |
| `CONTEXT_KEEP_RECENT` | `1` | 保留最近几个"已完成"轮次的全文不折叠 |
| `SYSTEM_PROMPT` | 中文工具型人设 | 系统提示词 |
| `TOOL_TIMEOUT` | `30` | 单个工具执行超时（秒） |
| `LLM_REQUEST_TIMEOUT` | `90` | 单次请求超时（秒） |

## 设计说明与当前边界

- 普通聊天可流式输出；科研结构化任务先缓冲并校验完成结果。
- 对话历史保存在 `Agent.messages`，连续 `run()` 即多轮对话；`/clear` 或 `agent.reset()` 重开。
- 工具出错（参数校验失败 / 运行时异常 / 超时 / 未知工具名）不会中断循环，而是作为 `tool` 消息回传，模型可据此自我纠正。

已知边界（欢迎在此基础上扩展）：
- 通用对话支持主答与审查，科研工作区另有分角色协作；两者不等同于独立异构模型集群。
- 多轮会话的旧轮压缩已内置（见「上下文压缩」一节），默认开启；要观察/关闭可调 `CONTEXT_*`。
- 个别「兼容」端点的推理类模型（如部分 reasoner）返回结构特殊，可能需在 `client.py` 里微调。

## 科研小助手 · HTML 内核桌面版（assistant_web.py，推荐）

窗口用 Edge WebView2 渲染 `assets/assistant_ui.html`（galaxy-ui 组件库改编的整窗皮肤），
Python 侧复用本 harness，是一个**真能干活**的桌面研究助理：

- 干活：选工作区后获得 `list_files / read_file / write_file`（写入前会弹窗让你确认）；
- 不同模型：右上 ⚙ 设置选厂商（DeepSeek/通义/Kimi/GLM/Ollama…）粘贴 key，或填任意 OpenAI 兼容端点；
- 科研：侧栏「科研助手」；界面素材技能 `galaxy-ui` 仍可通过技能页载入；
- 上下文压缩：Agent 内建（多轮 + 单轮中途自动压缩）；
- 多模型协作：主答 + 审查改进（设置里勾选开启）。

```bash
.venv\Scripts\python -m pip install -r requirements-desktop.txt     # 首次（用 Edge WebView2，Win11 自带运行库）
.venv\Scripts\pythonw assistant_web.py        # 或双击 run-assistant.bat
```
纯浏览器打开 `assets/assistant_ui.html` 可预览界面（演示模式，不连模型）。

## 许可证

MIT，详见 [LICENSE](LICENSE)。`galaxy-main/`（Uiverse.io 组件库）及其组件同为 MIT，随仓库携带。
