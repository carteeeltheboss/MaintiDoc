"""Local document workspace. Serve with python -m maintidoc.web."""

from argparse import ArgumentParser
from base64 import b64decode
from binascii import Error as Base64Error
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from functools import lru_cache
from io import BytesIO
import json
from os import walk
from pathlib import Path
import re
from threading import Lock
from time import perf_counter
from urllib.parse import quote, urlsplit
from uuid import UUID, uuid4

import uvicorn
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.middleware import Middleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from .db import connect
from .documents import ingest_pdf
from .langgraph_adapter import run_langgraph
from .llm_local import LocalChatProvider
from .ocr import OcrSettings
from .pdf import MAX_PDF_BYTES, InvalidPdf, read_pdf
from .providers import ProviderConfig
from .retrieval import identifiers, retrieve
from .workflow import Analysis, ProviderUnavailable, Workflow
from .whatsapp import WEBHOOK, WhatsAppChannel

ROOT = Path.cwd().resolve()
DATA = ROOT / "data"
INDEXER = ThreadPoolExecutor(max_workers=1, thread_name_prefix="maintidoc-index")
JOBS: OrderedDict[str, dict] = OrderedDict()
JOBS_LOCK = Lock()
MODEL_LOCK = Lock()
IMAGE_TYPES = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg",
               "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp"}
MAX_QUERY_IMAGE_BYTES = 8 * 1024 * 1024
MAX_SEARCH_BODY = 4 * ((MAX_QUERY_IMAGE_BYTES + 2) // 3) + 32 * 1024


def local_path(value: str) -> Path:
    relative = Path(value)
    path = DATA / relative
    if relative.is_absolute() or relative.drive or not relative.parts or ".." in relative.parts:
        raise ValueError("Choisissez un PDF dans data/.")
    if path.suffix.lower() != ".pdf" or not path.resolve().is_relative_to(DATA.resolve()):
        raise ValueError("Choisissez un PDF dans data/.")
    for item in (path, *path.parents):
        if item == ROOT:
            break
        if item.exists() and (getattr(item.lstat(), "st_reparse_tag", 0) or item.is_symlink()):
            raise ValueError("Les liens et jonctions sont exclus.")
    return path


@lru_cache(maxsize=1)
def providers():
    from .local_models import _offline_runtime

    _offline_runtime()
    import torch

    torch.set_num_threads(4)
    return ProviderConfig("local", Path(".local/models")).load(rerank=True)


@lru_cache(maxsize=1)
def ocr_settings():
    return OcrSettings.from_directory(Path(".local/tessdata"))


@lru_cache(maxsize=1)
def language_backend():
    return LocalChatProvider.from_environment(("hybrid",))


def update_job(key: str, **fields):
    with JOBS_LOCK:
        JOBS[key].update(fields)


def index_job(key: str, name: str):
    started = perf_counter()
    try:
        path = local_path(name)
        update_job(key, phase="models")
        with MODEL_LOCK:
            local = providers()
            with connect() as conn:
                result = ingest_pdf(
                    conn, path, name, local.text, local.image, structured=True, ocr=ocr_settings(),
                    progress=lambda phase, done, total: update_job(key, phase=phase, done=done, total=total),
                )
            with connect() as conn:
                info = conn.execute("""
                    SELECT r.page_count, count(c.id) AS pieces,
                           count(*) FILTER (WHERE c.kind='image') AS images,
                           count(*) FILTER (WHERE c.kind='table') AS tables
                    FROM document_revisions r LEFT JOIN content_items c ON c.revision_id=r.id
                    WHERE r.id=%s GROUP BY r.id
                """, (result.revision_id,)).fetchone()
        payload = asdict(result)
        payload.update(document_id=str(result.document_id), revision_id=str(result.revision_id), **info)
        update_job(key, phase="ready", result=payload, elapsed_ms=round((perf_counter()-started)*1000))
    except (InvalidPdf, ValueError, FileNotFoundError) as exc:
        update_job(key, phase="error", error=str(exc))
    except Exception:
        import logging
        logging.exception("Indexing failed")
        update_job(key, phase="error", error="Échec de l’indexation. Consultez le journal local.")


def queue_index(name: str):
    path = local_path(name)
    if not path.is_file():
        raise FileNotFoundError(name)
    name = path.relative_to(DATA).as_posix()
    with JOBS_LOCK:
        for key, item in JOBS.items():
            if item["file"] == name and item["phase"] not in {"ready", "error"}:
                return key
        if len(JOBS) >= 32:
            completed = [key for key, item in JOBS.items() if item["phase"] in {"ready", "error"}]
            if not completed:
                raise ValueError("La file d’indexation est pleine.")
            JOBS.pop(completed[0])
        key = uuid4().hex
        JOBS[key] = {"file": name, "phase": "queued", "done": 0, "total": 0}
    INDEXER.submit(index_job, key, name)
    return key


def check_origin(request):
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(403, "Origine non autorisée.")


async def homepage(request):
    return FileResponse(Path(__file__).with_name("web.html"), headers={"Cache-Control": "no-store"})


def about(_request):
    content = Path(__file__).with_name("about.html").read_text(encoding="utf-8")
    return HTMLResponse(
        '<!doctype html><html lang="fr"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<title>À propos · MaintiDoc</title><body style="margin:0;background:#f3f7f5">'
        '<main style="max-width:960px;margin:auto;padding:24px">'
        '<nav style="margin-bottom:20px;font:15px system-ui">'
        '<a style="color:#135c56" href="/">← MaintiDoc</a></nav>'
        f'{content}</main></body></html>'
    )


def library(request):
    with connect() as conn:
        rows = conn.execute("""
            SELECT d.source_key, r.source_name, r.page_count, r.content_sha256
            FROM documents d JOIN document_revisions r ON r.id=d.active_revision_id
        """).fetchall()
    indexed = {row["content_sha256"]: row["page_count"] for row in rows}
    files = []
    for folder, dirs, names in walk(DATA):
        dirs[:] = [
            name for name in dirs if not getattr((Path(folder) / name).lstat(), "st_reparse_tag", 0)
            and not (Path(folder) / name).is_symlink()
        ]
        for name in names:
            relative = (Path(folder) / name).relative_to(DATA).as_posix()
            if not name.lower().endswith(".pdf"):
                continue
            try:
                path = local_path(relative)
                pages = indexed.get(read_pdf(path).checksum)
                files.append({"file": relative, "name": name, "pages": pages})
            except (OSError, ValueError):
                continue
    files.sort(key=lambda file: file["file"].casefold())
    llm = language_backend()
    return JSONResponse({"files": files, "llm": llm.model if llm else None})


async def start_index(request):
    check_origin(request)
    try:
        body = await request.json()
        name = body["file"]
        if not isinstance(name, str):
            raise ValueError("Nom de fichier invalide.")
        return JSONResponse({"job": queue_index(name)}, status_code=202)
    except (KeyError, TypeError, ValueError, FileNotFoundError) as exc:
        raise HTTPException(400, str(exc)) from exc


async def upload(request):
    check_origin(request)
    try:
        original = request.headers["x-maintidoc-filename"]
        from urllib.parse import unquote

        name = unquote(original)
        if not re.fullmatch(r'[^/\\:\x00-\x1f<>|?*"]+\.pdf', name, re.IGNORECASE):
            raise ValueError("Nom de PDF invalide.")
        path = local_path(f"manuals/uploads/{name}")
        length = int(request.headers.get("content-length") or 0)
        if length > MAX_PDF_BYTES:
            raise ValueError("Le PDF dépasse 32 Mio.")
        data = bytearray()
        async for chunk in request.stream():
            if len(data) + len(chunk) > MAX_PDF_BYTES:
                raise ValueError("Le PDF dépasse 32 Mio.")
            data.extend(chunk)
        if b"%PDF-" not in data[:1024]:
            raise ValueError("Signature PDF absente.")
        path.parent.mkdir(parents=True, exist_ok=True)
        local_path(f"manuals/uploads/{name}")
        try:
            with path.open("xb") as stream:
                stream.write(data)
        except FileExistsError:
            if path.stat().st_size != len(data) or path.read_bytes() != data:
                raise HTTPException(409, "Ce nom existe déjà. Renommez le nouveau fichier.")
        relative = path.relative_to(DATA).as_posix()
        return JSONResponse({"file": relative, "job": queue_index(relative)}, status_code=202)
    except (KeyError, ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


def job_status(request):
    with JOBS_LOCK:
        job = JOBS.get(request.path_params["key"])
        if job is None:
            raise HTTPException(404, "Indexation inconnue.")
        return JSONResponse(dict(job))


class DocumentAnswer:
    """One generation call for the selected document and the retrieved evidence."""

    mode = "local_openai_chat"

    def __init__(self, backend, previous):
        self.backend = backend
        self.previous = previous
        self.elapsed_ms = 0

    def analyze(self, query, context):
        return Analysis("document", "hybrid")

    def assess(self, query, results):
        return "sufficient" if any(item.text for result in results for item in result.evidence) else "insufficient"

    def generate(self, query, evidence):
        started = perf_counter()
        try:
            return self.backend.generate(query, evidence, context=self.previous)
        finally:
            self.elapsed_ms += (perf_counter() - started) * 1000


def page_context(items):
    images = [item.asset_id for item in items if item.asset_id]
    if not images:
        return {}
    with connect() as conn:
        rows = conn.execute("""
            SELECT i.id AS image_id, nearby.kind, nearby.text_content
            FROM content_items i
            CROSS JOIN LATERAL (
                SELECT DISTINCT ON (c.kind) c.kind, c.text_content
                FROM content_items c
                WHERE c.revision_id=i.revision_id AND c.page=i.page AND c.modality='text'
                ORDER BY c.kind,
                  (c.metadata->>'linked_image_key' IS NOT DISTINCT FROM i.element_key) DESC,
                  abs((c.metadata->'bbox'->>1)::float - (i.metadata->'bbox'->>3)::float) NULLS LAST,
                  c.id
            ) nearby
            WHERE i.id=ANY(%s::uuid[])
        """, (images,)).fetchall()
    context = {}
    for row in rows:
        context.setdefault(row["image_id"], []).append({
            "kind": row["kind"], "text": row["text_content"][:800],
        })
    return context


def decode_query_image(value):
    if not isinstance(value, str):
        raise ValueError("Image de requête invalide.")
    try:
        return validate_query_image(b64decode(value, validate=True))
    except Base64Error as exc:
        raise ValueError("Le fichier doit être une image JPG ou PNG lisible.") from exc


def validate_query_image(data):
    from PIL import Image, ImageOps

    try:
        if not data or len(data) > MAX_QUERY_IMAGE_BYTES:
            raise ValueError("Choisissez une image de 8 Mio maximum.")
        with Image.open(BytesIO(data), formats=("JPEG", "PNG")) as image:
            if image.width * image.height > 16_000_000:
                raise ValueError("L’image dépasse 16 mégapixels.")
            image.load()
            if image.getexif().get(274, 1) != 1:
                buffer = BytesIO()
                ImageOps.exif_transpose(image).convert("RGB").save(buffer, format="PNG")
                return buffer.getvalue()
        return data
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("Le fichier doit être une image JPG ou PNG lisible.") from exc


def document_query_context(query, previous):
    if not previous or identifiers(query):
        return query, ""
    if not re.match(
        r"^(?:et\b|and\b|pourquoi\s*[?!]*$|why\s*[?!]*$|(?:qu['’]est-ce que|que)\s+cela\b"
        r"|what about (?:it|that)\b|(?:ce|cet|cette)\s+(?:code|alarme|voyant|volume)\b)",
        query.strip(), flags=re.IGNORECASE,
    ):
        return query, ""
    anchors = " ".join(sorted(identifiers(previous)))
    return f"{query}\n{anchors or previous[:650]}"[:2000], previous


def expand_native_passages(conn, evidence):
    targets = [item.citation.content_id for item in evidence if item.citation.kind == "text"
               and item.element_key.startswith("text-")]
    if not targets:
        return
    rows = conn.execute("""
        WITH pages AS (
            SELECT DISTINCT revision_id, page FROM content_items WHERE id=ANY(%s::uuid[])
        ), blocks AS (
            SELECT c.id, c.revision_id, c.page, c.text_content,
                   (c.metadata->'bbox'->>0)::float AS x,
                   (c.metadata->'bbox'->>1)::float AS top,
                   (c.metadata->'bbox'->>3)::float AS bottom
            FROM content_items c JOIN pages USING (revision_id, page)
            WHERE c.kind='text' AND c.element_key LIKE 'text-%%'
        )
        SELECT hit.id, string_agg(b.text_content, ' ' ORDER BY b.top, b.x, b.id) AS passage
        FROM blocks hit JOIN blocks b ON b.revision_id=hit.revision_id AND b.page=hit.page
          AND (b.id=hit.id OR (
            abs(b.x-hit.x)<=3 AND abs((b.bottom-b.top)-(hit.bottom-hit.top))<=2
            AND (b.top-hit.bottom BETWEEN 0 AND 8 OR hit.top-b.bottom BETWEEN 0 AND 8)
          ))
        WHERE hit.id=ANY(%s::uuid[])
        GROUP BY hit.id
    """, (targets, targets)).fetchall()
    snippets = {row["id"]: row["passage"] for row in rows}
    for item in evidence:
        if item.citation.content_id in snippets:
            item.text = snippets[item.citation.content_id]


def reference_images(evidence, citations, query, response):
    if not evidence:
        return []
    pages = sorted({item.citation.page for item in evidence if str(item.citation.content_id) in citations})
    numbers = sorted({int(value) for value in re.findall(
        r"\bfig(?:ure)?\s*[-‐‑–—]?\s*([0-9]{1,4})\b", f"{query} {response or ''}", re.IGNORECASE,
    )})
    if not (pages or numbers):
        return []
    revision = evidence[0].citation.revision_id
    with connect() as conn:
        rows = conn.execute("""
            WITH captions AS (
                SELECT id, page, (metadata->'bbox'->>1)::float AS top,
                       substring(text_content FROM '(?i)^[[:space:]]*fig(?:ure)?[ -]*([0-9]{1,4})[[:space:]]*:')::int AS figure
                FROM content_items WHERE revision_id=%s AND kind='text'
            )
            SELECT i.id, i.page, label.figure, coalesce(label.figure=ANY(%s::int[]), false) AS named
            FROM content_items i
            LEFT JOIN LATERAL (
                SELECT figure FROM captions WHERE page=i.page AND figure IS NOT NULL
                ORDER BY abs(top-(i.metadata->'bbox'->>3)::float), id LIMIT 1
            ) label ON true
            WHERE i.revision_id=%s AND i.kind='image'
              AND i.metadata->>'ext' IN ('png','jpg','jpeg')
              AND (label.figure=ANY(%s::int[]) OR i.page=ANY(%s::int[]))
            ORDER BY named DESC, i.page, i.id
            LIMIT 2
        """, (revision, numbers, revision, numbers, pages)).fetchall()
    named = [row for row in rows if row["named"]]
    return [{
        "id": str(row["id"]), "page": row["page"], "image_url": f"/image/{row['id']}",
        "figure": f"FIG-{row['figure']:02}" if row["figure"] is not None else None,
    } for row in (named or rows[:1])]


def search_document(name: str, query: str, previous: str, answer: bool, query_image=None, general=False):
    path = local_path(name)
    start = perf_counter()
    checksum = read_pdf(path).checksum
    with connect() as conn:
        row = conn.execute("SELECT source_key FROM documents WHERE active_sha256=%s", (checksum,)).fetchone()
    if not row:
        raise HTTPException(409, "Indexez ce PDF avant de poser une question.")
    name = row["source_key"]
    search_query, context = document_query_context(query, previous)
    last = None
    search_time = 0

    def search(_question, _strategy):
        nonlocal last, search_time
        began = perf_counter()
        with MODEL_LOCK:
            local = providers()
            with connect() as conn:
                last = retrieve(
                    conn, search_query, source_key=name, mode="hybrid" if query else "visual",
                    text=local.text, image=local.image, query_image=query_image,
                    rerank=local.reranker if query else None, branch_limit=10, evidence_limit=6, rerank_limit=8,
                )
                expand_native_passages(conn, last.evidence)
        search_time += (perf_counter()-began)*1000
        return last

    answer = answer and bool(query)
    backend = language_backend() if answer else None
    if backend:
        language = DocumentAnswer(backend, context)
        state = run_langgraph(Workflow(search, language, max_retries=0), query)
        response, status, error = state.response, state.status, state.error
        citations = [str(item.content_id) for item in state.citations]
        answer_ms = round(language.elapsed_ms)
    else:
        search(query, "hybrid")
        response, citations, answer_ms = None, [], 0
        status, error = ("unavailable", "provider_unavailable") if answer else (last.status, last.reason)
    if (general and backend and (status == "insufficient_evidence" or error == "invalid_provider_output")
            and query_image is None
            and (not last or last.reason != "no_exact_identifier")):
        began = perf_counter()
        try:
            general_text = backend.general_reply(query, path.name, context)
        except (ProviderUnavailable, ValueError, KeyError, IndexError, TypeError):
            general_text = None
        if general_text:
            status, error, response = "general", None, general_text
        answer_ms += round((perf_counter()-began)*1000)
    evidence = []
    items = last.evidence if last and status != "general" else []
    related = page_context(items)
    for item in items:
        ref = item.citation
        evidence.append({
            "id": str(ref.content_id), "page": ref.page, "kind": ref.kind, "text": item.text,
            "table": {"headers": item.metadata.get("headers"), "rows": item.metadata.get("rows"),
                      "cells": item.metadata.get("cells")} if ref.kind == "table" else None,
            "page_url": f"/pdf/{ref.revision_id}#page={ref.page}",
            "image_url": f"/image/{ref.content_id}" if item.asset_id else None,
            "image_cosine": item.scores.get("visual_upload"),
            "text_image_cosine": item.scores.get("visual"),
            "page_context": related.get(item.asset_id, []),
        })
    return {
        "status": status, "error": error, "response": response, "citations": citations,
        "evidence": evidence, "retrieval_ms": round(search_time), "answer_ms": answer_ms,
        "reference_images": reference_images(items, citations, query, response),
        "total_ms": round((perf_counter()-start)*1000),
        "branches": list(last.rankings) if last else [],
        "retrieval_reason": last.reason if last else None,
    }


async def ask(request):
    from starlette.concurrency import run_in_threadpool

    check_origin(request)
    try:
        raw = bytearray()
        async for chunk in request.stream():
            if len(raw) + len(chunk) > MAX_SEARCH_BODY:
                raise HTTPException(413, "La requête dépasse la limite de taille.")
            raw.extend(chunk)
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError("Requête de recherche invalide.")
        query, name = body.get("question", ""), body["file"]
        previous = body.get("previous", "")
        if not all(isinstance(v, str) for v in (query, name, previous)) or len(query.strip()) > 2000:
            raise ValueError("La question doit contenir au maximum 2 000 caractères.")
        uploaded = body.get("image")
        if uploaded is None and not query.strip():
            raise ValueError("Saisissez une question ou ajoutez une image.")
        image = await run_in_threadpool(decode_query_image, uploaded) if uploaded is not None else None
        result = await run_in_threadpool(
            search_document, name, query.strip(), previous[:1000], body.get("answer") is True, image,
            body.get("general") is True,
        )
        return JSONResponse(result)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


def original_pdf(request):
    with connect() as conn:
        record = conn.execute(
            "SELECT source_pdf, source_name FROM document_revisions WHERE id=%s",
            (request.path_params["id"],),
        ).fetchone()
    if not record:
        raise HTTPException(404, "PDF introuvable.")
    filename = quote(record["source_name"], safe="")
    return Response(record["source_pdf"], media_type="application/pdf",
                    headers={"Content-Disposition": f"inline; filename*=UTF-8''{filename}"})


def original_image(request):
    with connect() as conn:
        record = conn.execute("""
            SELECT image_content, metadata->>'ext' AS format
            FROM content_items WHERE id=%s AND kind='image'
        """, (request.path_params["id"],)).fetchone()
    if not record or record["format"] not in IMAGE_TYPES:
        raise HTTPException(404, "Image indisponible dans ce format.")
    return Response(record["image_content"], media_type=IMAGE_TYPES[record["format"]])


async def web_error(_request, exc):
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


whatsapp = WhatsAppChannel(search_document, validate_query_image)
app = Starlette(
    routes=[
        Route("/", homepage), Route("/about", about),
        Route("/api/library", library), Route("/api/index", start_index, methods=["POST"]),
        Route("/api/upload", upload, methods=["POST"]), Route("/api/jobs/{key}", job_status),
        Route("/api/search", ask, methods=["POST"]), Route("/pdf/{id:uuid}", original_pdf),
        Route("/image/{id:uuid}", original_image),
        Route("/api/whatsapp/status", whatsapp.status),
        Route(WEBHOOK, whatsapp.verify), Route(WEBHOOK, whatsapp.receive, methods=["POST"]),
    ],
    middleware=[Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])],
    exception_handlers={HTTPException: web_error},
    lifespan=whatsapp.lifespan,
)


def main():
    parser = ArgumentParser(prog="python -m maintidoc.web")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--index", metavar="PDF_DANS_DATA")
    args = parser.parse_args()
    if args.index:
        queue_index(args.index)
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
