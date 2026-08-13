"""Safe, page-aware extraction for user-supplied research documents."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from io import BytesIO
from pathlib import Path
from typing import Dict, Iterable, List, Sequence, Tuple


SUPPORTED_TEXT_SUFFIXES = {".txt", ".md", ".tex", ".csv", ".json"}
MAX_DOCUMENT_CHARACTERS = 800_000
MAX_DOCUMENT_BYTES = 25 * 1024 * 1024
MAX_REFERENCE_DOCUMENTS = 8
MAX_UPLOAD_TOTAL_BYTES = 64 * 1024 * 1024
MAX_RUN_MULTIPART_BYTES = 66 * 1024 * 1024
ANSWER_LOCATION_WINDOW_CHARACTERS = 50_000
ANSWER_TRANSLATION_CHUNK_CHARACTERS = 12_000


class DocumentExtractionError(RuntimeError):
    """Raised when a supported document cannot yield usable research text."""


@dataclass(frozen=True)
class ExtractedPage:
    """One extracted page with stable offsets in the merged document text."""

    page_number: int
    text: str
    char_start: int = 0
    char_end: int = 0

    @classmethod
    def from_dict(cls, payload: object) -> "ExtractedPage":
        source = dict(payload or {}) if isinstance(payload, dict) else {}
        return cls(
            page_number=max(1, int(source.get("page_number", 1) or 1)),
            text=str(source.get("text") or ""),
            char_start=max(0, int(source.get("char_start", 0) or 0)),
            char_end=max(0, int(source.get("char_end", 0) or 0)),
        )


@dataclass
class ExtractedDocument:
    """A bounded source document whose page boundaries remain traceable."""

    filename: str
    suffix: str
    extraction_method: str
    text: str
    pages: List[ExtractedPage] = field(default_factory=list)
    truncated: bool = False
    original_character_count: int = 0
    sha256: str = ""

    @property
    def page_count(self) -> int:
        return len(self.pages)

    def to_dict(self) -> Dict[str, object]:
        payload = asdict(self)
        # Page payloads already contain the complete source.  Persisting the
        # merged marker text as well nearly doubles every run record and was a
        # major source of avoidable browser/server memory pressure for long
        # papers.  ``from_dict`` reconstructs it deterministically.
        payload.pop("text", None)
        payload["page_count"] = self.page_count
        return payload

    @classmethod
    def from_dict(cls, payload: object) -> "ExtractedDocument":
        source = dict(payload or {}) if isinstance(payload, dict) else {}
        pages = [
            ExtractedPage.from_dict(item)
            for item in list(source.get("pages") or [])
            if isinstance(item, dict)
        ]
        text = str(source.get("text") or "")
        if pages and not text:
            text, pages, rebuilt_truncated, rebuilt_character_count = (
                _merge_page_texts([page.text for page in pages])
            )
        else:
            rebuilt_truncated = False
            rebuilt_character_count = len(text)
        if not pages and text:
            pages = [ExtractedPage(1, text, 0, len(text))]
        return cls(
            filename=str(source.get("filename") or "upload"),
            suffix=str(source.get("suffix") or ""),
            extraction_method=str(source.get("extraction_method") or "legacy_text"),
            text=text,
            pages=pages,
            truncated=bool(source.get("truncated")) or rebuilt_truncated,
            original_character_count=max(
                rebuilt_character_count,
                len(text),
                int(source.get("original_character_count", len(text)) or len(text)),
            ),
            sha256=str(source.get("sha256") or ""),
        )


def safe_upload_filename(filename: str, *, default: str = "upload") -> str:
    """Return a bounded basename suitable for errors and persisted metadata."""
    normalized = str(filename or "").replace("\x00", "").replace("\\", "/")
    basename = normalized.rsplit("/", 1)[-1].strip()
    cleaned = "".join(
        character
        for character in basename
        if character.isprintable() and character not in {"\r", "\n", "\t"}
    ).strip(" .")
    return (cleaned or default)[:255]


def document_sha256(content: bytes) -> str:
    """Return the stable content digest used to deduplicate uploads."""
    return hashlib.sha256(content).hexdigest()


def _page_marker(page_number: int, *, start: bool) -> str:
    boundary = "START" if start else "END"
    return "[[ANDY_PAGE_%s:%04d]]" % (boundary, page_number)


def _merge_page_texts(
    page_texts: Sequence[str],
    *,
    limit: int = MAX_DOCUMENT_CHARACTERS,
) -> Tuple[str, List[ExtractedPage], bool, int]:
    """Merge pages with stable markers without silently losing truncation state."""

    clean_pages = [str(text or "").strip() for text in page_texts]
    original_character_count = sum(len(text) for text in clean_pages)
    chunks: List[str] = []
    pages: List[ExtractedPage] = []
    current_length = 0
    truncated = False
    for page_number, page_text in enumerate(clean_pages, start=1):
        prefix = ("\n\n" if chunks else "") + _page_marker(page_number, start=True) + "\n"
        suffix = "\n" + _page_marker(page_number, start=False)
        remaining = limit - current_length
        minimum = len(prefix) + len(suffix)
        if remaining <= minimum:
            truncated = True
            break
        bounded_text = page_text[: max(0, remaining - minimum)]
        if len(bounded_text) < len(page_text):
            truncated = True
        page_start = current_length + len(prefix)
        page_end = page_start + len(bounded_text)
        chunk = prefix + bounded_text + suffix
        chunks.append(chunk)
        pages.append(
            ExtractedPage(
                page_number=page_number,
                text=bounded_text,
                char_start=page_start,
                char_end=page_end,
            )
        )
        current_length += len(chunk)
        if truncated:
            break
    return "".join(chunks).strip(), pages, truncated, original_character_count


def extract_document(content: bytes, filename: str) -> ExtractedDocument:
    """Extract a bounded document while preserving PDF page boundaries."""

    if len(content) > MAX_DOCUMENT_BYTES:
        raise ValueError("Document exceeds Andy's 25 MB input limit.")
    safe_name = safe_upload_filename(filename)
    suffix = Path(safe_name).suffix.lower()
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise RuntimeError(
                "PDF support requires pypdf. Run the Andy setup script again."
            ) from exc
        try:
            reader = PdfReader(BytesIO(content))
            page_texts: List[str] = []
            for page in reader.pages:
                try:
                    page_text = page.extract_text(extraction_mode="layout") or ""
                except TypeError:
                    page_text = page.extract_text() or ""
                page_texts.append(page_text)
        except Exception as exc:
            raise DocumentExtractionError(
                "PDF 已损坏、加密，或当前解析器无法读取。"
            ) from exc
        usable_text = "".join(page_texts).strip()
        if reader.pages and len(usable_text) < max(20, len(reader.pages) * 5):
            raise DocumentExtractionError(
                "PDF 没有可用的内嵌文字层；当前版本不执行 OCR，请先对扫描件进行 OCR。"
            )
        extraction_method = "pypdf_layout"
    elif suffix in SUPPORTED_TEXT_SUFFIXES:
        page_texts = [content.decode("utf-8", errors="replace")]
        extraction_method = "utf8_text"
    else:
        raise ValueError("Unsupported document type: %s" % (suffix or "(no extension)"))

    text, pages, truncated, original_character_count = _merge_page_texts(page_texts)
    if not text or not any(page.text.strip() for page in pages):
        raise DocumentExtractionError("The document does not contain readable text.")
    return ExtractedDocument(
        filename=safe_name,
        suffix=suffix,
        extraction_method=extraction_method,
        text=text,
        pages=pages,
        truncated=truncated,
        original_character_count=original_character_count,
        sha256=document_sha256(content),
    )


def extract_document_text(content: bytes, filename: str) -> str:
    """Backward-compatible text-only wrapper around :func:`extract_document`."""

    document = extract_document(content, filename)
    if document.suffix != ".pdf" and document.pages:
        return document.pages[0].text
    return document.text


def document_from_payload(
    payload: object,
    *,
    fallback_text: str = "",
    filename: str = "upload",
) -> ExtractedDocument:
    """Rebuild a page-aware document from persisted or legacy input."""

    if isinstance(payload, ExtractedDocument):
        return payload
    if isinstance(payload, dict) and (payload.get("text") or payload.get("pages")):
        return ExtractedDocument.from_dict(payload)
    text = str(fallback_text or "").strip()
    if not text:
        return ExtractedDocument(
            filename=safe_upload_filename(filename),
            suffix=Path(filename or "").suffix.lower(),
            extraction_method="empty",
            text="",
        )
    # Legacy records did not retain page metadata. Treat the text as one page
    # rather than fabricating page numbers that did not exist at extraction time.
    return ExtractedDocument(
        filename=safe_upload_filename(filename),
        suffix=Path(filename or "").suffix.lower(),
        extraction_method="legacy_text",
        text=text,
        pages=[ExtractedPage(1, text, 0, len(text))],
        original_character_count=len(text),
        sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
    )


def iter_document_windows(
    document: ExtractedDocument,
    *,
    max_characters: int = ANSWER_LOCATION_WINDOW_CHARACTERS,
    overlap_pages: int = 1,
) -> List[Dict[str, object]]:
    """Return page-aligned locator windows with bounded one-page overlap."""

    pages = list(document.pages)
    if not pages:
        return []
    windows: List[Dict[str, object]] = []
    start_index = 0
    while start_index < len(pages):
        selected: List[ExtractedPage] = []
        length = 0
        index = start_index
        while index < len(pages):
            page = pages[index]
            rendered = "%s\n%s\n%s" % (
                _page_marker(page.page_number, start=True),
                page.text,
                _page_marker(page.page_number, start=False),
            )
            if selected and length + len(rendered) > max_characters:
                break
            selected.append(page)
            length += len(rendered)
            index += 1
            if length >= max_characters:
                break
        if not selected:
            selected = [pages[start_index]]
            index = start_index + 1
        text = "\n\n".join(
            "%s\n%s\n%s"
            % (
                _page_marker(page.page_number, start=True),
                page.text,
                _page_marker(page.page_number, start=False),
            )
            for page in selected
        )
        windows.append(
            {
                "window_id": "pages-%d-%d"
                % (selected[0].page_number, selected[-1].page_number),
                "start_page": selected[0].page_number,
                "end_page": selected[-1].page_number,
                "text": text,
            }
        )
        if index >= len(pages):
            break
        next_start = max(start_index + 1, index - max(0, overlap_pages))
        start_index = next_start
    return windows


def _page_range(
    document: ExtractedDocument,
    start_page: int,
    end_page: int,
) -> List[ExtractedPage]:
    lower = max(1, int(start_page or 1))
    upper = max(lower, int(end_page or lower))
    return [
        page
        for page in document.pages
        if lower <= page.page_number <= upper
    ]


def _find_anchor(text: str, anchor: str, *, start: int = 0) -> Tuple[int, int]:
    candidate = str(anchor or "").strip()
    if len(candidate) < 8:
        raise DocumentExtractionError("答案定位锚点过短，无法可靠核对原文边界。")
    exact = text.find(candidate, max(0, start))
    if exact >= 0:
        return exact, exact + len(candidate)
    tokens = [token for token in re.split(r"\s+", candidate) if token]
    if not tokens:
        raise DocumentExtractionError("答案定位锚点为空。")
    pattern = re.compile(r"\s+".join(re.escape(token) for token in tokens), re.IGNORECASE)
    match = pattern.search(text, max(0, start))
    if match is None:
        raise DocumentExtractionError("模型返回的答案定位锚点无法在指定 PDF 页中复核。")
    return match.start(), match.end()


def extract_located_answer(
    document: ExtractedDocument,
    *,
    start_page: int,
    end_page: int,
    start_anchor: str,
    end_anchor: str,
    supporting_page_ranges: Iterable[object] = (),
) -> Tuple[str, List[Dict[str, object]]]:
    """Deterministically slice a model-located answer from exact source pages."""

    selected = _page_range(document, start_page, end_page)
    if not selected:
        raise DocumentExtractionError("答案页码超出 PDF 的实际页数。")
    body = "\n\n".join(page.text for page in selected)
    start_index, _ = _find_anchor(body, start_anchor)
    _, end_index = _find_anchor(body, end_anchor, start=start_index)
    if end_index <= start_index:
        raise DocumentExtractionError("答案结束锚点位于开始锚点之前。")
    answer = body[start_index:end_index].strip()
    if len(answer) < 40:
        raise DocumentExtractionError("定位到的答案过短，不能作为完整证明。")

    ranges: List[Dict[str, object]] = [
        {
            "start_page": selected[0].page_number,
            "end_page": selected[-1].page_number,
            "role": "main_answer",
        }
    ]
    supporting_sections: List[str] = []
    for item in supporting_page_ranges:
        source = dict(item or {}) if isinstance(item, dict) else {}
        support_start = max(1, int(source.get("start_page", 0) or 0))
        support_end = max(support_start, int(source.get("end_page", 0) or 0))
        if support_start >= selected[0].page_number and support_end <= selected[-1].page_number:
            continue
        support_pages = _page_range(document, support_start, support_end)
        if not support_pages:
            raise DocumentExtractionError("必要前置材料的页码超出 PDF 范围。")
        reason = str(source.get("reason") or "证明直接引用的前置定义或引理").strip()
        supporting_sections.append(
            "【必要前置材料：PDF 第 %d-%d 页；%s】\n%s"
            % (
                support_pages[0].page_number,
                support_pages[-1].page_number,
                reason,
                "\n\n".join(page.text for page in support_pages),
            )
        )
        ranges.append(
            {
                "start_page": support_pages[0].page_number,
                "end_page": support_pages[-1].page_number,
                "role": "supporting_material",
                "reason": reason,
            }
        )
    if supporting_sections:
        answer = "%s\n\n%s" % ("\n\n".join(supporting_sections), answer)
    return answer, ranges


def surrounding_page_text(
    document: ExtractedDocument,
    *,
    start_page: int,
    end_page: int,
    radius: int = 1,
) -> str:
    """Return bounded neighboring pages for the completeness auditor."""

    selected = _page_range(
        document,
        max(1, int(start_page or 1) - max(0, radius)),
        int(end_page or start_page or 1) + max(0, radius),
    )
    return "\n\n".join(
        "[PDF 第 %d 页]\n%s" % (page.page_number, page.text)
        for page in selected
    )


def split_text_chunks(
    text: str,
    *,
    max_characters: int = ANSWER_TRANSLATION_CHUNK_CHARACTERS,
) -> List[str]:
    """Split long answer text on paragraph boundaries without dropping content."""

    value = str(text or "")
    if not value:
        return []
    chunks: List[str] = []
    cursor = 0
    while cursor < len(value):
        end = min(len(value), cursor + max(1_000, max_characters))
        if end < len(value):
            boundary = value.rfind("\n\n", cursor, end)
            if boundary > cursor + max_characters // 2:
                end = boundary
        chunks.append(value[cursor:end])
        cursor = end
    return chunks


def load_document(path: str) -> Tuple[str, str]:
    """Read a local document and return ``(name, extracted_text)``."""
    resolved = Path(path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(str(resolved))
    if resolved.stat().st_size > MAX_DOCUMENT_BYTES:
        raise ValueError("Document exceeds Andy's 25 MB input limit.")
    document = extract_document(resolved.read_bytes(), resolved.name)
    return resolved.name, document.text


__all__ = [
    "ANSWER_LOCATION_WINDOW_CHARACTERS",
    "ANSWER_TRANSLATION_CHUNK_CHARACTERS",
    "DocumentExtractionError",
    "ExtractedDocument",
    "ExtractedPage",
    "MAX_DOCUMENT_BYTES",
    "MAX_DOCUMENT_CHARACTERS",
    "MAX_REFERENCE_DOCUMENTS",
    "MAX_RUN_MULTIPART_BYTES",
    "MAX_UPLOAD_TOTAL_BYTES",
    "SUPPORTED_TEXT_SUFFIXES",
    "document_from_payload",
    "document_sha256",
    "extract_document",
    "extract_document_text",
    "extract_located_answer",
    "iter_document_windows",
    "load_document",
    "safe_upload_filename",
    "split_text_chunks",
    "surrounding_page_text",
]
