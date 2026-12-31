from io import BytesIO
import asyncio
import hashlib
import logging
import uuid as _uuid_module
import redis
from elasticsearch import Elasticsearch
from fastapi import Depends, FastAPI, File, HTTPException, Query, Request, UploadFile, Form
from fastapi.responses import FileResponse, JSONResponse
from minio import Minio
from neo4j import GraphDatabase
import json
import os
import time
import uuid
import cv2
import numpy as np
import faiss
from pathlib import Path
from deepface import DeepFace
import zipfile
import tempfile
import re
from typing import Optional
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from config import (
    BUCKET_NAME,
    CORS_ORIGINS,
    JWT_SECRET,
    VOICEPRINT_CALIBRATION_FILE,
    VOICEPRINT_ENABLED,
    MAX_REQUEST_BYTES,
    assert_production_safe,
    assert_police_safe,
    ELASTICSEARCH_URL,
    ES_AUTH_KWARGS,
    MINIO_ACCESS_KEY,
    MINIO_ENDPOINT,
    MINIO_SECRET_KEY,
    MINIO_SECURE,
    NEO4J_PASSWORD,
    NEO4J_URI,
    NEO4J_USER,
    REDIS_HOST,
    REDIS_PASSWORD,
    REDIS_PORT,
    VOICE_MAX_BYTES,
)
import config
import evidence
import voiceprint
import voiceprint_api
from demo_guard import assert_no_demo_credentials
import fingerprint
from scoping import SUSPECT_IN_SCOPE, node_in_scope, path_in_scope
import geo_risk
import voice
from admin_reports_api import router as admin_reports_router
from case_planning_api import router as planning_router
from evidence_api import router as evidence_router, _authorize_case
from indic_text import canonical_name, extract_legal_sections, name_aliases
from text_extraction import extract_candidates
from db import init_db
from face_index import FaceIndex
from jurisdictions import UNASSIGNED
from platform_api import router as platform_router, check_and_fire_alerts, log_action, burner_cutoff, search_scope
from legal_api import router as legal_router
from wsrs_api import router as wsrs_router
from geo_api import router as geo_router
from merge_api import router as merge_router
from case_lifecycle_api import router as lifecycle_router
from accounts_api import router as accounts_router
from user_admin_api import router as user_admin_router
from alerts_api import router as alerts_router
from saved_api import router as saved_router
from reports_api import router as reports_router
from scan_api import router as scan_router
from import_api import router as import_router
import rules_engine
import search_core
from legal_graph import ensure_schema
from auth_security import get_current_user, require_role
from request_context import may_cross_jurisdiction
from platform_api import enforce_case_access

logger = logging.getLogger("argus.api")

def _safe_detail(exc: Exception) -> str:
    """Return a generic error message — never expose internal exception details."""
    logger.exception("Internal error: %s", exc)
    return "An internal error occurred. Contact your system administrator."


app = FastAPI(
    title="ARGUS Ingestion Pipeline",
    version="1.0.0",
    description="ARGUS investigation API.",
    docs_url="/docs" if config._DEV_MODE else None,
    redoc_url="/redoc" if config._DEV_MODE else None,
    openapi_url="/openapi.json" if config._DEV_MODE else None,
)
app.include_router(platform_router)
app.include_router(legal_router)
app.include_router(wsrs_router)
app.include_router(geo_router)
app.include_router(merge_router)
app.include_router(lifecycle_router)
app.include_router(accounts_router)
app.include_router(user_admin_router)
app.include_router(alerts_router)
app.include_router(saved_router)
app.include_router(reports_router)
app.include_router(scan_router)
app.include_router(import_router)
app.include_router(evidence_router)
app.include_router(admin_reports_router)
app.include_router(planning_router)


@app.on_event("startup")
async def _startup() -> None:
    """Creates the Postgres schema and seeds demo users if they don't exist."""
    assert_production_safe()
    assert_police_safe()
    # Load the face models in the background so the first Hunt/Enroll isn't a ~minute-long cold start.
    if not config.POLICE_MODE and os.getenv("DISABLE_FACE_WARMUP", "false").lower() != "true":
        asyncio.create_task(asyncio.to_thread(_warm_face_models))
    try:
        init_db()
    except Exception as exc:  # pragma: no cover - surfaced via /health instead
        print(f"[!] Postgres init failed (platform endpoints will error until fixed): {exc}")
    try:
        ensure_schema(neo4j_driver)
    except Exception as exc:  # pragma: no cover
        print(f"[!] Graph schema migration failed: {exc}")
    if VOICEPRINT_ENABLED:
        voiceprint_api.assert_ready_for_production(voiceprint_index, config._DEV_MODE)
    # Production only: refuse to serve while any account still has a published demo password (raises -> the API exits).
    await asyncio.to_thread(assert_no_demo_credentials)
    # Alert rules, reminders and email/SMS delivery run in the background (one evaluator at a time across workers: advisory lock).
    if os.getenv("DISABLE_BACKGROUND_JOBS", "false").lower() != "true":
        app.state.notify_task = asyncio.create_task(rules_engine.run_forever())


@app.on_event("shutdown")
async def _shutdown() -> None:
    task = getattr(app.state, "notify_task", None)
    if task:
        task.cancel()

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def _security_middleware(request: Request, call_next):
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_REQUEST_BYTES:
        return JSONResponse(status_code=413, content={"detail": "Request body too large."})
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    return response

os.makedirs("uploads", exist_ok=True)
# NOTE: uploads are intentionally NOT mounted as static files; suspect photos are
# biometric data and are only served through the authenticated endpoint below.
_IMAGE_NAME_RE = re.compile(r"[0-9a-fA-F-]{36}\.[A-Za-z0-9]{1,5}")
_UPLOADS_DIR = Path("uploads")


def _resolve_upload_image(filename: str) -> Path | None:
    """The file under uploads/ for `filename`, or None. fullmatch (not match + $, which tolerates a trailing newline) plus a
    containment check after resolving, so a symlink placed in uploads/ cannot lead outside it."""
    if not _IMAGE_NAME_RE.fullmatch(filename):
        return None
    root = _UPLOADS_DIR.resolve()
    path = (root / filename).resolve()
    if path.parent != root or not path.is_file():
        return None
    return path


def _image_in_scope(filename: str, scope: str | None) -> bool:
    """Whether a jurisdiction-scoped officer may see this photo: some FIR record in THEIR jurisdiction must point at it.

    The FIR record stores the photo URL and the enrolling officer's jurisdiction. Fails closed: a photo no record points at, or
    any Elasticsearch error, is refused for scoped officers. `filename` has already passed _IMAGE_NAME_RE (hex, '-', '.',
    alphanumerics), so it cannot contain a wildcard character. Unscoped roles (scope None) skip the check."""
    if scope is None:
        return True
    try:
        hits = es_client.search(
            index="argus-firs", size=1, _source=False,
            query=_scoped({"wildcard": {"Image.keyword": {"value": f"*/biometric/image/{filename}"}}}, scope),
        )["hits"]["hits"]
        return bool(hits)
    except Exception:
        logging.getLogger("argus").warning("photo scope lookup failed; refusing for a scoped officer", exc_info=True)
        return False


@app.get("/api/v1/biometric/image/{filename}")
async def get_biometric_image(
    filename: str,
    current_user: dict = Depends(require_role("admin", "investigator", "supervisor", "analyst")),
):
    path = _resolve_upload_image(filename)
    # Missing, malformed and out-of-jurisdiction photos all answer the same, so a UUID cannot be used to probe other districts.
    if path is None or not await asyncio.to_thread(_image_in_scope, filename, search_scope(current_user)):
        raise HTTPException(status_code=404, detail="Image not found.")
    log_action(current_user, action="view_biometric_image", resource=f"image:{filename}")
    return FileResponse(path)

minio_client = Minio(
    MINIO_ENDPOINT,
    access_key=MINIO_ACCESS_KEY,
    secret_key=MINIO_SECRET_KEY,
    secure=MINIO_SECURE,
)

redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0, password=REDIS_PASSWORD)

es_client = Elasticsearch(
    ELASTICSEARCH_URL,
    headers={"Accept": "application/vnd.elasticsearch+json; compatible-with=8"},
    **ES_AUTH_KWARGS,
)

neo4j_driver = GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD))

try:
    if not minio_client.bucket_exists(BUCKET_NAME):
        minio_client.make_bucket(BUCKET_NAME)
except Exception:
    pass

embedding_dimension = 512
face_index = FaceIndex(embedding_dimension, os.getenv("FACE_INDEX_DIR", "uploads/face_index"))
# Fingerprints: an independent index in its own MinIO bucket ("fingerprint-index"); the comparison engine is pluggable
# (see fingerprint.py: SourceAFIS has no PyPI package, so the default engine reports "not installed").
_fp_engine = fingerprint.load_engine()
_fp_calibration, _fp_why = fingerprint.load_calibration(fingerprint.CALIBRATION_FILE, _fp_engine.name)
if _fp_calibration is None:
    print(f"[i] Fingerprint thresholds are the SourceAFIS defaults: {_fp_why}")
fingerprint_index = fingerprint.FingerprintIndex(
    fingerprint.MinioStore(minio_client), _fp_engine, key=fingerprint.derive_key(JWT_SECRET), lock=fingerprint.redis_lock(redis_client),
    calibration=_fp_calibration,
)


def _warm_face_models() -> None:
    try:
        # The blank image is only for loading weights; real enrolments/searches require a detected face.
        DeepFace.represent(img_path=np.zeros((320, 320, 3), dtype=np.uint8), model_name="ArcFace",
                           detector_backend="retinaface", enforce_detection=False)
    except Exception as exc:  # pragma: no cover - warm-up is best effort
        print(f"[!] Face model warm-up failed (first request will load them): {exc}")


def _represent(img):
    """Blocking ArcFace embedding; always call via asyncio.to_thread so the event loop stays free."""
    if config.POLICE_MODE:
        raise RuntimeError("Face model loading is disabled in police mode because weights may be downloaded")
    # A non-face image must never produce an embedding that can be reported as an identity lead.
    return DeepFace.represent(img_path=img, model_name="ArcFace", detector_backend="retinaface", enforce_detection=True)


class TextIngestionRequest(BaseModel):
    source_id: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=10, max_length=50_000)
    source_type: str = Field(default="fir", pattern="^(fir|surveillance_report|intel_note)$")


def _put_object(object_key: str, payload: bytes, content_type: str) -> None:
    """Store source material in MinIO, creating the MVP bucket when needed."""
    if not minio_client.bucket_exists(BUCKET_NAME):
        minio_client.make_bucket(BUCKET_NAME)
    minio_client.put_object(
        BUCKET_NAME,
        object_key,
        BytesIO(payload),
        len(payload),
        content_type=content_type,
    )


def _queue_job(event: dict) -> None:
    redis_client.set(
        f"argus:jobs:{event['job_id']}",
        json.dumps({"status": "pending", "updated_at": _timestamp(), **event}),
    )
    redis_client.rpush("argus_ingest_queue", json.dumps(event))


def _timestamp() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _require_state_ingest_scope(current_user: dict) -> None:
    # Dataset IDs are global in Elasticsearch and Neo4j. District uploads could overwrite a foreign FIR with the same ID,
    # so bulk ingestion stays with explicitly state/national scoped users until record-level collision checks exist.
    if not may_cross_jurisdiction(current_user):
        raise HTTPException(status_code=403, detail="State-level scope is required for dataset ingestion.")


@app.get("/health")
async def health_check():
    """Reports which local MVP dependencies are reachable."""
    checks = {}
    def _check_postgres() -> bool:
        from db import get_cursor

        with get_cursor() as cur:
            cur.execute("SELECT 1")
        return True

    for name, check in {
        "redis": lambda: redis_client.ping(),
        "elasticsearch": lambda: es_client.ping(),
        "minio": lambda: minio_client.bucket_exists(BUCKET_NAME),
        "postgres": _check_postgres,
    }.items():
        try:
            checks[name] = bool(check())
        except Exception:
            checks[name] = False
    try:
        neo4j_driver.verify_connectivity()
        checks["neo4j"] = True
    except Exception:
        checks["neo4j"] = False
    healthy = all(checks.values())
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "healthy" if healthy else "degraded", "dependencies": checks},
    )


@app.post("/api/v1/ingest")
async def ingest_dataset(
    file: UploadFile = File(...),
    case_id: str | None = Form(default=None),
    justification: str | None = Form(default=None),
    current_user: dict = Depends(require_role("admin", "investigator", "supervisor")),
):
    try:
        _require_state_ingest_scope(current_user)
        if case_id:  # evidence attached to a case: the uploader must be allowed to see that case
            await asyncio.to_thread(_authorize_case, case_id, justification, current_user)
        file_bytes = await file.read(MAX_REQUEST_BYTES + 1)
        if len(file_bytes) > MAX_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="Dataset exceeds the upload size limit.")
        filename = re.sub(r"[^A-Za-z0-9._-]", "_", Path(file.filename or "dataset.json").name)[:120]
        if filename in {"", ".", ".."}:
            filename = "dataset.json"
        lowered_filename = filename.lower()
        dataset_type = (
            "fir" if "fir" in lowered_filename
            else "cdr" if "cdr" in lowered_filename
            else "financial" if "financial" in lowered_filename or "transaction" in lowered_filename
            else "surveillance" if "surveillance" in lowered_filename
            else "unknown"
        )

        checksum = hashlib.sha256(file_bytes).hexdigest()
        job_id = str(uuid.uuid4())
        checksum_key = f"argus:ingest:checksum:{current_user['jurisdiction']}:{checksum}"
        if not redis_client.set(checksum_key, job_id, nx=True):
            existing_job = redis_client.get(checksum_key).decode("utf-8")
            return {
                "status": "duplicate",
                "job_id": existing_job,
                "filename": filename,
                "message": "This exact payload has already been queued.",
            }

        file_path = f"raw/{checksum[:12]}-{filename}"
        try:
            _put_object(file_path, file_bytes, file.content_type or "application/json")
            # Chain of custody: a ledger row (SHA-256 + uploader + hash link). If it cannot be written, refuse the upload.
            ledger = await asyncio.to_thread(evidence.record_upload, file_path, file_bytes, current_user["full_name"], case_id, filename, file.content_type)
            log_action(current_user, action="ingest_upload", resource=f"file:{file_path[:150]}",
                       extra={"file_sha256": ledger["file_sha256"], "ledger_row_hash": ledger["row_hash"], "case_id": case_id})
            record_count = None
            try:
                parsed = json.loads(file_bytes)
                if isinstance(parsed, list):
                    record_count = len(parsed)
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass
            _queue_job({
                "job_id": job_id,
                "dataset_type": dataset_type,
                "filename": filename,
                "storage_path": file_path,
                "sha256": checksum,
                "record_count": record_count,
                "jurisdiction": current_user["jurisdiction"],
                "case_id": case_id,
                "source_file_id": file_path,
            })
        except Exception:
            redis_client.delete(checksum_key)
            raise
        
        return {
            "status": "queued",
            "job_id": job_id,
            "filename": filename,
            "total_records_queued": record_count,
            "message": "File stored and queued for asynchronous processing."
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=_safe_detail(e)) from e


@app.get("/api/v1/jobs/{job_id}")
async def get_job_status(job_id: str, current_user: dict = Depends(get_current_user)):
    status = redis_client.get(f"argus:jobs:{job_id}")
    if not status:
        raise HTTPException(status_code=404, detail="Job not found.")
    job = json.loads(status)
    _assert_job_scope(job, current_user)
    return job


def _assert_job_scope(job: dict, current_user: dict) -> None:
    if may_cross_jurisdiction(current_user) or job.get("jurisdiction") == current_user["jurisdiction"]:
        return
    raise HTTPException(status_code=404, detail="Job not found.")


@app.post("/api/v1/jobs/{job_id}/retry")
async def retry_job(
    job_id: str,
    dataset_type: str | None = Query(default=None, pattern="^(fir|cdr)$"),
    current_user: dict = Depends(require_role("admin", "supervisor")),
):
    raw_status = redis_client.get(f"argus:jobs:{job_id}")
    if not raw_status:
        raise HTTPException(status_code=404, detail="Job not found.")
    job = json.loads(raw_status)
    _assert_job_scope(job, current_user)
    if job.get("status") not in {"quarantined", "failed"}:
        raise HTTPException(status_code=409, detail="Only quarantined or failed jobs can be retried.")
    event = {
        key: job[key]
        for key in ("job_id", "dataset_type", "filename", "storage_path", "sha256", "record_count", "jurisdiction")
        if key in job
    }
    if dataset_type:
        event["dataset_type"] = dataset_type
    event["retry_requested_by"] = current_user["employee_id"]
    redis_client.set(
        f"argus:jobs:{job_id}",
        json.dumps({"status": "pending", "updated_at": _timestamp(), **event}),
    )
    redis_client.rpush("argus_ingest_queue", json.dumps(event))
    return {"status": "pending", "job_id": job_id, "message": "Job requeued for processing."}


@app.post("/api/v1/ingest/voice")
async def ingest_voice(
    file: UploadFile = File(...),
    language: str | None = Form(default=None, pattern="^[a-z]{2,3}$"),
    case_id: str | None = Form(default=None),
    justification: str | None = Form(default=None),
    current_user: dict = Depends(require_role("admin", "investigator", "supervisor")),
):
    """Offline Whisper transcription of a spoken complaint, run through the same NER pipeline as /ingest/text.

    Returns the transcript, entities and suggested FIR fields for the officer to review. Nothing is queued for graph
    ingestion here: ASR errors must be corrected first, and the reviewed text is then submitted via /ingest/text.
    The audio itself is stored and entered in the evidence ledger.
    """
    if not voice.is_enabled():
        raise HTTPException(status_code=503, detail="Voice transcription is disabled on this deployment.")
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in voice.ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=415, detail="Upload WAV, MP3 or M4A audio.")
    audio = await file.read(VOICE_MAX_BYTES + 1)
    if len(audio) > VOICE_MAX_BYTES:
        raise HTTPException(status_code=413, detail=f"Audio is larger than {VOICE_MAX_BYTES // (1024 * 1024)} MB.")
    if not audio or voice.sniff_audio(audio) is None:
        raise HTTPException(status_code=415, detail="The file does not look like WAV, MP3 or M4A audio.")
    try:
        if case_id:
            await asyncio.to_thread(_authorize_case, case_id, justification, current_user)
        object_key = f"voice/{hashlib.sha256(audio).hexdigest()[:12]}{suffix}"
        _put_object(object_key, audio, file.content_type or "application/octet-stream")
        ledger = await asyncio.to_thread(evidence.record_upload, object_key, audio, current_user["full_name"], case_id, file.filename, file.content_type)
        try:
            spoken = await asyncio.to_thread(voice.transcribe, audio, suffix, language)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=_safe_detail(exc)) from exc
        transcript = spoken["text"]
        if not transcript:
            raise HTTPException(status_code=422, detail="No speech was detected in the recording.")
        extraction = await asyncio.to_thread(extract_candidates, transcript)
        legal_sections = extract_legal_sections(transcript)
        entities = [e.model_dump() for e in extraction.entities] + [
            {"type": "legal_section", "value": f"{s['act']} {s['section']}", "confidence": s["confidence"],
             "evidence": s["evidence"], "canonical": None, "aliases": [], "offense_category": s["offense_category"]}
            for s in legal_sections
        ]
        geo = geo_risk.geocode_record({"description": transcript})
        log_action(current_user, action="ingest_voice", resource=f"file:{object_key}",
                   extra={"file_sha256": ledger["file_sha256"], "ledger_row_hash": ledger["row_hash"], "case_id": case_id,
                          "language": spoken["language"], "entities": len(entities)})
        return {
            "status": "transcribed",
            "transcript": transcript,
            "language": spoken["language"],
            "segments": spoken["segments"],
            "entities": entities,
            "relationships": [r.model_dump() for r in extraction.relationships],
            "extraction_method": extraction.extraction_method,
            "suggested_fir_fields": voice.suggest_fir_fields(transcript, entities, legal_sections, geo),
            "evidence": {"file_id": object_key, "file_sha256": ledger["file_sha256"]},
            "message": "Transcript is machine-generated and may contain errors. Investigative lead — verify before use.",
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=_safe_detail(exc)) from exc


@app.post("/api/v1/ingest/text")
async def ingest_text(
    payload: TextIngestionRequest,
    current_user: dict = Depends(require_role("admin", "investigator", "supervisor")),
):
    """Extract validated candidate entities from unstructured text and queue them for graph ingestion."""
    _require_state_ingest_scope(current_user)
    try:
        extraction = await asyncio.to_thread(extract_candidates, payload.text)
        legal_sections = extract_legal_sections(payload.text)
        normalized = {
            "source_id": payload.source_id,
            "source_type": payload.source_type,
            "raw_text": payload.text,
            "legal_sections": legal_sections,
            **extraction.model_dump(),
        }
        encoded = json.dumps(normalized).encode("utf-8")
        checksum = hashlib.sha256(encoded).hexdigest()
        job_id = str(uuid.uuid4())
        checksum_key = f"argus:extraction:checksum:{current_user['jurisdiction']}:{checksum}"
        if not redis_client.set(checksum_key, job_id, nx=True):
            existing_job = redis_client.get(checksum_key).decode("utf-8")
            return {"status": "duplicate", "job_id": existing_job, "source_id": payload.source_id}

        storage_path = f"normalized/{payload.source_id}-{checksum[:12]}.json"
        try:
            _put_object(storage_path, encoded, "application/json")
            ledger = await asyncio.to_thread(evidence.record_upload, storage_path, encoded, current_user["full_name"], None, f"{payload.source_id}.json", "application/json")
            log_action(current_user, action="ingest_text", resource=f"file:{storage_path[:150]}",
                       extra={"file_sha256": ledger["file_sha256"], "ledger_row_hash": ledger["row_hash"]})
            event = {
                "job_id": job_id,
                "dataset_type": "normalized_extraction",
                "source_id": payload.source_id,
                "storage_path": storage_path,
                "sha256": checksum,
                "entity_count": len(extraction.entities),
                "relationship_count": len(extraction.relationships),
                "jurisdiction": current_user["jurisdiction"],
            }
            # Member 2 consumes only validated normalized candidates from this queue.
            redis_client.set(f"argus:jobs:{job_id}", json.dumps({"status": "queued_for_graph", **event}))
            redis_client.rpush("argus_graph_queue", json.dumps(event))
        except Exception:
            redis_client.delete(checksum_key)
            raise

        try:
            check_and_fire_alerts([entity.value for entity in extraction.entities])
        except Exception as exc:
            print(f"[!] Alert check failed (non-fatal): {exc}")

        return {
            "status": "queued_for_graph",
            "job_id": job_id,
            "source_id": payload.source_id,
            "extraction_method": extraction.extraction_method,
            "entities": extraction.entities,
            "relationships": extraction.relationships,
            "legal_sections": legal_sections,
            "message": "Validated candidate extraction queued for graph ingestion. Investigative lead — verify before use.",
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=_safe_detail(exc)) from exc

_scoped = search_core.scoped        # kept under its old name: other endpoints use it


@app.get("/api/v1/search/firs")
async def search_firs(q: str, current_user: dict = Depends(get_current_user)):
    try:
        scope = search_scope(current_user)
        text_query = search_core.firs_text_query(q)
        response = es_client.search(index="argus-firs", query=_scoped(text_query, scope))
        hits = [hit["_source"] for hit in response["hits"]["hits"]]
        log_action(current_user, action="search_firs", resource=f"search:{q[:80]}",
                   extra={"jurisdiction_filter": scope, "results": len(hits)})
        return {"status": "success", "query": q, "count": len(hits), "results": hits}
    except Exception as e:
        raise HTTPException(status_code=503, detail=_safe_detail(e)) from e

@app.get("/api/v1/search/judges-view")
async def get_judge_targets(prison: str = "All", current_user: dict = Depends(get_current_user)):
    try:
        if prison == "All" or not prison:
            query = {"match_all": {}}
        else:
            query = {"match": {"prison_facility": prison}}

        scope = search_scope(current_user)
        response = es_client.search(
            index="argus-firs",
            query=_scoped(query, scope),
            size=50
        )
        
        hits = [hit["_source"] for hit in response["hits"]["hits"]]
        
        for hit in hits:
            if "aadhaar" in hit:
                hit["aadhaar"] = "[Aadhaar Redacted]"

        log_action(current_user, action="search_judges_view", resource=f"prison:{prison[:80]}",
                   extra={"jurisdiction_filter": scope, "results": len(hits)})
        return {"status": "success", "count": len(hits), "results": hits}
    except Exception as e:
        raise HTTPException(status_code=503, detail=_safe_detail(e)) from e

from network_api import (router as network_router, get_accused_network, get_network_path, get_phone_network, get_financial_network)
app.include_router(network_router)

@app.get("/api/v1/analytics/burners")
async def detect_burner_phones(threshold: Optional[int] = None, current_user: dict = Depends(get_current_user)):
    """Phones with unusually high outgoing volume. `threshold` overrides the adaptive top-percentile cutoff."""
    try:
        scope = search_scope(current_user)
        # Scoped officers only see phones used by suspects with FIRs in their jurisdiction, and the adaptive cutoff is
        # computed over that slice, not the whole country.
        query = f"""
        MATCH (p:Phone)-[c:CALLED]->(target:Phone)
        WHERE $scope IS NULL OR EXISTS {{ (s:Suspect)-[:USES_PHONE]->(p) WHERE {SUSPECT_IN_SCOPE} }}
        WITH p, count(c) as call_count
        RETURN p.id AS suspect_phone, call_count
        ORDER BY call_count DESC
        """
        with neo4j_driver.session() as session:
            rows = [(row["suspect_phone"], row["call_count"]) for row in session.run(query, scope=scope)]
        cutoff = threshold if threshold is not None else burner_cutoff([n for _, n in rows])
        burners = [{"phone": phone, "calls": n} for phone, n in rows if n >= cutoff]
        log_action(current_user, action="view_burners", resource="analytics:burners", extra={"jurisdiction_filter": scope, "flagged": len(burners)})
        return {
            "status": "success",
            "threshold": cutoff,
            "total_flagged": len(burners),
            "burners": burners
        }
    except Exception as e:
        raise HTTPException(status_code=503, detail=_safe_detail(e)) from e

@app.get("/api/v1/search/master-dossier")
async def get_master_dossier(query: str, current_user: dict = Depends(get_current_user)):
    try:
        scope = search_scope(current_user)
        dossier_query = {
            "bool": {
                "should": [
                    {"term": {"fir_id.keyword": query}},
                    {"term": {"accused.keyword": query}},
                    {"match": {"fir_id": query}}
                ],
                "minimum_should_match": 1
            }
        }
        if scope is not None:
            dossier_query["bool"]["filter"] = [{"term": {"jurisdiction.keyword": scope}}]
        es_response = es_client.search(index="argus-firs", query=dossier_query, size=1)
        es_hits = [hit["_source"] for hit in es_response["hits"]["hits"]]
        log_action(current_user, action="view_dossier", resource=f"dossier:{query[:80]}",
                   extra={"jurisdiction_filter": scope, "results": len(es_hits)})

        for hit in es_hits:
            if "aadhaar" in hit:
                hit["aadhaar"] = "[Aadhaar Redacted]"

        return {
            "status": "success",
            "query": query,
            "total_matches": len(es_hits),
            "dossier_records": es_hits
        }
    except Exception as e:
        raise HTTPException(status_code=503, detail=_safe_detail(e)) from e

def _face_jurisdiction(current_user: dict) -> str:
    """Jurisdiction stamped on a newly enrolled face: the enrolling officer's own, or Unassigned for unscoped roles (same rule
    as FIR enrolment, so an admin's enrolment is never attributed to a district by accident)."""
    return current_user["jurisdiction"] if search_scope(current_user) else UNASSIGNED


@app.post("/api/v1/biometric/enroll")
async def enroll_suspect(
    name: str = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(require_role("admin", "investigator")),
):
    try:
        content = await file.read(_FACE_MAX_IMAGE_BYTES + 1)
        if len(content) > _FACE_MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Face image exceeds the upload size limit.")
        nparr = np.frombuffer(content, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        img_small = cv2.resize(img, (320, 320))

        embedding_objs = await asyncio.to_thread(_represent, img_small)
        embedding = np.array(embedding_objs[0]["embedding"], dtype=np.float32)

        if embedding.shape[0] != embedding_dimension:
            embedding = np.resize(embedding, (embedding_dimension,))

        faiss.normalize_L2(embedding.reshape(1, -1))
        suspect_hash = str(uuid.uuid4())
        jurisdiction = _face_jurisdiction(current_user)
        face_index.add(embedding, {"hash_id": suspect_hash, "name": name, "fir_id": "N/A", "jurisdiction": jurisdiction})
        log_action(current_user, action="face_enroll", resource="face:enroll",
                   extra={"suspect_hash": suspect_hash, "image_sha256": hashlib.sha256(content).hexdigest(), "jurisdiction": jurisdiction})

        return {"status": "success", "suspect_hash": suspect_hash, "note": "ARCFACE + RETINAFACE (SPEED OPTIMIZED)"}
    
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("face enrolment failed")
        raise HTTPException(status_code=503, detail="Face enrolment failed. No successful enrolment is confirmed.") from exc

# Allowed base directory for portal enrollment — prevents path traversal
_ENROLL_BASE_DIR = Path(os.getenv("BIOMETRIC_BASE_DIR", "/app/uploads/enroll")).resolve()
_FACE_MAX_IMAGE_BYTES = 10 * 1024 * 1024

@app.post("/api/v1/biometric/bulk-portal-enroll")
async def bulk_portal_enroll(
    folder_path: str = Form(...),
    current_user: dict = Depends(require_role("admin", "investigator")),
):
    try:
        path = (_ENROLL_BASE_DIR / folder_path).resolve()
        # Prevent directory traversal outside allowed base
        if not path.is_relative_to(_ENROLL_BASE_DIR):
            raise HTTPException(status_code=400, detail="Invalid folder path.")
        if not path.exists() or not path.is_dir():
            return {"status": "error", "message": "Provided directory path does not exist."}
        
        count = 0
        jurisdiction = _face_jurisdiction(current_user)
        extensions = [".jpg", ".jpeg", ".png"]
        
        for file_path in path.rglob("*"):
            if file_path.is_file() and file_path.resolve().is_relative_to(_ENROLL_BASE_DIR) and file_path.suffix.lower() in extensions and file_path.stat().st_size <= _FACE_MAX_IMAGE_BYTES:
                suspect_name = file_path.parent.name if file_path.parent != path else file_path.stem
                try:
                    img = cv2.imread(str(file_path))
                    img_small = cv2.resize(img, (320, 320))

                    embedding_objs = await asyncio.to_thread(_represent, img_small)
                    embedding = np.array(embedding_objs[0]["embedding"], dtype=np.float32)
                    if embedding.shape[0] != embedding_dimension:
                        embedding = np.resize(embedding, (embedding_dimension,))

                    faiss.normalize_L2(embedding.reshape(1, -1))
                    suspect_hash = str(uuid.uuid4())
                    face_index.add(embedding, {"hash_id": suspect_hash, "name": suspect_name, "fir_id": "N/A", "jurisdiction": jurisdiction})
                    count += 1
                except Exception:
                    continue

        log_action(current_user, action="face_bulk_enroll", resource="face:portal-folder", extra={"enrolled": count, "jurisdiction": jurisdiction})
        return {
            "status": "success",
            "total_indexed": count,
            "message": f"Massive dataset integrated successfully. Total vectors in FAISS: {face_index.ntotal}"
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("face folder enrollment failed")
        raise HTTPException(status_code=503, detail="Face enrollment batch failed.") from exc

@app.post("/api/v1/biometric/hunt")
async def hunt_suspect(
    file: UploadFile = File(...),
    case_id: str | None = Form(default=None),
    justification: str | None = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    """Match a face against enrolled faces in the caller's jurisdiction. Every search is audit-logged (hit, miss or error)."""
    scope = search_scope(current_user)
    probe_sha256 = None
    try:
        content = await file.read(_FACE_MAX_IMAGE_BYTES + 1)
        if len(content) > _FACE_MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Face image exceeds the upload size limit.")
        probe_sha256 = hashlib.sha256(content).hexdigest()
        if case_id:
            await asyncio.to_thread(_authorize_case, case_id, justification, current_user)
        nparr = np.frombuffer(content, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        
        if img is None:
            raise HTTPException(status_code=422, detail="Upload a readable face image.")
        img_small = cv2.resize(img, (320, 320))

        embedding_objs = await asyncio.to_thread(_represent, img_small)
        embedding = np.array(embedding_objs[0]["embedding"], dtype=np.float32)
        
        if embedding.shape[0] != embedding_dimension:
            embedding = np.resize(embedding, (embedding_dimension,))

        faiss.normalize_L2(embedding.reshape(1, -1))
        
        best = face_index.search(embedding, scope=scope)
        matched = best if best and best[0] > 0.40 else None
        log_action(current_user, action="face_hunt", resource=f"case:{case_id}" if case_id else "face:probe", justification=justification,
                   extra={"probe_sha256": probe_sha256, "jurisdiction_filter": scope, "match_found": bool(matched),
                          "top_name": matched[1].get("name") if matched else None, "top_fir_id": matched[1].get("fir_id") if matched else None,
                          "similarity": round(float(matched[0]), 4) if matched else None})
        if matched:
            similarity_score, matched_suspect = matched
            return {
                "status": "success",
                "match_found": True,
                "confidence_score": similarity_score * 100,
                "suspect_data": matched_suspect
            }

        return {"status": "success", "match_found": False}
    
    except HTTPException:
        raise
    except Exception as e:
        # A failed search is still a search attempt: record it, then answer as before.
        log_action(current_user, action="face_hunt", resource=f"case:{case_id}" if case_id else "face:probe", justification=justification,
                   extra={"probe_sha256": probe_sha256, "jurisdiction_filter": scope, "match_found": False, "error": True})
        raise HTTPException(status_code=503, detail="Face search failed. No match result is available.") from e

_MAX_ZIP_UNCOMPRESSED_MB = 500
_MAX_ZIP_MEMBERS = 1000

@app.post("/api/v1/biometric/bulk-upload-zip")
async def bulk_upload_zip(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_role("admin", "investigator")),
):
    try:
        content = await file.read(MAX_REQUEST_BYTES + 1)
        if len(content) > MAX_REQUEST_BYTES:
            raise HTTPException(status_code=413, detail="ZIP exceeds the upload size limit.")
        with zipfile.ZipFile(BytesIO(content), 'r') as zip_ref:
            members = zip_ref.infolist()
            if len(members) > _MAX_ZIP_MEMBERS:
                raise HTTPException(status_code=400, detail=f"ZIP contains too many files (>{_MAX_ZIP_MEMBERS}).")
            total_size = sum(m.file_size for m in members)
            if total_size > _MAX_ZIP_UNCOMPRESSED_MB * 1024 * 1024:
                raise HTTPException(status_code=400, detail=f"ZIP uncompressed size exceeds {_MAX_ZIP_UNCOMPRESSED_MB} MB limit.")
            count = failed = 0
            jurisdiction = _face_jurisdiction(current_user)
            with tempfile.TemporaryDirectory(prefix="argus-face-zip-") as temp_dir:
                for member in members:
                    if member.is_dir():
                        continue
                    file_name = Path(member.filename.replace("\\", "/")).name
                    suffix = Path(file_name).suffix.lower()
                    if not file_name or suffix not in {".jpg", ".jpeg", ".png"} or member.file_size > _FACE_MAX_IMAGE_BYTES:
                        failed += 1
                        continue
                    local_file: Path | None = None
                    try:
                        # Never extract archive paths. A bounded member is written under a generated name.
                        with zip_ref.open(member) as source:
                            image_data = source.read(_FACE_MAX_IMAGE_BYTES + 1)
                        if len(image_data) > _FACE_MAX_IMAGE_BYTES:
                            failed += 1
                            continue
                        local_file = Path(temp_dir) / f"{uuid.uuid4().hex}{suffix}"
                        local_file.write_bytes(image_data)
                        img = cv2.imread(str(local_file))
                        if img is None:
                            failed += 1
                            continue
                        img_small = cv2.resize(img, (320, 320))
                        embedding_objs = await asyncio.to_thread(_represent, img_small)
                        embedding_values = embedding_objs[0]["embedding"]
                        if len(embedding_values) != embedding_dimension:
                            raise ValueError("Unexpected embedding size")
                        embedding = np.array(embedding_values, dtype=np.float32)
                        faiss.normalize_L2(embedding.reshape(1, -1))
                        suspect_hash = str(uuid.uuid4())
                        face_index.add(embedding, {"hash_id": suspect_hash, "name": Path(file_name).stem[:200], "fir_id": "N/A", "jurisdiction": jurisdiction})
                        count += 1
                    except Exception:
                        failed += 1
                    finally:
                        if local_file is not None:
                            local_file.unlink(missing_ok=True)
                        
        log_action(current_user, action="face_bulk_enroll", resource="face:zip",
                   extra={"enrolled": count, "failed": failed, "jurisdiction": jurisdiction, "zip_sha256": hashlib.sha256(content).hexdigest()})
        return {
            "status": "success", "total_indexed": count, "failed": failed,
            "message": "Face enrollment batch processed. Review failures before relying on the gallery."
        }
    except HTTPException:
        raise
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=422, detail="Invalid ZIP archive.") from exc
    except Exception as exc:
        logger.exception("face ZIP enrollment failed")
        raise HTTPException(status_code=503, detail="Face enrollment batch failed.") from exc

@app.post("/api/v1/biometric/unified-enroll")
async def unified_enroll(
    fir_id: str = Form(...),
    accused: str = Form(...),
    mobile: str = Form(...),
    aadhaar: str = Form(...),
    dob: str = Form(...),
    history: str = Form(...),
    prison: str = Form(...),
    file: UploadFile = File(...),
    current_user: dict = Depends(require_role("admin", "investigator")),
):
    _require_state_ingest_scope(current_user)
    try:
        content = await file.read(_FACE_MAX_IMAGE_BYTES + 1)
        if len(content) > _FACE_MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="Face image exceeds the upload size limit.")
        
        file_ext = Path(file.filename or "").suffix.lower()
        if file_ext not in {".jpg", ".jpeg", ".png"}:
            raise HTTPException(status_code=422, detail="Upload a JPEG or PNG face image.")
        nparr = np.frombuffer(content, np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is None:
            raise HTTPException(status_code=422, detail="Upload a readable face image.")
        img_filename = f"{uuid.uuid4()}{file_ext}"
        img_local_path = os.path.join("uploads", img_filename)
        with open(img_local_path, "wb") as f_out:
            f_out.write(content)
            
        _public_base = os.getenv("PUBLIC_API_BASE_URL", "http://localhost:8000")
        image_url = f"{_public_base}/api/v1/biometric/image/{img_filename}"

        img_small = cv2.resize(img, (320, 320))

        embedding_objs = await asyncio.to_thread(_represent, img_small)
        embedding = np.array(embedding_objs[0]["embedding"], dtype=np.float32)
        if embedding.shape[0] != embedding_dimension:
            embedding = np.resize(embedding, (embedding_dimension,))
        
        faiss.normalize_L2(embedding.reshape(1, -1))
        suspect_hash = str(uuid.uuid4())
        # Same rule as the FIR record below: the officer's own jurisdiction, Unassigned for unscoped roles.
        jurisdiction = _face_jurisdiction(current_user)
        face_index.add(embedding, {"hash_id": suspect_hash, "name": accused, "fir_id": fir_id, "jurisdiction": jurisdiction})

        record = {
            "fir_id": fir_id,
            "accused": accused,
            "mobile": mobile,
            "aadhaar": aadhaar,
            "dob": dob,
            "criminal_history": history,
            "prison_facility": prison,
            "date": "2026-09-08",
            "station": "ARGUS Command",
            # The enrolling officer's own jurisdiction; unscoped roles (admin...) leave it Unassigned so it is not
            # attributed to a district by accident.
            "jurisdiction": jurisdiction,
            "description": f"Target manually enrolled. History: {history}",
            "Image": image_url,
            "accused_canonical": canonical_name(accused),
            "accused_aliases": name_aliases(accused),
        }
        es_client.index(index="argus-firs", id=fir_id, document=record)

        with neo4j_driver.session() as session:
            session.run(
                """
                MERGE (s:Suspect {id: $suspect_id})
                MERGE (f:FIR {id: $fir_id})
                SET f.jurisdiction = $jurisdiction
                MERGE (s)-[:LINKED_TO_FIR]->(f)
                """,
                suspect_id=accused,
                fir_id=fir_id,
                jurisdiction=record["jurisdiction"],
            )

        log_action(current_user, action="unified_enroll", resource=f"fir:{fir_id[:100]}",
                   extra={"suspect_hash": suspect_hash, "image_sha256": hashlib.sha256(content).hexdigest(), "jurisdiction": jurisdiction})
        return {"status": "success", "message": "Unified profile created successfully across all grids!"}

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("unified face enrolment failed")
        raise HTTPException(status_code=503, detail="Face enrolment failed. No successful enrolment is confirmed.") from exc

# ---------------------------------------------------------------------------
# Voice biometrics: registered ONLY when VOICEPRINT_ENABLED=true (otherwise these paths are 404). It must stay off until the
# evaluation in docs/voice-biometrics-design.md has produced a calibration file; production refuses to start otherwise.
# ---------------------------------------------------------------------------
if VOICEPRINT_ENABLED:
    _engine = voiceprint.load_engine()
    _calibration, _why_not = voiceprint.load_calibration(VOICEPRINT_CALIBRATION_FILE, _engine.model_id)
    if _calibration is None:
        print(f"[!] Voice biometrics running in RANKING-ONLY mode: {_why_not}")
    voiceprint_index = voiceprint.VoiceprintIndex(
        fingerprint.MinioStore(minio_client, bucket=voiceprint.BUCKET), _engine,
        key=fingerprint.derive_key(JWT_SECRET, voiceprint.KEY_PURPOSE), lock=fingerprint.redis_lock(redis_client, "argus:voiceprint-index"),
        calibration=_calibration,
    )
    voiceprint_api.configure(voiceprint_index)
    app.include_router(voiceprint_api.router)


# ---------------------------------------------------------------------------
# Fingerprint identification (latent and rolled prints)
# ---------------------------------------------------------------------------

_FP_MAX_IMAGE_BYTES = 10 * 1024 * 1024
_FP_IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"BM", b"II*\x00", b"MM\x00*")   # JPEG PNG BMP TIFF


def _fp_check_image(data: bytes) -> None:
    if not data:
        raise HTTPException(status_code=400, detail="Empty file.")
    if len(data) > _FP_MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail=f"Image is larger than {_FP_MAX_IMAGE_BYTES // (1024 * 1024)} MB.")
    if not data.startswith(_FP_IMAGE_MAGIC):
        raise HTTPException(status_code=415, detail="Upload a JPEG, PNG, BMP or TIFF fingerprint image.")


def _fp_unavailable(exc: NotImplementedError) -> HTTPException:
    return HTTPException(status_code=501, detail=str(exc) or fingerprint.UNAVAILABLE_MESSAGE)


def _fp_integrity(exc: Exception) -> HTTPException:
    logger.error("fingerprint index integrity failure: %s", exc)
    return HTTPException(status_code=503, detail="The fingerprint index failed its integrity check. Contact your system administrator.")


@app.get("/api/v1/biometric/fingerprint/status")
async def fingerprint_status(current_user: dict = Depends(get_current_user)):
    """Whether a matching engine is installed, so the UI can say so before someone uploads a print."""
    scope = search_scope(current_user)
    try:
        enrolled = await asyncio.to_thread(fingerprint_index.count, scope)
    except fingerprint.IndexIntegrityError as exc:
        raise _fp_integrity(exc) from exc
    engine = fingerprint_index.engine_status()
    return {"engine": fingerprint_index.engine.name, "available": engine["available"], "match_threshold": fingerprint_index.threshold,
            "thresholds": {t: fingerprint_index.threshold_for(t) for t in fingerprint.PRINT_TYPES},
            "calibrated": {t: fingerprint_index.calibrated(t) for t in fingerprint.PRINT_TYPES},
            "enrolled": enrolled, "message": engine["message"]}


def _fp_fir_jurisdiction(fir_id: str) -> str:
    with neo4j_driver.session() as session:
        row = session.run("MATCH (f:FIR {id: $id}) RETURN f.jurisdiction AS j", id=fir_id).single()
    return (row["j"] if row and row["j"] else UNASSIGNED)


@app.post("/api/v1/biometric/fingerprint/enroll")
async def fingerprint_enroll(
    name: str = Form(..., min_length=1, max_length=200),
    fir_id: str = Form(..., min_length=1, max_length=100),
    file: UploadFile = File(...),
    current_user: dict = Depends(require_role("supervisor", "admin")),
):
    """Enrol a fingerprint. Supervisor and admin only: a fingerprint is stronger identifying data than a face photo."""
    jurisdiction = await asyncio.to_thread(_fp_fir_jurisdiction, fir_id)
    scope = search_scope(current_user)
    if scope is not None and jurisdiction != scope:
        raise HTTPException(status_code=404, detail="FIR not found.")
    data = await file.read(_FP_MAX_IMAGE_BYTES + 1)
    _fp_check_image(data)
    try:
        enrolled, errors = await asyncio.to_thread(
            fingerprint_index.enroll_batch, [{"name": name, "fir_id": fir_id, "image": data, "jurisdiction": jurisdiction}])
    except NotImplementedError as exc:
        raise _fp_unavailable(exc) from exc
    except fingerprint.IndexIntegrityError as exc:
        raise _fp_integrity(exc) from exc
    if errors:
        err = errors[0]
        raise HTTPException(status_code=422, detail={"quality_too_low": bool(err.get("quality_too_low")), "quality_score": err.get("quality_score"),
                                                      "nfiq_score": None, "quality_check": err.get("quality"), "message": err["error"]})
    rec = enrolled[0]
    log_action(current_user, action="fingerprint_enroll", resource=f"fir:{fir_id[:100]}",
               extra={"suspect_id": rec["suspect_id"], "image_sha256": hashlib.sha256(data).hexdigest(), "jurisdiction": jurisdiction})
    return {**rec, "message": fingerprint.LEAD_LABEL}


@app.post("/api/v1/biometric/fingerprint/match")
async def fingerprint_match(
    file: UploadFile = File(...),
    print_type: str = Form(default="rolled", pattern="^(rolled|latent)$"),
    case_id: str | None = Form(default=None),
    justification: str | None = Form(default=None),
    current_user: dict = Depends(get_current_user),
):
    """Match a latent or rolled print against enrolled prints in the caller's jurisdiction. A lead, not an identification."""
    data = await file.read(_FP_MAX_IMAGE_BYTES + 1)
    _fp_check_image(data)
    if case_id:
        await asyncio.to_thread(_authorize_case, case_id, justification, current_user)
    scope = search_scope(current_user)
    try:
        outcome = await asyncio.to_thread(fingerprint_index.match, data, 5, scope, print_type)
    except NotImplementedError as exc:
        raise _fp_unavailable(exc) from exc
    except fingerprint.IndexIntegrityError as exc:
        raise _fp_integrity(exc) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=_safe_detail(exc)) from exc
    quality = {k: outcome["quality"].get(k) for k in ("passed", "quality_score", "nfiq_score", "method", "minutiae", "minimum_minutiae", "valid_blocks", "ink_blocks")}
    if outcome["quality_too_low"]:
        # Refused before any matching: the print is too poor to search. nfiq_score stays null (no NFIQ is computed).
        log_action(current_user, action="fingerprint_match", resource=f"case:{case_id}" if case_id else "fingerprint:probe", justification=justification,
                   extra={"probe_sha256": hashlib.sha256(data).hexdigest(), "jurisdiction_filter": scope, "quality_passed": False,
                          "quality_score": quality["quality_score"], "match_found": False})
        raise HTTPException(status_code=422, detail={"quality_too_low": True, "quality_score": quality["quality_score"], "nfiq_score": None,
                                                      "quality_check": quality, "message": outcome.get("message") or "Print quality too low to search."})
    candidates = [
        {"rank": h["rank"], "name": h["name"], "fir_id": h["fir_id"], "score": h["score"], "confidence_label": fingerprint_index.label_for(h["score"], print_type)}
        for h in outcome["hits"] if h["score"] >= fingerprint_index.threshold_for(print_type)
    ]
    log_action(current_user, action="fingerprint_match", resource=f"case:{case_id}" if case_id else "fingerprint:probe", justification=justification,
               extra={"probe_sha256": hashlib.sha256(data).hexdigest(), "jurisdiction_filter": scope, "quality_passed": quality["passed"], "print_type": print_type,
                      "match_found": bool(candidates), "top_candidate": candidates[0]["name"] if candidates else None,
                      "top_score": candidates[0]["score"] if candidates else None})
    return {"match_found": bool(candidates), "print_type": print_type, "threshold_used": fingerprint_index.threshold_for(print_type),
            "calibrated": fingerprint_index.calibrated(print_type), "quality_check": quality, "quality_too_low": False,
            "candidates": candidates, "disclaimer": fingerprint.DISCLAIMER}


@app.post("/api/v1/biometric/fingerprint/bulk-enroll-zip")
async def fingerprint_bulk_enroll_zip(
    file: UploadFile = File(...),
    current_user: dict = Depends(require_role("supervisor", "admin")),
):
    """Enrol many prints from a ZIP of '{name}__{fir_id}.jpg' files (single underscores in a name become spaces)."""
    content = await file.read(_MAX_ZIP_UNCOMPRESSED_MB * 1024 * 1024 + 1)
    items, errors = [], []
    try:
        with zipfile.ZipFile(BytesIO(content)) as archive:
            members = [m for m in archive.infolist() if not m.is_dir()]
            if len(members) > _MAX_ZIP_MEMBERS:
                raise HTTPException(status_code=400, detail=f"ZIP contains too many files (>{_MAX_ZIP_MEMBERS}).")
            if sum(m.file_size for m in members) > _MAX_ZIP_UNCOMPRESSED_MB * 1024 * 1024:
                raise HTTPException(status_code=400, detail=f"ZIP uncompressed size exceeds {_MAX_ZIP_UNCOMPRESSED_MB} MB limit.")
            jurisdictions: dict[str, str] = {}
            for member in members:
                parsed = fingerprint.parse_zip_member_name(member.filename)
                if member.filename.startswith("__MACOSX") or os.path.basename(member.filename).startswith("."):
                    continue
                if not parsed:
                    errors.append({"file": member.filename, "error": "Name must look like {name}__{fir_id}.jpg"})
                    continue
                if member.file_size > _FP_MAX_IMAGE_BYTES:
                    errors.append({"file": member.filename, "error": "Image larger than 10 MB"})
                    continue
                data = archive.read(member)   # in memory: nothing is extracted to disk, so there is no zip-slip
                if not data.startswith(_FP_IMAGE_MAGIC):
                    errors.append({"file": member.filename, "error": "Not a supported image"})
                    continue
                name, fir_id = parsed
                if fir_id not in jurisdictions:
                    jurisdictions[fir_id] = await asyncio.to_thread(_fp_fir_jurisdiction, fir_id)
                scope = search_scope(current_user)
                if scope is not None and jurisdictions[fir_id] != scope:
                    raise HTTPException(status_code=404, detail="FIR not found.")
                items.append({"name": name, "fir_id": fir_id, "image": data, "jurisdiction": jurisdictions[fir_id], "label": member.filename})
    except zipfile.BadZipFile as exc:
        raise HTTPException(status_code=400, detail="Not a valid ZIP file.") from exc
    try:
        enrolled, failed = await asyncio.to_thread(fingerprint_index.enroll_batch, items) if items else ([], [])
    except NotImplementedError as exc:
        raise _fp_unavailable(exc) from exc
    except fingerprint.IndexIntegrityError as exc:
        raise _fp_integrity(exc) from exc
    errors.extend({"file": f["file"], "error": f["error"]} for f in failed)
    log_action(current_user, action="fingerprint_bulk_enroll", resource="fingerprint:zip",
               extra={"enrolled": len(enrolled), "failed": len(errors), "zip_sha256": hashlib.sha256(content).hexdigest()})
    return {"enrolled": len(enrolled), "failed": len(errors), "errors": errors[:50], "message": fingerprint.LEAD_LABEL}


@app.delete("/api/v1/target/delete-by-fir")
async def delete_record_by_fir(
    fir_id: str,
    current_user: dict = Depends(require_role("admin")),
):
    try:
        es_response = es_client.search(
            index="argus-firs",
            query={"term": {"fir_id.keyword": fir_id}},
            size=1
        )
        hits = es_response["hits"]["hits"]
        if not hits:
            return {"status": "error", "message": f"No record found with FIR ID: {fir_id}"}
        
        record_source = hits[0]["_source"]
        accused_name = record_source.get("accused")
        image_url = record_source.get("Image", "")

        es_client.delete(index="argus-firs", id=hits[0]["_id"])

        suspect_removed = False
        with neo4j_driver.session() as session:
            session.run(
                """
                MATCH (f:FIR {id: $fir_id})
                DETACH DELETE f
                """,
                fir_id=fir_id
            )
            if accused_name:
                # Only drop the suspect if this was their last FIR; otherwise they still belong to other cases.
                removed = session.run(
                    """
                    MATCH (s:Suspect {id: $name})
                    WHERE NOT (s)-[:LINKED_TO_FIR]->(:FIR)
                    DETACH DELETE s
                    RETURN count(s) AS n
                    """,
                    name=accused_name
                ).single()
                suspect_removed = bool(removed and removed["n"])

        if "uploads/" in image_url or "/biometric/image/" in image_url:
            filename = os.path.basename(image_url)
            local_img_path = os.path.join("uploads", filename)
            if _IMAGE_NAME_RE.match(filename) and os.path.exists(local_img_path):
                os.remove(local_img_path)

        face_index.remove_by_fir(fir_id)

        return {
            "status": "success", 
            "suspect_removed": suspect_removed,
            "message": f"Record {fir_id} (Accused: {accused_name}) purged from Elasticsearch, Neo4j, face index and storage."
                       + ("" if suspect_removed else " The suspect is kept because other FIRs still reference them.")
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}
