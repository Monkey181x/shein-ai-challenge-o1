#!/usr/bin/env python3
"""Reproducible Markdown -> HTML -> PDF renderer for M4 reports (pure stdlib + headless Chrome + macOS PDFKit check)."""

import argparse
import hashlib
import html
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import generate_m4_charts

CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
ASSETS_DIR = ROOT / "data" / "logs" / "m4_assets"

CSS = """
@page {
  size: A4 portrait;
  margin: 9.5mm 11.5mm 10mm 11.5mm;
  @top-left {
    content: "SHEIN AI 创新挑战赛 · O1 爆品早知道（队伍：Monkey）";
    font-family: 'PingFang SC', 'Hiragino Sans GB', sans-serif;
    font-size: 7.5pt;
    color: #627D98;
  }
  @bottom-center {
    content: "第 " counter(page) " / " counter(pages) " 页";
    font-family: 'PingFang SC', 'Hiragino Sans GB', sans-serif;
    font-size: 7.8pt;
    color: #486581;
  }
}
@page :first {
  @top-left { content: none; }
}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  font-family: 'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', -apple-system, BlinkMacSystemFont, sans-serif;
  font-size: 8.05pt;
  line-height: 1.38;
  color: #102A43;
  background: #FFFFFF;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}
.page-break {
  page-break-before: always;
  break-before: page;
  height: 0;
}
.doc-banner {
  background: linear-gradient(135deg, #102A43 0%, #1B3A57 70%, #0E7C7B 100%);
  color: #FFFFFF;
  padding: 8px 13px;
  border-radius: 6px;
  margin-bottom: 7px;
}
.doc-banner h1 {
  margin: 0;
  padding: 0;
  border: none;
  color: #FFFFFF;
  font-size: 13.8pt;
  letter-spacing: 0.4px;
}
.doc-banner .subtitle {
  margin-top: 2.5px;
  font-size: 8pt;
  color: #D9E2EC;
}
h1 {
  font-size: 11.5pt;
  font-weight: 700;
  color: #102A43;
  margin: 5.5px 0 3.5px 0;
  padding-bottom: 2.5px;
  border-bottom: 2px solid #0E7C7B;
  page-break-after: avoid;
  break-after: avoid;
}
h2 {
  font-size: 9.3pt;
  font-weight: 700;
  color: #102A43;
  margin: 5.5px 0 2.5px 0;
  padding-left: 6.5px;
  border-left: 3px solid #0E7C7B;
  page-break-after: avoid;
  break-after: avoid;
}
h3 {
  font-size: 8.7pt;
  font-weight: 700;
  color: #243B53;
  margin: 4.5px 0 2px 0;
  page-break-after: avoid;
  break-after: avoid;
}
p {
  margin: 2.2px 0 3.4px 0;
  text-align: justify;
}
ul, ol {
  margin: 2px 0 3.8px 0;
  padding-left: 16px;
}
li {
  margin: 1.2px 0;
  text-align: justify;
}
strong { color: #0B1F33; }
code {
  font-family: 'Menlo', 'SF Mono', 'Consolas', monospace;
  font-size: 7.5pt;
  background: #F0F4F8;
  color: #102A43;
  padding: 0.6px 3px;
  border-radius: 3px;
  word-break: normal;
  overflow-wrap: break-word;
}
code.hash {
  font-size: 6.7pt;
  word-break: break-all;
}
th code {
  background: rgba(255, 255, 255, 0.18);
  color: #FFFFFF;
}
pre {
  background: #F7F9FC;
  border: 1px solid #D9E2EC;
  border-left: 3px solid #2563EB;
  border-radius: 4px;
  padding: 4.5px 8px;
  margin: 3.5px 0 4.5px 0;
  overflow-x: hidden;
  white-space: pre-wrap;
  word-break: break-all;
  page-break-inside: avoid;
  break-inside: avoid;
}
pre code {
  background: transparent;
  padding: 0;
  font-size: 7.3pt;
  line-height: 1.36;
}
table {
  width: 100%;
  border-collapse: collapse;
  margin: 3px 0 4.5px 0;
  font-size: 7.2pt;
  line-height: 1.30;
  table-layout: auto;
  page-break-inside: avoid;
  break-inside: avoid;
}
table.allow-split {
  page-break-inside: auto;
  break-inside: auto;
}
thead { display: table-header-group; }
tr { page-break-inside: avoid; break-inside: avoid; }
th {
  background: #102A43;
  color: #FFFFFF;
  font-weight: 600;
  padding: 3px 4.8px;
  text-align: left;
  border: 1px solid #102A43;
  vertical-align: middle;
}
td {
  padding: 2.6px 4.8px;
  border: 1px solid #CBD5E1;
  vertical-align: top;
  word-break: break-word;
}
table.kv th:first-child, table.kv td:first-child {
  width: 120px;
  font-weight: 600;
}
td.date-col, th.date-col {
  white-space: nowrap;
  width: 66px;
}
td.role-col, th.role-col {
  width: 68px;
}
td.status-col, th.status-col {
  white-space: nowrap;
  width: 54px;
}
tbody tr:nth-child(even) {
  background: #F8FAFC;
}
th.num { text-align: right; }
td.num { text-align: right; white-space: nowrap; }
td.ctr, th.ctr { text-align: center; }
figure {
  margin: 3.5px 0 4.5px 0;
  padding: 0;
  text-align: center;
  page-break-inside: avoid;
  break-inside: avoid;
}
figure svg {
  width: 100%;
  max-height: 230px;
  height: auto;
  display: block;
  margin: 0 auto;
}
figcaption {
  font-size: 7.7pt;
  color: #486581;
  margin-top: 3px;
  font-weight: 600;
}
hr {
  border: none;
  border-top: 1px solid #D9E2EC;
  margin: 7px 0;
}
"""


def _render_inline(text, base_dir):
    # Preserve explicit <br> tags and code spans via placeholders so **bold** can span `code` cleanly
    token_br = "ZZZBRTOKENZZZ"
    text = re.sub(r"<br\s*/?>", token_br, text, flags=re.I)
    codes = []

    def _hold_code(match):
        idx = len(codes)
        raw_code = match.group(1)
        cls = ' class="hash"' if re.fullmatch(r"[0-9a-f]{24,64}", raw_code) else ""
        codes.append(f"<code{cls}>{html.escape(raw_code)}</code>")
        return f"ZZZCODE{idx}ZZZ"

    held = re.sub(r"`([^`]+)`", _hold_code, text)
    rendered = _render_inline_plain(held)
    for idx, code_html in enumerate(codes):
        rendered = rendered.replace(f"ZZZCODE{idx}ZZZ", code_html)
    return rendered.replace(token_br, "<br/>")


def _render_inline_plain(segment):
    esc = html.escape(segment)
    # Links [label](url) -> label (clean text for print)
    esc = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1", esc)
    # Bold **...**
    esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
    # Italic *...*
    esc = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", esc)
    return esc


def _parse_table_row(line):
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    cells = []
    buf = []
    in_code = False
    i = 0
    while i < len(stripped):
        ch = stripped[i]
        if ch == "\\" and i + 1 < len(stripped) and stripped[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            buf.append(ch)
        elif ch == "|" and not in_code:
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def _is_sep_row(line):
    cells = _parse_table_row(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", c) for c in cells)


def _col_alignments(sep_line):
    aligns = []
    for c in _parse_table_row(sep_line):
        if c.startswith(":") and c.endswith(":"):
            aligns.append("ctr")
        elif c.endswith(":"):
            aligns.append("num")
        else:
            aligns.append("")
    return aligns


def md_to_html(md_text, base_dir, banner_subtitle=None):
    lines = md_text.splitlines()
    html_parts = []
    i = 0
    first_h1 = True
    n = len(lines)

    while i < n:
        raw = lines[i]
        stripped = raw.strip()

        if not stripped:
            i += 1
            continue

        if stripped == "<!-- pagebreak -->":
            html_parts.append('<div class="page-break"></div>')
            i += 1
            continue

        if stripped == "---":
            html_parts.append("<hr/>")
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1
            code_body = html.escape("\n".join(code_lines))
            html_parts.append(f'<pre><code class="lang-{html.escape(lang)}">{code_body}</code></pre>')
            continue

        # Image / SVG figure: ![caption](path)
        img_m = re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", stripped)
        if img_m:
            cap, rel = img_m.group(1), img_m.group(2)
            asset_path = (base_dir / rel).resolve()
            if asset_path.suffix.lower() == ".svg" and asset_path.exists():
                svg_content = asset_path.read_text(encoding="utf-8")
                html_parts.append(f"<figure>{svg_content}<figcaption>{html.escape(cap)}</figcaption></figure>")
            else:
                html_parts.append(f'<figure><img src="{asset_path.as_uri()}" style="max-width:100%"/><figcaption>{html.escape(cap)}</figcaption></figure>')
            i += 1
            continue

        # Headings
        h_m = re.match(r"^(#{1,3})\s+(.*)$", stripped)
        if h_m:
            level = len(h_m.group(1))
            title_html = _render_inline(h_m.group(2).strip(), base_dir)
            if level == 1 and first_h1 and banner_subtitle:
                html_parts.append(
                    f'<div class="doc-banner"><h1>{title_html}</h1>'
                    f'<div class="subtitle">{html.escape(banner_subtitle)}</div></div>'
                )
                first_h1 = False
            else:
                html_parts.append(f"<h{level}>{title_html}</h{level}>")
                if level == 1:
                    first_h1 = False
            i += 1
            continue

        # Markdown Table
        if "|" in stripped and i + 1 < n and _is_sep_row(lines[i + 1]):
            headers = _parse_table_row(raw)
            aligns = _col_alignments(lines[i + 1])
            i += 2
            rows = []
            while i < n and "|" in lines[i] and lines[i].strip():
                rows.append(_parse_table_row(lines[i]))
                i += 1
            classes = []
            if len(rows) >= 8:
                classes.append("allow-split")
            if len(headers) == 2 and headers[0] in {"项目", "问题"}:
                classes.append("kv")
            tbl_cls = f' class="{" ".join(classes)}"' if classes else ""
            col_classes = []
            for idx, h in enumerate(headers):
                cls_list = []
                if idx < len(aligns) and aligns[idx]:
                    cls_list.append(aligns[idx])
                if h == "日期":
                    cls_list.append("date-col")
                elif h == "环节":
                    cls_list.append("role-col")
                elif h == "处理结果":
                    cls_list.append("status-col")
                col_classes.append(" ".join(cls_list))
            ths = "".join(
                f'<th class="{col_classes[idx]}">{_render_inline(h, base_dir)}</th>'
                for idx, h in enumerate(headers)
            )
            body_rows = []
            for r in rows:
                tds = "".join(
                    f'<td class="{col_classes[idx] if idx < len(col_classes) else ""}">{_render_inline(c, base_dir)}</td>'
                    for idx, c in enumerate(r)
                )
                body_rows.append(f"<tr>{tds}</tr>")
            html_parts.append(
                f"<table{tbl_cls}><thead><tr>{ths}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>"
            )
            continue

        # Unordered list
        if re.match(r"^[-*]\s+", stripped):
            items = []
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                item_txt = re.sub(r"^[-*]\s+", "", lines[i].strip())
                items.append(f"<li>{_render_inline(item_txt, base_dir)}</li>")
                i += 1
            html_parts.append(f"<ul>{''.join(items)}</ul>")
            continue

        # Ordered list
        if re.match(r"^\d+\.\s+", stripped):
            items = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                item_txt = re.sub(r"^\d+\.\s+", "", lines[i].strip())
                items.append(f"<li>{_render_inline(item_txt, base_dir)}</li>")
                i += 1
            html_parts.append(f"<ol>{''.join(items)}</ol>")
            continue

        # Paragraph
        para_lines = [stripped]
        i += 1
        while (
            i < n
            and lines[i].strip()
            and not lines[i].strip().startswith(("#", "```", "<!--", "---", "|", "- ", "* "))
            and not re.match(r"^\d+\.\s+", lines[i].strip())
            and not re.fullmatch(r"!\[([^\]]*)\]\(([^)]+)\)", lines[i].strip())
        ):
            para_lines.append(lines[i].strip())
            i += 1
        html_parts.append(f"<p>{_render_inline(' '.join(para_lines), base_dir)}</p>")

    return "\n".join(html_parts)


def render_pdf(md_path: Path, pdf_path: Path, title: str, banner_subtitle: str, extra_css: str = ""):
    if not CHROME.exists():
        raise RuntimeError(f"Google Chrome not found at {CHROME}")
    md_text = md_path.read_text(encoding="utf-8")
    body = md_to_html(md_text, md_path.parent, banner_subtitle=banner_subtitle)
    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8"/>
  <title>{html.escape(title)}</title>
  <style>{CSS}\n{extra_css}</style>
</head>
<body>
{body}
</body>
</html>
"""
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    html_out = ASSETS_DIR / (pdf_path.stem + ".html")
    html_out.write_text(doc, encoding="utf-8")
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as prof:
        cmd = [
            str(CHROME),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--disable-extensions",
            f"--user-data-dir={prof}",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            html_out.as_uri(),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0 or not pdf_path.exists():
            raise RuntimeError(f"Chrome print-to-pdf failed ({res.returncode}): {res.stderr}")
    return pdf_path


def inspect_pdf_and_render_pngs(pdf_path: Path, preview_dir: Path = None):
    swift_code = r"""
import Foundation
import PDFKit
import AppKit

let args = CommandLine.arguments
let pdfURL = URL(fileURLWithPath: args[1])
let outDir = args.count > 2 ? args[2] : ""
guard let doc = PDFDocument(url: pdfURL) else {
    fputs("Failed to open PDF\n", stderr)
    exit(1)
}
let count = doc.pageCount
var sizes: [[Double]] = []
for idx in 0..<count {
    if let page = doc.page(at: idx) {
        let box = page.bounds(for: .mediaBox)
        sizes.append([Double(box.width), Double(box.height)])
        if !outDir.isEmpty {
            let scale: CGFloat = 1.6
            let w = Int(box.width * scale)
            let h = Int(box.height * scale)
            let rep = NSBitmapImageRep(
                bitmapDataPlanes: nil, pixelsWide: w, pixelsHigh: h,
                bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0
            )!
            NSGraphicsContext.saveGraphicsState()
            let ctx = NSGraphicsContext(bitmapImageRep: rep)!
            NSGraphicsContext.current = ctx
            ctx.cgContext.setFillColor(NSColor.white.cgColor)
            ctx.cgContext.fill(CGRect(x: 0, y: 0, width: w, height: h))
            ctx.cgContext.scaleBy(x: scale, y: scale)
            page.draw(with: .mediaBox, to: ctx.cgContext)
            NSGraphicsContext.restoreGraphicsState()
            if let png = rep.representation(using: .png, properties: [:]) {
                let fn = String(format: "%@/page_%02d.png", outDir, idx + 1)
                try png.write(to: URL(fileURLWithPath: fn))
            }
        }
    }
}
let obj: [String: Any] = ["page_count": count, "sizes_pt": sizes]
let data = try JSONSerialization.data(withJSONObject: obj)
print(String(data: data, encoding: .utf8)!)
"""
    cmd = ["swift", "-", str(pdf_path)]
    if preview_dir is not None:
        preview_dir.mkdir(parents=True, exist_ok=True)
        for old in preview_dir.glob("page_*.png"):
            old.unlink()
        cmd.append(str(preview_dir))
    res = subprocess.run(cmd, input=swift_code, capture_output=True, text=True, check=True)
    return json.loads(res.stdout.strip())


def sha256_file(path: Path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", choices=("all", "report", "ai-log"), default="all")
    parser.add_argument("--preview", action="store_true", help="also render per-page PNG previews to data/logs/m4_assets/")
    args = parser.parse_args()

    generate_m4_charts.generate_all(ASSETS_DIR)
    results = {}

    if args.only in ("all", "report"):
        pdf = render_pdf(
            ROOT / "docs" / "O1_方案报告.md",
            ROOT / "docs" / "O1_方案报告.pdf",
            title="SHEIN AI 创新挑战赛 · O1 爆品早知道 方案报告（Monkey）",
            banner_subtitle="队伍：Monkey（1 人全栈） ｜ 冻结主模型：light-pair-p85（m2-light-pair-p85-v1） ｜ 含附M 选品审核 Copilot 与 H1/H2 双定量证伪",
        )
        info = inspect_pdf_and_render_pngs(
            pdf, ASSETS_DIR / "preview_report" if args.preview else None
        )
        results["O1_方案报告.pdf"] = {
            "path": str(pdf),
            "bytes": pdf.stat().st_size,
            "sha256": sha256_file(pdf),
            **info,
        }
        if info["page_count"] > 10:
            print(json.dumps(results, ensure_ascii=False, indent=2))
            raise SystemExit(f"ERROR: O1_方案报告.pdf has {info['page_count']} pages (> 10 limit)!")

    if args.only in ("all", "ai-log") and (ROOT / "docs" / "AI协作记录.md").exists():
        pdf = render_pdf(
            ROOT / "docs" / "AI协作记录.md",
            ROOT / "docs" / "AI协作记录.pdf",
            title="SHEIN AI 创新挑战赛 · AI 协作记录（Monkey）",
            banner_subtitle="队伍：Monkey ｜ 赛题：O1 爆品早知道（含附M Copilot） ｜ 如实记录分工、用量、时间线与 4 项核心纠错证伪",
            extra_css="@page { @top-left { content: 'SHEIN AI 创新挑战赛 · AI 协作记录（队伍：Monkey）'; } }",
        )
        info = inspect_pdf_and_render_pngs(
            pdf, ASSETS_DIR / "preview_ai_log" if args.preview else None
        )
        results["AI协作记录.pdf"] = {
            "path": str(pdf),
            "bytes": pdf.stat().st_size,
            "sha256": sha256_file(pdf),
            **info,
        }

    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
