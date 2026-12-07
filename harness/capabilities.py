"""Explicit feature coverage; dependencies are not reported as implemented services."""
FEATURES = [
    ("research-workspace", "原生科研助手与文档导出", "provider", "独立侧栏的证据问答/对比/翻译/综述/写作流程、arXiv 查询下载、CSV 图表及本地 PDF/Word 导出；已替代 research-assistant 技能"),
    ("paper-understanding", "论文理解图", "provider", "PDF 导入、整体总结、论证节点/关系、原文引句核对、节点流式问答与人工修正；需配置模型接入 API，暂不 OCR"),
    ("projects", "项目与持久对话", "local", "目录分组、新建、切换、搜索、置顶、重命名、项目/对话归档与恢复"),
    ("memory", "记忆与草稿", "local", "全局/项目记忆、附件文本续读、草稿和重启恢复"),
    ("providers", "兼容模型服务", "local", "OpenAI 兼容 API、密钥加密、本地模型与实时模型列表"),
    ("codex", "Codex 开源执行引擎", "codex", "独立配置目录、官方 stdio 协议、ChatGPT / API 登录"),
    ("stream", "流式消息与工具事件", "codex", "消息增量、命令输出、文件变更、调用详情"),
    ("parallel", "并行与长任务", "codex", "多个 Codex 对话同时执行，切换查看其他任务"),
    ("control", "停止与任务内补充", "codex", "请求中断、实时补充指令；以引擎完成事件确认停止"),
    ("planning", "计划与持续目标", "codex", "只读计划模式、步骤状态、显式目标、预算、暂停与恢复"),
    ("branching", "独立聊天分支", "local", "兼容模型与 Codex 对话均可创建分支，继承上下文并独立继续"),
    ("history", "历史轮次和回退", "codex", "查看历史轮次、回退会话历史（不撤销磁盘文件）"),
    ("context", "上下文管理", "codex", "Token 用量、上下文整理、压缩与官方线程恢复"),
    ("approval", "审批与用户提问", "codex", "命令/文件/权限审批，结构化问题与 MCP 交互"),
    ("sandbox", "Windows 沙箱", "codex", "读取就绪状态、用户发起配置、只读/工作区写入策略"),
    ("files", "文件编辑与预览", "local", "文件树、冲突检查、AGENTS.md、HTML 预览"),
    ("attachments", "文件和图片输入", "local", "文本/PDF/图片附件；视觉理解需要模型支持"),
    ("terminal", "命令与标准输入输出", "codex", "流式终端输出、标准输入和进程终止"),
    ("git", "Git 工作流", "local", "差异、暂存、提交、分支、Worktree、Fetch/Pull/Push"),
    ("review", "代码审查", "codex", "未提交更改、基准分支、指定提交或自定义要求"),
    ("skills", "Skills 与 Hooks", "codex", "技能发现、启用/停用、Hooks 列表和配置"),
    ("plugins", "插件与市场", "codex", "插件列表、安装/卸载、市场源管理；取决于引擎和账号支持"),
    ("mcp", "MCP 与连接", "codex", "服务配置、重载、工具状态、OAuth；连接器需自行授权"),
    ("browser", "浏览器工具", "extension", "可配置 Playwright MCP；需要 Node.js 和服务依赖"),
    ("computer", "电脑操作", "extension", "可通过兼容 MCP 电脑控制服务接入；未内置 Windows 视觉驱动"),
    ("subagents", "子智能体", "codex", "由 Codex 模型与引擎执行，工具事件显示协作进度"),
    ("schedules", "本地自动任务 / 主动职责", "local", "应用运行期间定期启动独立 Codex 任务，支持暂停、手动运行、结果通知"),
    ("notifications", "任务通知", "local", "本地完成/失败通知列表、未读标记、打开对应对话"),
    ("images", "图片生成", "provider", "使用已配置服务的图片 API；需要对应模型和 API 权限"),
    ("voice", "音频转写与语音生成", "provider", "音频文件转文字、文字转语音；不包含官方实时语音通话"),
    ("sites", "网站构建与本地预览", "local", "模型编写项目、文件编辑、隔离 HTML 预览和本机站点预览"),
    ("official-cloud", "官方云端执行、移动端与同步", "external", "依赖 OpenAI 官方服务，未在本地重建或代理"),
    ("official-dot", "官方 Dot 常驻云电脑与联系渠道", "external", "本地自动任务不等于官方 Dot 云服务；未实现其云电脑和消息渠道"),
    ("official-sites", "官方 Sites 托管 / Space 协作", "external", "未实现官方托管、共享协作和账号服务"),
    ("official-device", "官方宠物、实时语音与专用硬件", "external", "未实现官方宠物资源、实时语音服务和 Work Louder 硬件接入"),
]


class CapabilitiesMixin:
    def capabilities_list(self):
        runtime = self._codex().status()
        labels = {"local": "本地已实现", "codex": "需 Codex 引擎 / 相应权限", "provider": "需模型服务支持", "extension": "需外部工具服务", "external": "未在本地实现"}
        return {"ok": True, "items": [{"id": ident, "name": name, "dependency": kind, "status": labels[kind], "description": text} for ident, name, kind, text in FEATURES],
                "codex": runtime, "all_official_features_replicated": False}

    def third_party_notices(self):
        from pathlib import Path
        directory = Path(__file__).resolve().parent.parent / "assets/vendor"
        names = ("THIRD_PARTY_NOTICES.md", "Marked-LICENSE.md", "DOMPurify-LICENSE", "DOMPurify-LICENSE-MPL")
        return {"ok": True, "text": "\n\n".join(name + "\n" + (directory / name).read_text(encoding="utf-8") for name in names if (directory / name).is_file())}
