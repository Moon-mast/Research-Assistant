"""选定文件夹 -> 暴露为模型可用的文件工具（可读、可写入）。

用户指定一个工作目录后，模型就可以 list_files / read_file 浏览其内容，并用
write_file 把生成的代码/文本写回该目录。所有访问都限定在工作目录内：绝对路径越界、
.. 逃逸、符号链接指向目录外等都会抛错并以文本回传模型。只读工具 read 不会改动文件；
write_file 只会写入所选目录内（自动创建缺失的子目录），不会删除任何文件。
"""
from __future__ import annotations

from pathlib import Path

from .tools import Tool, make_tool

MAX_READ_CHARS = 12000       # 单次读取字符上限，防止模型把大文件全读爆
READ_RESULT_CHARS = MAX_READ_CHARS + 512  # 为续读提示预留空间，防工具层二次截断
MAX_LIST_ITEMS = 2000        # 单次列出的条目上限

NO_FOLDER_HINT = (
    "尚未选择工作目录：工具已就位但不可用。请让用户点「📁 文件夹」选择工作目录"
    "（或 CLI 输入 /folder <路径>）后再调用本工具；不要试图访问目录之外的路径。"
)


class FolderWorkspace:
    """一个可变根目录的工作区；绑定在该实例上的工具始终跟随最新 root。

    支持分离态（root=None，构造时不传路径）：工具先挂上引擎、随叫随到，
    未选目录时调用会得到 NO_FOLDER_HINT 的明确提示，而不是"工具不存在"。
    """

    def __init__(self, root: str | Path | None = None):
        self._root: Path | None = None
        self.allow_external = False
        if root is not None:
            self.set_root(root)

    def set_root(self, root: str | Path) -> None:
        p = Path(root).expanduser()
        if not p.is_dir():
            raise NotADirectoryError(f"不是可用的文件夹：{p}")
        self._root = p.resolve()

    @property
    def root(self) -> Path | None:
        return self._root

    @property
    def root_str(self) -> str:
        return str(self._root) if self._root else ""

    # ---- 内部：解析并守住边界 ----
    def _resolve(self, raw: str) -> Path:
        if self.allow_external and Path(raw).expanduser().is_absolute():
            return Path(raw).expanduser().resolve(strict=False)
        if self._root is None:
            raise ValueError(NO_FOLDER_HINT)
        p = Path(raw).expanduser()
        if not p.is_absolute():
            p = self._root / p
        target = p.resolve(strict=False)
        if self.allow_external:
            return target
        try:
            target.relative_to(self._root)
        except ValueError:
            raise ValueError(
                f"路径越界：{raw!r} 解析到 {target}，不在工作目录 {self._root} 内"
            ) from None
        return target

    # ---- 模型可调用的工具（绑定方法，root 动态跟随） ----
    def list_files(self, path: str = ".", recursive: bool = False) -> str:
        """列出文件夹内容（默认一层；recursive 则给出相对路径的完整文件树）。

        Args:
            path (str): 要列出的子目录相对路径，默认 "." 表示工作目录本身。
            recursive (bool): 是否递归列出所有子目录的文件。
        """
        target = self._resolve(path)
        if not target.is_dir():
            raise ValueError(f"{path} 不是目录")
        lines: list[str] = []

        def walk(d: Path, rel_prefix: str = "") -> None:
            try:
                entries = sorted(d.iterdir(), key=lambda x: x.name.lower())
            except PermissionError as e:
                raise ValueError(f"无权限读取 {d}") from e
            for i, child in enumerate(entries):
                if len(lines) >= MAX_LIST_ITEMS:
                    lines.append(f"...(已达 {MAX_LIST_ITEMS} 条上限，请换更小的目录)")
                    return
                name = child.name + ("/" if child.is_dir() else "")
                shown = (rel_prefix + name) if rel_prefix else name
                lines.append(shown)
                if recursive and child.is_dir():
                    walk(child, rel_prefix + child.name + "/")

        walk(target)
        if not lines:
            return "（空目录）"
        return "\n".join(lines)

    def read_file(self, path: str, max_chars: int = MAX_READ_CHARS, offset: int = 0) -> str:
        """读取工作目录内一个文本文件的内容。

        Args:
            path (str): 文件路径（相对工作目录，或以工作目录为根的绝对路径）。
            max_chars (int): 最多读取的字符数，超出会截断并注明。
            offset (int): 从第几个字符开始读取（0 开始），续读时使用上次返回的 offset。
        """
        target = self._resolve(path)
        if not target.is_file():
            raise ValueError(f"{path} 不是文件或不存在")
        if max_chars < 1:
            max_chars = MAX_READ_CHARS
        max_chars = min(max_chars, MAX_READ_CHARS)
        if offset < 0:
            raise ValueError("offset 不能小于 0")
        try:
            # 按解码后的字符分页；保留 CRLF，避免续读偏移量变化，也不一次加载整个文件。
            with target.open("r", encoding="utf-8", errors="replace", newline="") as stream:
                remaining = offset
                while remaining:
                    skipped = stream.read(min(remaining, 65536))
                    if not skipped:
                        break
                    remaining -= len(skipped)
                text = stream.read(max_chars + 1)
        except OSError as e:
            raise ValueError(f"读取失败：{e}") from None
        if len(text) > max_chars:
            text = text[:max_chars] + f"\n…[正文未读完，请用相同工具和路径、offset={offset + max_chars} 续读。]"
        return text

    def write_file(self, path: str, content: str) -> str:
        """把内容写入所选工作目录内的一个文件（不存在则新建，已存在则覆盖）。

        Args:
            path (str): 目标文件路径（相对工作目录，或以工作目录为根的绝对路径）。
            content (str): 要写入的完整内容。
        """
        target = self._resolve(path)
        if target.exists() and target.is_dir():
            raise ValueError(f"{path} 是目录，不能当作文件写入")
        content = content or ""
        if len(content) > 2_000_000:
            raise ValueError("内容过长（超过 200 万字符），请分段写入")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        except OSError as e:
            raise ValueError(f"写入失败：{e}") from None
        return f"✔ 已写入 {len(content)} 字符 -> {target}"

    def describe(self) -> str:
        return f"工作目录：{self._root}" if self._root else "工作目录：未选择"


def build_folder_tools(ws: FolderWorkspace) -> list[Tool]:
    """根据工作区生成可注入 Agent 的三个文件工具。"""
    return [
        make_tool(
            ws.list_files,
            name="list_files",
            description="列出所选工作目录（或其子目录）里的内容。路径必须在该工作目录内，默认看根目录。",
        ),
        make_tool(
            ws.read_file,
            name="read_file",
            description="读取所选工作目录内文本文件的内容（UTF-8）。路径必须在该工作目录内；长文件按返回的 offset 续读。",
            max_result_chars=READ_RESULT_CHARS,
        ),
        make_tool(
            ws.write_file,
            name="write_file",
            description="把文本/代码完整写入所选工作目录内的一个文件；文件不存在会新建（含缺失的子目录），已存在则覆盖。只能写进该工作目录内，无法删除文件。该操作需要用户确认。",
            confirm=True,
        ),
    ]


def build_workspace_tools(ws: FolderWorkspace) -> list[Tool]:
    """完整工作区能力包：文件工具 + PDF 工具（pypdf 解压 FlateDecode 流）+ 受确认门控的脚本执行。

    Agent.add_tools 按工具名去重，同一引擎上重复挂载是安全的。
    """
    from .pdf_tools import build_pdf_tools
    from .python_tools import build_python_tools
    return [*build_folder_tools(ws), *build_pdf_tools(ws), *build_python_tools()]
