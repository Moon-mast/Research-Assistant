"""Embed the checked-in browser distributions so the desktop works offline."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
target = ROOT / "assets/assistant_ui.html"
html = target.read_text(encoding="utf-8")
for ident, filename in (("marked", "marked.umd.js"), ("purify", "purify.min.js")):
    code = (ROOT / "assets/vendor" / filename).read_text(encoding="utf-8")
    code = re.sub(r"</script", r"<\/script", code, flags=re.I)
    block = '<script id="vendor-' + ident + '">\n' + code + '\n</script>'
    pattern = r'<script id="vendor-' + ident + r'">[\s\S]*?</script>'
    if re.search(pattern, html):
        html = re.sub(pattern, lambda _: block, html, count=1)
    else:
        html = (block + "\n</head>").join(html.rsplit("</head>", 1))
for script_id, filename in (
    ("research-network-script", "research_network.js"),
    ("paper-reader-script", "paper_reader.js"),
    ("paper-workspace-script", "paper_workspace.js"),
    ("research-workspace-script", "research_workspace.js"),
    ("reader-tools-script", "reader_tools.js"),
    ("parallel-reader-script", "parallel_reader.js"),
    ("layout-reader-script", "layout_reader.js"),
    ("reference-tools-script", "reference_tools.js"),
    ("chart-versions-script", "chart_versions.js"),
    ("research-radar-script", "research_radar.js"),
):
    code = (ROOT / "assets" / filename).read_text(encoding="utf-8")
    code = re.sub(r"</script", r"<\\/script", code, flags=re.I)
    block = '<script id="' + script_id + '">\n' + code + '\n</script>'
    pattern = r'<script id="' + script_id + r'">[\s\S]*?</script>'
    html = re.sub(pattern, lambda _: block, html, count=1) if re.search(pattern, html) else (block + "\n</head>").join(html.rsplit("</head>", 1))
target.write_text(html, encoding="utf-8")
print("Embedded checked-in Marked, DOMPurify and paper workbench")
