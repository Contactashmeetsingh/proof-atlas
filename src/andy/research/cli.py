"""Command-line adapter for Andy's structured research pipeline."""

from __future__ import annotations

import argparse
import mimetypes
import sys
from pathlib import Path

from andy.research.documents import (
    MAX_DOCUMENT_BYTES,
    MAX_REFERENCE_DOCUMENTS,
    MAX_UPLOAD_TOTAL_BYTES,
    document_sha256,
    extract_document,
    extract_document_text,
    safe_upload_filename,
)
from andy.research.factory import build_research_pipeline
from andy.research.models import ReferenceDocumentInput, ResearchInput
from andy.research.pipeline import ResearchPipelineError


def _simplification_count(value: str) -> int:
    """Parse the bounded simplification budget accepted by the pipeline."""
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError("must be an integer from 0 to 5") from exc
    if not 0 <= parsed <= 5:
        raise argparse.ArgumentTypeError("must be an integer from 0 to 5")
    return parsed


def add_solve_parser(subparsers) -> argparse.ArgumentParser:
    """Register the `andy solve` command without changing existing commands."""
    parser = subparsers.add_parser(
        "solve",
        help="Solve and verify a problem, then pursue a scored research question",
    )
    parser.add_argument(
        "--problem",
        default="",
        help="Mathematical problem to solve. Optional when --file contains the problem.",
    )
    parser.add_argument(
        "--answer",
        default="",
        help="Optional supplied answer or proof for Andy to verify.",
    )
    parser.add_argument(
        "--file",
        default="",
        metavar="PATH",
        help="Optional PDF, Markdown, TeX, or plain-text source document.",
    )
    parser.add_argument(
        "--reference-file",
        action="append",
        default=[],
        metavar="PATH",
        help=(
            "Reference paper used only for literature comparison and new-question "
            "generation. Repeat up to 8 times."
        ),
    )
    parser.add_argument(
        "--project",
        default=None,
        help="Project slug used for the persisted run and report.",
    )
    parser.add_argument(
        "--instructions",
        "--prompt",
        dest="research_instructions",
        default="",
        help=(
            "Optional requirements used only while solving and verifying the "
            "original problem."
        ),
    )
    parser.add_argument(
        "--question-direction",
        default="",
        help=(
            "Optional direction prompt used only when generating, scoring, and "
            "refining Andy's new question."
        ),
    )
    parser.add_argument(
        "--target-question-difficulty",
        choices=("simple", "standard", "research"),
        default="research",
        help="Requested difficulty of Andy's new question (default: research).",
    )
    parser.add_argument(
        "--max-simplifications",
        type=_simplification_count,
        default=2,
        metavar="N",
        help="Maximum number of progressively easier research questions (0-5; default: 2).",
    )
    return parser


def _print_progress(event) -> None:
    """Render one compact pipeline progress event."""
    payload = dict(event or {})
    stage = str(payload.get("stage") or "research")
    status = str(payload.get("status") or "running")
    message = str(payload.get("message") or "").strip()
    print("[%s/%s] %s" % (stage, status, message), flush=True)


def run_solve_command(app, args) -> int:
    """Execute `andy solve` with the application's configured providers."""
    problem = str(getattr(args, "problem", "") or "").strip()
    provided_answer = str(getattr(args, "answer", "") or "").strip()
    source_path = str(getattr(args, "file", "") or "").strip()
    source_name = ""
    source_text = ""
    source_document = {}

    try:
        main_size = 0
        main_digest = ""
        if source_path:
            main_file = Path(source_path).expanduser()
            main_size = main_file.stat().st_size
            if main_size > MAX_DOCUMENT_BYTES:
                raise ValueError("The main document must not exceed 25 MiB.")
            main_content = main_file.read_bytes()
            main_digest = document_sha256(main_content)
            source_name = safe_upload_filename(main_file.name, default="main-document")
            extracted_document = extract_document(main_content, source_name)
            source_text = extracted_document.text
            source_document = extracted_document.to_dict()
            if not source_text:
                raise ValueError(
                    "The source document contains no extractable text. "
                    "For a scanned PDF, provide OCR text or pass --problem explicitly."
                )
        if not problem and not source_text:
            raise ValueError("Provide --problem or --file.")

        reference_paths = [
            str(value or "").strip()
            for value in list(getattr(args, "reference_file", []) or [])
            if str(value or "").strip()
        ]
        if len(reference_paths) > MAX_REFERENCE_DOCUMENTS:
            raise ValueError("Provide at most 8 --reference-file values.")
        reference_documents = []
        seen_digests = {main_digest} if main_digest else set()
        total_file_bytes = main_size
        for index, reference_path in enumerate(reference_paths, start=1):
            path = Path(reference_path).expanduser()
            size_bytes = path.stat().st_size
            if size_bytes > MAX_DOCUMENT_BYTES:
                raise ValueError(
                    "Reference paper %s exceeds 25 MiB." % path.name
                )
            total_file_bytes += size_bytes
            if total_file_bytes > MAX_UPLOAD_TOTAL_BYTES:
                raise ValueError(
                    "The main document and reference papers must not exceed 64 MiB in total."
                )
            content = path.read_bytes()
            digest = document_sha256(content)
            if digest in seen_digests:
                raise ValueError(
                    "Duplicate document content is not allowed: %s" % path.name
                )
            seen_digests.add(digest)
            reference_name = safe_upload_filename(
                path.name,
                default="reference-%d" % index,
            )
            reference_text = extract_document_text(content, reference_name)
            if not reference_text:
                raise ValueError(
                    "Reference paper %s contains no extractable text."
                    % path.name
                )
            reference_documents.append(
                ReferenceDocumentInput(
                    source_id="ref-%d-%s" % (index, digest[:8]),
                    name=reference_name or path.name,
                    text=reference_text,
                    size_bytes=size_bytes,
                    content_type=mimetypes.guess_type(path.name)[0] or "",
                )
            )

        pipeline = build_research_pipeline(app)
        run = pipeline.run(
            ResearchInput(
                problem=problem,
                provided_answer=provided_answer,
                source_text=source_text,
                source_name=source_name,
                source_document=source_document,
                project_slug=str(getattr(args, "project", None) or app.config.default_project),
                max_simplifications=int(getattr(args, "max_simplifications", 2)),
                research_instructions=str(
                    getattr(args, "research_instructions", "") or ""
                ).strip(),
                question_direction_prompt=str(
                    getattr(args, "question_direction", "") or ""
                ).strip(),
                target_question_difficulty=str(
                    getattr(args, "target_question_difficulty", "research")
                    or "research"
                ),
                reference_documents=reference_documents,
            ),
            progress=_print_progress,
        )
    except KeyboardInterrupt:
        print("\nAndy solve interrupted.", file=sys.stderr)
        return 130
    except (OSError, ValueError, RuntimeError, ResearchPipelineError) as exc:
        print("Andy solve failed: %s" % exc, file=sys.stderr)
        return 1

    print("Research run: %s" % run.run_id)
    print("Report: %s" % run.report_path)
    print("Record: %s" % run.record_path)
    return 0


__all__ = ["add_solve_parser", "run_solve_command"]
