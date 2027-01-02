"""FastAPI application for Andy's local research interface."""

from __future__ import annotations

import ipaddress
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import (
    FastAPI,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from andy.research.documents import (
    MAX_DOCUMENT_BYTES,
    MAX_REFERENCE_DOCUMENTS,
    MAX_RUN_MULTIPART_BYTES,
    MAX_UPLOAD_TOTAL_BYTES,
    DocumentExtractionError,
    document_sha256,
    extract_document,
    extract_document_text,
    safe_upload_filename,
)
from andy.research.factory import build_research_pipeline, lean_token_budget
from andy.research.models import (
    ReferenceDocumentInput,
    ResearchInput,
    ResearchRun,
    normalize_proof_strategy,
    normalize_target_question_difficulty,
)
from andy.research import pdf_report as pdf_report_module
from andy.research.pdf_report import render_markdown_report_pdf
from andy.research import report as research_report_module
from andy.research.report import (
    CONCISE_REPORT_CONTRACT_VERSION,
    render_concise_research_report,
)
from andy.utils import slugify
from andy.web.service import (
    ArtifactNotReady,
    ResearchRunManager,
    RunControlError,
    RunNotFound,
    public_research_record,
)


class ScoreReviewRequest(BaseModel):
    """One explicit decision at Andy's interactive scoring checkpoint."""

    action: str
    feedback: str = Field(default="", max_length=4_000)
    candidate_ids: list[str] = Field(default_factory=list, max_length=20)


class LiveGuidanceRequest(BaseModel):
    """One user-authored instruction appended to a live research run."""

    prompt: str = Field(min_length=1, max_length=4_000)


class SPAStaticFiles(StaticFiles):
    """Serve a Vite build and fall back to index.html for client routes."""

    async def get_response(self, path: str, scope):
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if (
                exc.status_code != 404
                or scope.get("method") not in {"GET", "HEAD"}
                or path.lstrip("/").startswith("api/")
            ):
                raise
            return await super().get_response("index.html", scope)
        if (
            response.status_code == 404
            and scope.get("method") in {"GET", "HEAD"}
            and not path.lstrip("/").startswith("api/")
        ):
            return await super().get_response("index.html", scope)
        return response


class RunUploadSizeLimitMiddleware:
    """Reject oversized run bodies before Starlette's multipart parser runs."""

    def __init__(self, app, *, max_bytes: int = MAX_RUN_MULTIPART_BYTES):
        self.app = app
        self.max_bytes = int(max_bytes)

    @staticmethod
    async def _reject(scope, receive, send) -> None:
        response = JSONResponse(
            {"detail": "Run upload exceeds Andy's multipart request limit."},
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        )
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send) -> None:
        if (
            scope.get("type") != "http"
            or scope.get("method") != "POST"
            or scope.get("path") != "/api/runs"
        ):
            await self.app(scope, receive, send)
            return

        headers = {
            bytes(key).lower(): bytes(value)
            for key, value in list(scope.get("headers") or [])
        }
        raw_length = headers.get(b"content-length", b"").strip()
        if raw_length:
            try:
                content_length = int(raw_length)
            except ValueError:
                content_length = -1
            if content_length < 0:
                response = JSONResponse(
                    {"detail": "Invalid Content-Length header."},
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
                await response(scope, receive, send)
                return
            if content_length > self.max_bytes:
                await self._reject(scope, receive, send)
                return

        received = 0

        class _BodyTooLarge(OSError):
            pass

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body") or b"")
                if received > self.max_bytes:
                    raise _BodyTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except _BodyTooLarge:
            await self._reject(scope, receive, send)


def _resolve_frontend_dist(dist_root: Path) -> Path:
    """Resolve the Sites/Vite client subdirectory when that layout is present."""
    client_dist = dist_root / "client"
    if (client_dist / "index.html").is_file():
        return client_dist
    return dist_root


def _default_frontend_dist() -> Path:
    dist_root = Path(__file__).resolve().parents[3] / "frontend" / "dist"
    return _resolve_frontend_dist(dist_root)


def _is_loopback_host(host: str) -> bool:
    normalized = str(host or "").strip().strip("[]").rstrip(".").casefold()
    if normalized in {"localhost", "testserver"}:
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _is_loopback_origin(origin: str) -> bool:
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and _is_loopback_host(parsed.hostname or "")


def _sse_event(event: dict) -> str:
    event_type = (
        str(event.get("run_status"))
        if event.get("stage") == "run"
        and event.get("run_status") in {"completed", "failed"}
        else "progress"
    )
    return "id: %s\nevent: %s\ndata: %s\n\n" % (
        event["id"],
        event_type,
        json.dumps(event, ensure_ascii=False, separators=(",", ":")),
    )


def create_app(
    andy_app=None,
    *,
    paths=None,
    pipeline_factory: Optional[Callable[[], object]] = None,
    default_project: str = "",
    frontend_dist: Optional[Path] = None,
) -> FastAPI:
    """Create the local Andy API with injectable, offline-testable dependencies."""
    if andy_app is None and (paths is None or pipeline_factory is None):
        from andy.app import AndyApp

        andy_app = AndyApp()
    if paths is None:
        paths = andy_app.paths
    if not default_project:
        default_project = str(
            getattr(getattr(andy_app, "config", None), "default_project", "") or "general"
        )
    default_project = slugify(default_project) or "general"

    if pipeline_factory is None:
        # Runs build their pipeline later. A wrong setting must stop the server now.
        lean_token_budget()

        def pipeline_factory():
            return build_research_pipeline(andy_app)

    manager = ResearchRunManager(
        paths=paths,
        pipeline_factory=pipeline_factory,
        default_project=default_project,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        manager.shutdown(wait=False)

    app = FastAPI(
        title="Andy Research API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.run_manager = manager
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$",
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Last-Event-ID"],
    )
    app.add_middleware(
        RunUploadSizeLimitMiddleware,
        max_bytes=MAX_RUN_MULTIPART_BYTES,
    )

    @app.middleware("http")
    async def local_request_guard(request: Request, call_next):
        if not _is_loopback_host(request.url.hostname or ""):
            return JSONResponse(
                {"detail": "Andy Web only accepts loopback hosts."},
                status_code=status.HTTP_400_BAD_REQUEST,
            )
        if request.url.path.startswith("/api/") and request.method not in {
            "GET",
            "HEAD",
            "OPTIONS",
        }:
            origin = request.headers.get("origin")
            referer = request.headers.get("referer")
            fetch_site = request.headers.get("sec-fetch-site", "").casefold()
            if (
                fetch_site == "cross-site"
                or (origin is not None and not _is_loopback_origin(origin))
                or (
                    origin is None
                    and referer is not None
                    and not _is_loopback_origin(referer)
                )
            ):
                return JSONResponse(
                    {"detail": "Cross-site requests are not allowed."},
                    status_code=status.HTTP_403_FORBIDDEN,
                )
        return await call_next(request)

    @app.get("/api/health")
    def health() -> dict:
        runs = manager.list_runs()
        return {
            "status": "ok",
            "service": "andy-web",
            "worker_count": 1,
            "active_runs": sum(
                1 for item in runs if item.get("status") in {"queued", "running"}
            ),
        }

    @app.get("/api/runs")
    def list_runs() -> list[dict]:
        return manager.list_runs()

    @app.post("/api/runs", status_code=status.HTTP_202_ACCEPTED)
    async def create_run(
        request: Request,
        problem: str = Form(default=""),
        answer: str = Form(default=""),
        mode: str = Form(default="auto"),
        project: str = Form(default=""),
        max_simplifications: int = Form(default=2),
        research_instructions: str = Form(default=""),
        question_direction_prompt: str = Form(default=""),
        target_question_difficulty: str = Form(default="research"),
        proof_strategy: str = Form(default="dag"),
        interactive_score_review: bool = Form(default=False),
        file: Optional[UploadFile] = File(default=None),
        reference_files: List[UploadFile] = File(default=[]),
    ) -> dict:
        if not 0 <= max_simplifications <= 5:
            raise HTTPException(
                status_code=422,
                detail="max_simplifications must be between 0 and 5.",
            )
        clean_mode = mode.strip() or "auto"
        if len(clean_mode) > 32:
            raise HTTPException(
                status_code=422,
                detail="mode must be at most 32 characters.",
            )
        try:
            clean_proof_strategy = normalize_proof_strategy(proof_strategy)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc
        try:
            clean_target_question_difficulty = (
                normalize_target_question_difficulty(
                    target_question_difficulty
                )
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail=str(exc),
            ) from exc

        parsed_form = await request.form()
        upload_fields = [
            (str(key), value)
            for key, value in parsed_form.multi_items()
            if isinstance(value, StarletteUploadFile)
        ]
        main_uploads = [
            value for key, value in upload_fields if key == "file"
        ]
        parsed_references = [
            value for key, value in upload_fields if key == "reference_files"
        ]
        unknown_upload_fields = sorted(
            {key for key, _value in upload_fields}
            - {"file", "reference_files"}
        )
        if len(main_uploads) > 1 or unknown_upload_fields:
            for _key, upload in upload_fields:
                await upload.close()
            if len(main_uploads) > 1:
                raise HTTPException(
                    status_code=422,
                    detail="Exactly one file field may be used for the main material.",
                )
            raise HTTPException(
                status_code=422,
                detail="Unsupported upload field: %s"
                % safe_upload_filename(unknown_upload_fields[0], default="unknown"),
            )
        if main_uploads:
            file = main_uploads[0]
        references = parsed_references or list(reference_files or [])

        source_name = ""
        source_text = ""
        source_document: Dict[str, object] = {}
        reference_documents: List[ReferenceDocumentInput] = []
        uploads = ([file] if file is not None else []) + references
        try:
            if len(references) > MAX_REFERENCE_DOCUMENTS:
                raise HTTPException(
                    status_code=422,
                    detail="At most 8 reference papers may be uploaded.",
                )

            total_bytes = 0
            seen_hashes = set()

            async def read_upload(
                upload: UploadFile,
                *,
                default_name: str,
            ) -> tuple[str, bytes, str]:
                nonlocal total_bytes
                safe_name = safe_upload_filename(
                    upload.filename or "",
                    default=default_name,
                )
                remaining = MAX_UPLOAD_TOTAL_BYTES - total_bytes
                if remaining < 0:
                    remaining = 0
                read_limit = min(MAX_DOCUMENT_BYTES, remaining) + 1
                content = await upload.read(read_limit)
                if len(content) > MAX_DOCUMENT_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="%s exceeds Andy's 25 MiB document limit." % safe_name,
                    )
                total_bytes += len(content)
                if total_bytes > MAX_UPLOAD_TOTAL_BYTES:
                    raise HTTPException(
                        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                        detail="Main material and reference papers exceed Andy's 64 MiB total limit.",
                    )
                content_type = str(upload.content_type or "").strip()[:255]
                return safe_name, content, content_type

            if file is not None:
                source_name, content, _content_type = await read_upload(
                    file,
                    default_name="upload",
                )
                digest = document_sha256(content)
                seen_hashes.add(digest)
                try:
                    extracted_document = extract_document(content, source_name)
                    source_text = extracted_document.text
                    source_document = extracted_document.to_dict()
                except (DocumentExtractionError, RuntimeError, ValueError) as exc:
                    raise HTTPException(
                        status_code=422,
                        detail="%s: %s" % (source_name, exc),
                    ) from exc

            for upload in references:
                safe_name, content, content_type = await read_upload(
                    upload,
                    default_name="reference",
                )
                digest = document_sha256(content)
                if digest in seen_hashes:
                    continue
                seen_hashes.add(digest)
                try:
                    text = extract_document_text(content, safe_name)
                except (DocumentExtractionError, RuntimeError, ValueError) as exc:
                    raise HTTPException(
                        status_code=422,
                        detail="%s: %s" % (safe_name, exc),
                    ) from exc
                reference_documents.append(
                    ReferenceDocumentInput(
                        source_id="ref-%d-%s"
                        % (len(reference_documents) + 1, digest[:8]),
                        name=safe_name,
                        text=text,
                        size_bytes=len(content),
                        content_type=content_type,
                    )
                )
        finally:
            closed = set()
            for upload in uploads:
                identity = id(upload)
                if identity in closed:
                    continue
                closed.add(identity)
                await upload.close()

        clean_problem = problem.strip()
        clean_answer = answer.strip()
        clean_instructions = research_instructions.strip()
        clean_question_direction_prompt = question_direction_prompt.strip()
        if not clean_problem and not source_text:
            raise HTTPException(
                status_code=422,
                detail="Provide problem text or an uploaded document.",
            )
        if len(clean_problem) > 200_000 or len(clean_answer) > 800_000:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="The submitted problem or answer is too large.",
            )
        if len(clean_instructions) > 20_000:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Research instructions exceed Andy's 20,000 character limit.",
            )
        if len(clean_question_direction_prompt) > 20_000:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Question direction prompt exceeds Andy's 20,000 character limit.",
            )

        project_slug = slugify(project.strip() or default_project) or default_project
        return manager.submit(
            ResearchInput(
                problem=clean_problem,
                provided_answer=clean_answer,
                source_text=source_text,
                source_name=source_name,
                source_document=source_document,
                project_slug=project_slug,
                max_simplifications=max_simplifications,
                research_instructions=clean_instructions,
                question_direction_prompt=clean_question_direction_prompt,
                target_question_difficulty=clean_target_question_difficulty,
                reference_documents=reference_documents,
                proof_strategy=clean_proof_strategy,
            ),
            mode=clean_mode,
            interactive_score_review=interactive_score_review,
        )

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        try:
            return manager.get_run(run_id)
        except RunNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.") from exc

    def control_action(action: Callable[[str], dict], run_id: str) -> dict:
        try:
            return action(run_id)
        except RunNotFound as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Run not found.",
            ) from exc
        except RunControlError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

    @app.post("/api/runs/{run_id}/pause")
    def pause_run(run_id: str) -> dict:
        return control_action(manager.pause_run, run_id)

    @app.post("/api/runs/{run_id}/resume")
    def resume_run(run_id: str) -> dict:
        return control_action(manager.resume_run, run_id)

    @app.post("/api/runs/{run_id}/retry")
    def retry_run(run_id: str) -> dict:
        return control_action(manager.retry_run, run_id)

    @app.post("/api/runs/{run_id}/guidance")
    def submit_guidance(run_id: str, request: LiveGuidanceRequest) -> dict:
        try:
            return manager.submit_guidance(
                run_id,
                prompt=request.prompt,
            )
        except RunNotFound as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Run not found.",
            ) from exc
        except RunControlError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    @app.post("/api/runs/{run_id}/score-review")
    def score_review(run_id: str, request: ScoreReviewRequest) -> dict:
        if any(len(str(item)) > 128 for item in request.candidate_ids):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="candidate_ids entries must be at most 128 characters.",
            )
        try:
            return manager.submit_score_review(
                run_id,
                action=request.action,
                feedback=request.feedback,
                candidate_ids=request.candidate_ids,
            )
        except RunNotFound as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Run not found.",
            ) from exc
        except RunControlError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(exc),
            ) from exc

    @app.get("/api/runs/{run_id}/events")
    def get_events(
        run_id: str,
        last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
    ) -> StreamingResponse:
        try:
            manager.get_run(run_id)
        except RunNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.") from exc
        try:
            cursor = max(0, int(last_event_id or 0))
        except ValueError:
            cursor = 0

        def stream():
            for batch in manager.event_batches(run_id, after_id=cursor):
                if batch is None:
                    yield ": keep-alive\n\n"
                    continue
                for event in batch:
                    yield _sse_event(event)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    def artifact(run_id: str, kind: str) -> Path:
        try:
            return manager.artifact_path(run_id, kind)
        except RunNotFound as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found.") from exc
        except ArtifactNotReady as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="The requested report is not available yet.",
            ) from exc

    def public_markdown(run_id: str) -> tuple[str, Path]:
        """Read a report while keeping private exception details server-side."""
        markdown_path = artifact(run_id, "markdown")
        record_path = artifact(run_id, "json")
        try:
            record = json.loads(record_path.read_text(encoding="utf-8"))
            # A resumed run can update its JSON checkpoint after the Markdown
            # report was first written. Refresh that derived artifact from the
            # latest persisted run instead of exporting a stale failure page.
            if record_path.stat().st_mtime > markdown_path.stat().st_mtime:
                if not isinstance(record, dict):
                    raise ValueError("The persisted research record is invalid.")
                refreshed = research_report_module.render_research_report(
                    ResearchRun.from_dict(record)
                )
                temporary_path = markdown_path.with_name(
                    markdown_path.name + ".refresh.tmp"
                )
                temporary_path.write_text(refreshed, encoding="utf-8")
                temporary_path.replace(markdown_path)
            markdown = markdown_path.read_text(encoding="utf-8")
        except (OSError, ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="The persisted research report is unreadable.",
            ) from exc
        if isinstance(record, dict) and record.get("errors"):
            marker = "## 七、运行异常"
            before, separator, _after = markdown.partition(marker)
            if separator:
                markdown = (
                    before.rstrip()
                    + "\n\n"
                    + marker
                    + "\n\n- 运行过程中发生内部错误；具体异常仅保留在本地服务器日志中。\n"
                )
        return markdown, markdown_path

    def persisted_record(run_id: str) -> tuple[dict[str, object], Path]:
        """Read one structured report record for safe derived exports."""
        path = artifact(run_id, "json")
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="The persisted research record is unreadable.",
            ) from exc
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="The persisted research record is invalid.",
            )
        return payload, path

    @app.get("/api/runs/{run_id}/report.md")
    def get_markdown_report(run_id: str) -> PlainTextResponse:
        markdown, _markdown_path = public_markdown(run_id)
        return PlainTextResponse(
            markdown,
            media_type="text/markdown; charset=utf-8",
        )

    @app.get("/api/runs/{run_id}/report.pdf")
    def get_pdf_report(run_id: str) -> FileResponse:
        markdown, markdown_path = public_markdown(run_id)
        pdf_path = markdown_path.with_suffix(".pdf")
        try:
            source_modified = markdown_path.stat().st_mtime
            pdf_modified = pdf_path.stat().st_mtime if pdf_path.is_file() else -1
            renderer_modified = pdf_report_module.renderer_dependency_mtime()
            if pdf_modified < max(source_modified, renderer_modified):
                render_markdown_report_pdf(markdown, pdf_path)
        except (OSError, RuntimeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="The PDF research report could not be generated.",
            ) from exc
        return FileResponse(
            path=pdf_path,
            media_type="application/pdf",
            filename="andy-research-report.pdf",
        )

    @app.get("/api/runs/{run_id}/report.concise.pdf")
    def get_concise_pdf_report(run_id: str) -> FileResponse:
        record, record_path = persisted_record(run_id)
        markdown_path = artifact(run_id, "markdown")
        pdf_path = markdown_path.with_name(
            markdown_path.stem + "-concise.pdf"
        )
        contract_path = pdf_path.with_name(
            pdf_path.name + ".contract-version"
        )
        try:
            source_modified = record_path.stat().st_mtime
            pdf_modified = pdf_path.stat().st_mtime if pdf_path.is_file() else -1
            renderer_modified = Path(research_report_module.__file__).stat().st_mtime
            pdf_renderer_modified = pdf_report_module.renderer_dependency_mtime()
            cached_contract = (
                contract_path.read_text(encoding="utf-8").strip()
                if contract_path.is_file()
                else ""
            )
            if (
                pdf_modified
                < max(source_modified, renderer_modified, pdf_renderer_modified)
                or cached_contract != CONCISE_REPORT_CONTRACT_VERSION
            ):
                run = ResearchRun.from_dict(record)
                concise_markdown = render_concise_research_report(run)
                render_markdown_report_pdf(
                    concise_markdown,
                    pdf_path,
                    title="Andy 数学研究精简报告",
                    footer_label="Andy · 数学研究精简报告",
                )
                temporary_contract = contract_path.with_name(
                    contract_path.name + ".tmp"
                )
                temporary_contract.write_text(
                    CONCISE_REPORT_CONTRACT_VERSION,
                    encoding="utf-8",
                )
                temporary_contract.replace(contract_path)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="The concise PDF research report could not be generated.",
            ) from exc
        return FileResponse(
            path=pdf_path,
            media_type="application/pdf",
            filename="andy-research-report-concise.pdf",
        )

    @app.get("/api/runs/{run_id}/report.json")
    def get_json_report(run_id: str) -> JSONResponse:
        payload, _path = persisted_record(run_id)
        return JSONResponse(public_research_record(payload, api_run_id=run_id))

    @app.api_route(
        "/api/{unmatched_path:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
        include_in_schema=False,
    )
    def unknown_api_route(unmatched_path: str) -> None:
        del unmatched_path
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="API route not found.")

    dist = (
        _resolve_frontend_dist(Path(frontend_dist))
        if frontend_dist is not None
        else _default_frontend_dist()
    )
    if dist.is_dir() and (dist / "index.html").is_file():
        app.mount("/", SPAStaticFiles(directory=str(dist), html=True), name="frontend")

    return app


__all__ = ["SPAStaticFiles", "create_app"]
