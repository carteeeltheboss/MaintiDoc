"""Authenticated browser transport for the existing document and media services."""
import asyncio
from base64 import b64decode, b64encode
import json
import os
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, JSONResponse
from starlette.websockets import WebSocketDisconnect

tickets = {}
turns = asyncio.Semaphore(2)
media_client = build_opener(ProxyHandler({}))
max_message = 29 * 1024 * 1024


async def workspace(request):
    from .security import require

    require(request)
    return FileResponse(Path(__file__).with_name("workspace.html"), headers={
        "Permissions-Policy": "microphone=(self), camera=(self), display-capture=(self)",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
    })


async def live_ticket(request):
    from .security import require
    from .web import check_origin

    check_origin(request)
    identity = require(request)
    now = monotonic()
    for token in [token for token, entry in tickets.items() if entry[0] <= now]:
        del tickets[token]
    if len(tickets) >= 128:
        raise HTTPException(429, "Too many browser connections.")
    token = token_urlsafe(24)
    tickets[token] = (now + 25, request.headers["host"], identity)
    return JSONResponse({"ticket": token})


def media_call(path, data, content_type="application/octet-stream"):
    token = os.environ.get("MAINTIDOC_MEDIA_API_TOKEN", "")
    if not token:
        raise HTTPException(503, "Audio and video service is unavailable.")
    base_url = os.environ.get("MAINTIDOC_MEDIA_URL", "http://127.0.0.1:8780").rstrip("/")
    request = Request(base_url + path, data, {
        "Authorization": f"Bearer {token}", "Content-Type": content_type,
    })
    try:
        with media_client.open(request, timeout=90) as response:
            result = response.read(8 * 1024 * 1024 + 1)
    except HTTPError as exc:
        raise HTTPException(422 if exc.code == 422 else 503, "Could not process the media.") from exc
    except (URLError, TimeoutError) as exc:
        raise HTTPException(503, "Audio and video service is unavailable.") from exc
    if len(result) > 8 * 1024 * 1024:
        raise HTTPException(422, "Media output is too large.")
    return result


def attachment(value, limit):
    if not isinstance(value, str) or len(value) > (limit + 2) // 3 * 4:
        raise HTTPException(413, "Media exceeds the size limit.")
    raw = b64decode(value, validate=True)
    if not raw or len(raw) > limit:
        raise HTTPException(413, "Media is empty or exceeds the size limit.")
    return raw


async def conversation(socket):
    from .security import require
    from .web import answer_request

    protocols = socket.scope.get("subprotocols", [])
    origin = urlsplit(socket.headers.get("origin", ""))
    host = socket.headers.get("host")
    if (len(protocols) != 2 or protocols[0] != "maintidoc" or origin.netloc != host
            or (origin.scheme != "https" and origin.hostname not in {"127.0.0.1", "localhost"})):
        await socket.close(code=1008)
        return
    entry = tickets.pop(protocols[1], None)
    if not entry or entry[0] <= monotonic() or entry[1] != host:
        await socket.close(code=1008)
        return
    socket.scope.setdefault("state", {})["identity"] = entry[2]
    await socket.accept(subprotocol="maintidoc")
    try:
        raw = await asyncio.wait_for(socket.receive_text(), timeout=15)
        if len(raw) > max_message:
            raise HTTPException(413, "Message exceeds the size limit.")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("question", ""), str):
            raise ValueError()
        names = data.get("files", [data.get("file")])
        if not isinstance(names, list) or not 1 <= len(names) <= 5 or not all(isinstance(name, str) for name in names):
            raise ValueError()
        for name in names:
            require(socket, source=name)
        if turns.locked():
            raise HTTPException(429, "MaintiDoc is busy. Try again shortly.")
        async with turns:
            await socket.send_json({"event": "phase", "text": "Searching authorized evidence"})
            language = "en"
            voice = data.pop("audio", None)
            if voice is not None:
                await socket.send_json({"event": "phase", "text": "Transcribing audio"})
                audio = attachment(voice, 12 * 1024 * 1024)
                transcript = json.loads(await run_in_threadpool(media_call, "/transcribe", audio))
                if not transcript.get("text"):
                    raise HTTPException(422, "No speech detected.")
                data["question"] = " ".join(filter(None, (data.get("question"), transcript["text"])))
                language = transcript.get("language") or "en"
                await socket.send_json({"event": "transcript", "text": transcript["text"]})
            video = data.pop("video", None)
            if video is not None:
                await socket.send_json({"event": "phase", "text": "Sampling recorded video"})
                frames = await run_in_threadpool(media_call, "/frames", attachment(video, 20 * 1024 * 1024))
                data["image"] = b64encode(frames).decode("ascii")
            if data.get("image") and not data.get("question", "").strip():
                data["question"] = "What can you verify about this image using the selected manual?"
            data.update(answer=True, agent=True, general=True)
            await socket.send_json({"event": "phase", "text": "Checking the answer and citations"})
            result = await answer_request(socket, data)
            text = result.get("response")
            citations = set(result.get("citations", []))
            if not text and result.get("retrieval_reason") == "no_exact_identifier":
                text = "Je ne trouve pas ce code dans le manuel sélectionné. Pouvez-vous vérifier son identifiant ?"
            elif not text:
                excerpts = [item for item in result.get("evidence", []) if item.get("text")][:2]
                if excerpts:
                    text = "Je n’ai pas pu confirmer la réponse. Voici les extraits les plus proches :\n\n" + "\n\n".join(
                        item["text"][:350].strip() for item in excerpts
                    )
                    citations = {item["id"] for item in excerpts}
                else:
                    text = "Je n’ai pas trouvé de passage pertinent. Pouvez-vous préciser la question ?"
            references = [{"page": item["page"], "source": item["source"], "url": item["page_url"]}
                          for item in result.get("evidence", []) if item["id"] in citations]
            for start in range(0, len(text), 128):
                await socket.send_json({"event": "text", "text": text[start:start + 128]})
            await socket.send_json({"event": "citations", "items": references, "status": result["status"]})
            if voice is not None or data.get("speak") is True:
                await socket.send_json({"event": "phase", "text": "Preparing spoken reply"})
                payload = json.dumps({"text": text[:2000], "language": language}).encode()
                audio = await run_in_threadpool(media_call, "/speak", payload, "application/json")
                await socket.send_bytes(audio)
            await socket.send_json({"event": "done"})
    except WebSocketDisconnect:
        return
    except HTTPException as exc:
        await socket.send_json({"event": "error", "text": exc.detail})
    except (ValueError, TypeError, KeyError, TimeoutError):
        await socket.send_json({"event": "error", "text": "Invalid browser request."})
    finally:
        if socket.application_state.name == "CONNECTED" and socket.client_state.name == "CONNECTED":
            await socket.close()
