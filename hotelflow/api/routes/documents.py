"""Policy documents and the coverage check (SPEC §7.1, §7.4, §8; BR-61, BR-62; AC-12, AC-17).

* ``POST /documents``: the PDF (multipart field ``file``) is registered as ``uploaded`` (stage
  1) and stages 2–10 run as a background job after the response (``rag.ingest.process_pdf``,
  incl. the coverage check). The manager watches the status in the list (live over the
  WebSocket). The same bytes as a live document are answered at once with ``duplicate: true``
  and nothing is stored (AC-17).
* ``POST /documents/{id}/archive``: a live (``ready``) document stops being used by the agent:
  status ``superseded``, so retrieval skips it (SPEC §7.2 filters ``ready``) and the same file
  can be uploaded again later. The coverage check re-runs in the background (BR-61).
* ``GET/PUT /documents/coverage``: the checklist, and the manager's answers → manager FAQ
  document → re-check (``rag.coverage.save_manager_answers``, BR-62). PUT waits for the result.
"""

from __future__ import annotations

import logging
import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile
from sqlalchemy import select

from hotelflow.api import views
from hotelflow.api.deps import EngineDep, ManagerDep, get_gateway
from hotelflow.api.errors import ApiError
from hotelflow.api.routes.manager import audit
from hotelflow.api.schemas_manager import (
    CoverageAnswers,
    CoverageItem,
    DocumentOut,
    UploadResult,
)
from hotelflow.db.models import CoverageCheck, Document
from hotelflow.db.session import tenant_session
from hotelflow.llm.gateway import LLMGateway
from hotelflow.rag import coverage, ingest
from hotelflow.rag.embed import default_embedder
from hotelflow.tools.context import ToolContext

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/{hotel}/documents", tags=["documents"])
GatewayDep = Annotated[LLMGateway, Depends(get_gateway)]
LIVE = ("processing", "ready")


def _ctx(staff: ManagerDep) -> ToolContext:
    return ToolContext(hotel_id=staff.hotel_id, role="manager", channel="manager")


@router.get("", response_model=list[DocumentOut])
def list_documents(staff: ManagerDep, engine: EngineDep) -> list[DocumentOut]:
    with tenant_session(staff.hotel_id, engine) as s:
        rows = s.scalars(
            select(Document)
            .where(Document.hotel_id == staff.hotel_id)
            .order_by(Document.uploaded_at.desc())
        ).all()
        return [views.document_out(d) for d in rows]


def run_ingestion(
    ctx: ToolContext, doc_id: uuid.UUID, data: bytes, engine: object, gw: object
) -> None:
    """Background job: stages 2–10. Failures end as ``failed`` rows with a reason (§7.1)."""
    try:
        ingest.process_pdf(
            ctx,
            doc_id,
            data,
            embedder=default_embedder(),
            engine=engine,  # type: ignore[arg-type]
            tagger=gw,  # type: ignore[arg-type]
            coverage_gateway=gw,  # type: ignore[arg-type]
        )
    except Exception:  # the row is already failed by process_pdf; log anything else
        log.exception("ingestion job failed for document %s", doc_id)


@router.post(
    "",
    response_model=UploadResult,
    status_code=202,
)
def upload_document(
    file: Annotated[UploadFile, File()],
    staff: ManagerDep,
    engine: EngineDep,
    gateway: GatewayDep,
    background: BackgroundTasks,
) -> UploadResult:
    data = file.file.read(ingest.MAX_PDF_BYTES + 1)
    if len(data) > ingest.MAX_PDF_BYTES:
        raise ApiError(413, "file_too_large", ingest.MSG_TOO_LARGE)
    filename = (file.filename or "policy.pdf").replace("/", "_").replace("\\", "_")[-120:]
    ctx = _ctx(staff)
    digest = ingest.content_hash(data)
    with tenant_session(staff.hotel_id, engine) as s:
        live = s.scalars(
            select(Document).where(
                Document.hotel_id == staff.hotel_id,
                Document.content_hash == digest,
                Document.status.in_(LIVE),
            )
        ).first()
        if live is not None:  # AC-17: the same file is skipped
            return UploadResult(document=views.document_out(live), duplicate=True)
    doc_id, _ = ingest.register_upload(ctx, filename=filename, kind="policy_pdf", engine=engine)
    with tenant_session(staff.hotel_id, engine) as s:
        doc = s.scalars(
            select(Document).where(Document.hotel_id == staff.hotel_id, Document.id == doc_id)
        ).one()
        audit(s, staff, "document.upload", "document", doc.id, {"filename": filename})
        result = UploadResult(document=views.document_out(doc), duplicate=False)
    # Ingestion starts only once the audit row is saved (SEC-09): if that write fails, the new
    # row stays "uploaded" and never goes live.
    background.add_task(run_ingestion, ctx, doc_id, data, engine, gateway)
    return result


def run_coverage(ctx: ToolContext, engine: object, gw: object) -> None:
    try:
        coverage.run_coverage_check(
            ctx,
            gateway=gw,  # type: ignore[arg-type]
            embedder=default_embedder(),
            engine=engine,  # type: ignore[arg-type]
        )
    except Exception:
        log.exception("coverage re-check failed")


@router.post("/{document_id}/archive", response_model=DocumentOut)
def archive_document(
    document_id: uuid.UUID,
    staff: ManagerDep,
    engine: EngineDep,
    gateway: GatewayDep,
    background: BackgroundTasks,
) -> DocumentOut:
    with tenant_session(staff.hotel_id, engine) as s:
        doc = s.scalars(
            select(Document)
            .where(Document.hotel_id == staff.hotel_id, Document.id == document_id)
            .with_for_update()
        ).one_or_none()
        if doc is None:
            raise ApiError(404, "not_found", "Not found.")
        if doc.status != "ready":
            raise ApiError(409, "invalid_status", "Only a live document can be archived.")
        doc.status = "superseded"
        audit(s, staff, "document.archive", "document", doc.id, {"filename": doc.filename})
        s.flush()
        out = views.document_out(doc)
    background.add_task(run_coverage, _ctx(staff), engine, gateway)
    return out


def _coverage_items(staff: ManagerDep, engine: EngineDep) -> list[CoverageItem]:
    with tenant_session(staff.hotel_id, engine) as s:
        rows = s.scalars(
            select(CoverageCheck)
            .where(CoverageCheck.hotel_id == staff.hotel_id)
            .order_by(CoverageCheck.question_key)
        ).all()
        return [CoverageItem.model_validate(r, from_attributes=True) for r in rows]


@router.get("/coverage", response_model=list[CoverageItem])
def get_coverage(staff: ManagerDep, engine: EngineDep) -> list[CoverageItem]:
    return _coverage_items(staff, engine)


@router.put("/coverage", response_model=list[CoverageItem])
def save_coverage(
    body: CoverageAnswers, staff: ManagerDep, engine: EngineDep, gateway: GatewayDep
) -> list[CoverageItem]:
    answers = {a.question_key: a.answer for a in body.answers}
    known = {q.key for q in coverage.checklist()}
    if set(answers) - known:
        raise ApiError(422, "invalid_request", "Unknown checklist question.")
    coverage.save_manager_answers(
        _ctx(staff), answers, gateway=gateway, embedder=default_embedder(), engine=engine
    )
    with tenant_session(staff.hotel_id, engine) as s:
        audit(s, staff, "coverage.answers", "coverage_checks", None, {"keys": sorted(answers)})
    return _coverage_items(staff, engine)
