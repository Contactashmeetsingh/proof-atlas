"""Render Andy's persisted Markdown report as a readable Chinese PDF."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable, List

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    Paragraph,
    Preformatted,
    SimpleDocTemplate,
    Spacer,
)
from pypdf import PdfReader, PdfWriter

_FONT_REGULAR = "AndyCJK"
_FONT_BOLD = "AndyCJK-Bold"
_REGISTERED = False
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.+?)\s*$")
_NUMBERED_RE = re.compile(r"^\s*(\d+)[.)、]\s+(.+?)\s*$")
PDF_RENDERER_CONTRACT_VERSION = "v3-markdown-katex-chromium"


def _font_candidates() -> Iterable[tuple[Path, Path]]:
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    yield windir / "Fonts" / "msyh.ttc", windir / "Fonts" / "msyhbd.ttc"
    yield windir / "Fonts" / "simhei.ttf", windir / "Fonts" / "simhei.ttf"
    yield windir / "Fonts" / "simsun.ttc", windir / "Fonts" / "simsunb.ttf"


def _ensure_fonts() -> tuple[str, str]:
    global _REGISTERED
    if _REGISTERED:
        return _FONT_REGULAR, _FONT_BOLD

    for regular, bold in _font_candidates():
        if not regular.is_file():
            continue
        bold_path = bold if bold.is_file() else regular
        try:
            pdfmetrics.registerFont(TTFont(_FONT_REGULAR, str(regular)))
            pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(bold_path)))
            _REGISTERED = True
            return _FONT_REGULAR, _FONT_BOLD
        except Exception:
            continue

    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    _REGISTERED = True
    return "STSong-Light", "STSong-Light"


def _inline_markup(value: str) -> str:
    """Escape text and retain lightweight Markdown emphasis."""
    escaped = html.escape(str(value), quote=False)
    escaped = re.sub(r"`([^`]+)`", r"<font face='Courier'>\1</font>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", escaped)
    return escaped


def _styles() -> dict[str, ParagraphStyle]:
    regular, bold = _ensure_fonts()
    body = ParagraphStyle(
        "AndyBody",
        parent=getSampleStyleSheet()["BodyText"],
        fontName=regular,
        fontSize=10.2,
        leading=16,
        textColor=colors.HexColor("#202020"),
        spaceAfter=3.5 * mm,
        alignment=TA_LEFT,
        wordWrap="CJK",
    )
    return {
        "title": ParagraphStyle(
            "AndyTitle",
            parent=body,
            fontName=bold,
            fontSize=22,
            leading=30,
            textColor=colors.HexColor("#372A14"),
            alignment=TA_CENTER,
            spaceAfter=8 * mm,
        ),
        "h1": ParagraphStyle(
            "AndyH1",
            parent=body,
            fontName=bold,
            fontSize=16,
            leading=22,
            textColor=colors.HexColor("#72541C"),
            spaceBefore=7 * mm,
            spaceAfter=4 * mm,
        ),
        "h2": ParagraphStyle(
            "AndyH2",
            parent=body,
            fontName=bold,
            fontSize=13.2,
            leading=19,
            textColor=colors.HexColor("#4E3A18"),
            spaceBefore=5 * mm,
            spaceAfter=3 * mm,
        ),
        "h3": ParagraphStyle(
            "AndyH3",
            parent=body,
            fontName=bold,
            fontSize=11.2,
            leading=17,
            textColor=colors.HexColor("#3D321F"),
            spaceBefore=3 * mm,
            spaceAfter=2 * mm,
        ),
        "body": body,
        "bullet": ParagraphStyle(
            "AndyBullet",
            parent=body,
            leftIndent=7 * mm,
            firstLineIndent=-4 * mm,
            bulletIndent=2 * mm,
            spaceAfter=1.8 * mm,
        ),
        "code": ParagraphStyle(
            "AndyCode",
            parent=body,
            fontName=regular,
            fontSize=8.6,
            leading=12,
            leftIndent=4 * mm,
            rightIndent=4 * mm,
            borderColor=colors.HexColor("#D7C9A9"),
            borderWidth=0.5,
            borderPadding=3 * mm,
            backColor=colors.HexColor("#F7F3E9"),
            spaceBefore=2 * mm,
            spaceAfter=4 * mm,
        ),
    }


def _story(markdown: str, *, title: str) -> List[object]:
    styles = _styles()
    story: List[object] = [
        Paragraph(_inline_markup(title), styles["title"]),
        HRFlowable(
            width="100%",
            thickness=0.8,
            color=colors.HexColor("#B3914D"),
            spaceAfter=7 * mm,
        ),
    ]
    code_lines: List[str] = []
    in_code = False
    first_h1_seen = False

    def flush_code() -> None:
        nonlocal code_lines
        if code_lines:
            story.append(
                Preformatted(
                    "\n".join(code_lines),
                    styles["code"],
                    maxLineLength=100,
                )
            )
            code_lines = []

    for raw_line in str(markdown or "").replace("\r\n", "\n").split("\n"):
        line = raw_line.rstrip()
        if line.strip().startswith("```"):
            if in_code:
                flush_code()
            in_code = not in_code
            continue
        if in_code:
            code_lines.append(line)
            continue
        if not line.strip():
            story.append(Spacer(1, 1.5 * mm))
            continue
        if line.strip() == "---":
            story.append(
                HRFlowable(
                    width="100%",
                    thickness=0.5,
                    color=colors.HexColor("#D5C6A6"),
                    spaceBefore=2 * mm,
                    spaceAfter=3 * mm,
                )
            )
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            level = len(heading.group(1))
            heading_text = heading.group(2)
            if level == 1 and not first_h1_seen:
                first_h1_seen = True
                if heading_text.strip().casefold() in title.casefold():
                    continue
            style = styles["h1" if level == 1 else "h2" if level == 2 else "h3"]
            story.append(Paragraph(_inline_markup(heading_text), style))
            continue

        bullet = _BULLET_RE.match(line)
        if bullet:
            story.append(
                Paragraph(
                    "•&nbsp;&nbsp;" + _inline_markup(bullet.group(1)),
                    styles["bullet"],
                )
            )
            continue
        numbered = _NUMBERED_RE.match(line)
        if numbered:
            story.append(
                Paragraph(
                    "%s.&nbsp;&nbsp;%s"
                    % (numbered.group(1), _inline_markup(numbered.group(2))),
                    styles["bullet"],
                )
            )
            continue
        story.append(Paragraph(_inline_markup(line), styles["body"]))

    flush_code()
    return story


def _project_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _node_renderer_script() -> Path:
    return _project_root() / "frontend" / "scripts" / "render-report-html.mjs"


def renderer_dependency_mtime() -> float:
    """Return the newest mtime of the PDF renderer and its shared math rules."""
    dependencies = (
        Path(__file__),
        _node_renderer_script(),
        _project_root() / "frontend" / "src" / "lib" / "mathText.js",
        _project_root() / "frontend" / "package-lock.json",
    )
    return max(path.stat().st_mtime for path in dependencies if path.is_file())


def _chromium_candidates() -> Iterable[Path]:
    for command in ("chrome", "chrome.exe", "msedge", "msedge.exe", "chromium"):
        resolved = shutil.which(command)
        if resolved:
            yield Path(resolved)
    if os.name == "nt":
        for raw_path in (
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        ):
            yield Path(raw_path)


def _hidden_process_flags() -> int:
    return int(getattr(subprocess, "CREATE_NO_WINDOW", 0)) if os.name == "nt" else 0


def render_markdown_report_html(
    markdown: str,
    *,
    title: str = "Andy 数学研究报告",
    footer_label: str = "Andy · 可追溯数学研究报告",
) -> str:
    """Render Markdown and LaTeX to standalone, print-ready HTML."""
    node = shutil.which("node")
    script = _node_renderer_script()
    if not node or not script.is_file():
        raise RuntimeError("The local Markdown/KaTeX renderer is unavailable.")
    payload = json.dumps(
        {
            "markdown": str(markdown or ""),
            "title": title,
            "footer": footer_label,
        },
        ensure_ascii=False,
    )
    completed = subprocess.run(
        [node, str(script)],
        input=payload,
        capture_output=True,
        check=False,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        creationflags=_hidden_process_flags(),
    )
    if completed.returncode != 0 or "<!doctype html>" not in completed.stdout:
        detail = completed.stderr.strip()[-1_000:]
        raise RuntimeError("Markdown/KaTeX rendering failed: %s" % detail)
    return completed.stdout


def _render_html_pdf(html_document: str, destination: Path) -> None:
    chromium = next(
        (candidate for candidate in _chromium_candidates() if candidate.is_file()),
        None,
    )
    if chromium is None:
        raise RuntimeError("No local Chromium browser is available for PDF rendering.")

    with tempfile.TemporaryDirectory(prefix="andy-pdf-") as temporary_name:
        temporary_directory = Path(temporary_name)
        html_path = temporary_directory / "report.html"
        pdf_path = temporary_directory / "report.pdf"
        profile_path = temporary_directory / "browser-profile"
        html_path.write_text(html_document, encoding="utf-8")
        command = [
            str(chromium),
            "--headless=new",
            "--disable-extensions",
            "--disable-gpu",
            "--allow-file-access-from-files",
            "--no-pdf-header-footer",
            "--run-all-compositor-stages-before-draw",
            "--user-data-dir=%s" % profile_path,
            "--print-to-pdf=%s" % pdf_path,
            html_path.as_uri(),
        ]
        completed = subprocess.run(
            command,
            capture_output=True,
            check=False,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            creationflags=_hidden_process_flags(),
        )
        if completed.returncode != 0 or not pdf_path.is_file():
            detail = (completed.stderr or completed.stdout).strip()[-1_000:]
            raise RuntimeError("Chromium PDF rendering failed: %s" % detail)
        if pdf_path.stat().st_size < 1_000:
            raise RuntimeError("Chromium produced an empty PDF report.")
        shutil.copyfile(pdf_path, destination)


def _apply_pdf_metadata(pdf_path: Path, *, title: str) -> None:
    metadata_path = pdf_path.with_name(pdf_path.name + ".metadata")
    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.add_metadata(
        {
            "/Author": "Andy",
            "/Subject": "数学研究报告",
            "/Title": title,
        }
    )
    try:
        with metadata_path.open("wb") as stream:
            writer.write(stream)
        metadata_path.replace(pdf_path)
    finally:
        if metadata_path.exists():
            metadata_path.unlink()


def _render_reportlab_fallback(
    markdown: str,
    output_path: Path,
    *,
    title: str,
    footer_label: str,
) -> Path:
    """Keep PDF export available on hosts without Node or Chromium."""
    destination = Path(output_path).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    regular, _bold = _ensure_fonts()

    def decorate_page(canvas, document) -> None:
        canvas.saveState()
        width, _height = A4
        canvas.setStrokeColor(colors.HexColor("#D6C7A6"))
        canvas.setLineWidth(0.4)
        canvas.line(18 * mm, 13 * mm, width - 18 * mm, 13 * mm)
        canvas.setFont(regular, 8)
        canvas.setFillColor(colors.HexColor("#756A57"))
        canvas.drawString(18 * mm, 8.5 * mm, footer_label)
        canvas.drawRightString(width - 18 * mm, 8.5 * mm, "第 %d 页" % document.page)
        canvas.restoreState()

    document = SimpleDocTemplate(
        str(temporary),
        pagesize=A4,
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=19 * mm,
        bottomMargin=18 * mm,
        title=title,
        author="Andy",
        subject="数学研究报告",
    )
    try:
        document.build(
            _story(markdown, title=title),
            onFirstPage=decorate_page,
            onLaterPages=decorate_page,
        )
        temporary.replace(destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    return destination


def render_markdown_report_pdf(
    markdown: str,
    output_path: Path,
    *,
    title: str = "Andy 数学研究报告",
    footer_label: str = "Andy · 可追溯数学研究报告",
) -> Path:
    """Render a mathematical Markdown report atomically.

    The primary backend uses the same remark/KaTeX semantics as the frontend
    and prints the resulting HTML with a local Chromium browser. ReportLab is
    retained only as an availability fallback for hosts missing that runtime.
    """
    destination = Path(output_path).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    try:
        try:
            html_document = render_markdown_report_html(
                markdown,
                title=title,
                footer_label=footer_label,
            )
            _render_html_pdf(html_document, temporary)
            _apply_pdf_metadata(temporary, title=title)
            temporary.replace(destination)
            return destination
        except (OSError, RuntimeError, subprocess.SubprocessError):
            if temporary.exists():
                temporary.unlink()
            return _render_reportlab_fallback(
                markdown,
                destination,
                title=title,
                footer_label=footer_label,
            )
    finally:
        if temporary.exists():
            temporary.unlink()


__all__ = [
    "PDF_RENDERER_CONTRACT_VERSION",
    "render_markdown_report_html",
    "render_markdown_report_pdf",
    "renderer_dependency_mtime",
]
