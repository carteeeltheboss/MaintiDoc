"""WhatsApp Cloud API transport for the existing read-only document workflow."""

from contextlib import asynccontextmanager
from base64 import b64encode
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
from threading import Event, Thread
from urllib.parse import urljoin, urlsplit

import httpx
from psycopg import Error as DatabaseError
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse, PlainTextResponse

from .db import connect
from .maintenance import MaintenanceError, get_equipment_history, get_open_tickets

LOGGER = logging.getLogger(__name__)
WEBHOOK = "/webhooks/whatsapp"
FIELDS = ("GRAPH_VERSION", "PHONE_NUMBER_ID", "ACCESS_TOKEN", "APP_SECRET", "VERIFY_TOKEN",
          "ALLOWED_NUMBERS", "DOCUMENT")
MAX_WEBHOOK = 1024 * 1024
MAX_MEDIA = 5 * 1024 * 1024
MEDIA_HOSTS = {"graph.facebook.com", "lookaside.fbsbx.com", "lookaside.facebook.com"}


@dataclass(frozen=True)
class Settings:
    version: str
    phone_id: str
    token: str = field(repr=False)
    app_secret: str = field(repr=False)
    verify_token: str = field(repr=False)
    allowed: frozenset[str] = field(repr=False)
    document: str

    @classmethod
    def from_environment(cls):
        values = {key: os.environ.get(f"WHATSAPP_{key}", "").strip() for key in FIELDS}
        missing = [f"WHATSAPP_{key}" for key, value in values.items() if not value]
        if missing:
            return None, missing
        numbers = frozenset(part.strip().removeprefix("+") for part in values["ALLOWED_NUMBERS"].split(","))
        if not all(re.fullmatch(r"[1-9][0-9]{6,14}", number) for number in numbers):
            return None, ["WHATSAPP_ALLOWED_NUMBERS"]
        if not re.fullmatch(r"v[0-9]+\.[0-9]+", values["GRAPH_VERSION"]):
            return None, ["WHATSAPP_GRAPH_VERSION"]
        if not re.fullmatch(r"[0-9]{1,30}", values["PHONE_NUMBER_ID"]):
            return None, ["WHATSAPP_PHONE_NUMBER_ID"]
        return cls(values["GRAPH_VERSION"], values["PHONE_NUMBER_ID"], values["ACCESS_TOKEN"],
                   values["APP_SECRET"], values["VERIFY_TOKEN"], numbers, values["DOCUMENT"]), []

    def verifies(self, raw: bytes, signature: str):
        expected = "sha256=" + hmac.new(self.app_secret.encode(), raw, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.encode(), signature.encode())


def objects(parent, key):
    value = parent.get(key)
    if isinstance(value, list):
        yield from (item for item in value if isinstance(item, dict))


def incoming(payload, settings):
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return
    for entry in objects(payload, "entry"):
        for change in objects(entry, "changes"):
            value = change.get("value")
            if change.get("field") != "messages" or not isinstance(value, dict):
                continue
            metadata = value.get("metadata")
            if not isinstance(metadata, dict) or metadata.get("phone_number_id") != settings.phone_id:
                continue
            for message in objects(value, "messages"):
                sender, message_id, kind = message.get("from"), message.get("id"), message.get("type")
                if not isinstance(sender, str) or sender not in settings.allowed:
                    continue
                if not isinstance(message_id, str) or not re.fullmatch(r"wamid\.[A-Za-z0-9_+/=.-]{1,250}", message_id):
                    continue
                data = message.get(kind) if kind in ("text", "image") else None
                if not isinstance(data, dict):
                    continue
                question = data.get("body" if kind == "text" else "caption", "")
                media_id = data.get("id") if kind == "image" else None
                if not isinstance(question, str) or "\x00" in question:
                    continue
                if kind == "image" and (not isinstance(media_id, str) or not re.fullmatch(r"[0-9]{1,30}", media_id)):
                    continue
                question = question.strip()[:2000]
                if question or media_id:
                    yield message_id, settings.phone_id, sender, settings.document, question, media_id


class CloudAPI:
    def __init__(self, settings, http):
        self.settings = settings
        self.http = http
        self.base = f"https://graph.facebook.com/{settings.version}"
        self.headers = {"Authorization": f"Bearer {settings.token}"}

    def media(self, media_id):
        reply = self.http.get(f"{self.base}/{media_id}", headers=self.headers,
                              params={"phone_number_id": self.settings.phone_id})
        reply.raise_for_status()
        meta = reply.json()
        if meta.get("mime_type") not in ("image/jpeg", "image/png"):
            raise ValueError("Unsupported media type")
        url = meta["url"]
        for _ in range(3):
            target = urlsplit(url)
            if (target.scheme != "https" or target.hostname not in MEDIA_HOSTS or target.port not in (None, 443)
                    or target.username is not None or target.password is not None):
                raise ValueError("Unexpected media URL")
            with self.http.stream("GET", url, headers=self.headers) as response:
                if response.is_redirect and "location" in response.headers:
                    url = urljoin(url, response.headers["location"])
                    continue
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > MAX_MEDIA:
                        raise ValueError("WhatsApp media is too large")
                    data.extend(chunk)
                expected = meta.get("sha256")
                if expected:
                    digest = hashlib.sha256(data)
                    if not isinstance(expected, str) or not (
                        hmac.compare_digest(digest.hexdigest().encode(), expected.lower().encode())
                        or hmac.compare_digest(b64encode(digest.digest()), expected.encode())
                    ):
                        raise ValueError("WhatsApp media digest does not match")
                return bytes(data)
        raise ValueError("Too many media redirects")

    def send(self, sender, message_id, body):
        response = self.http.post(f"{self.base}/{self.settings.phone_id}/messages", headers=self.headers, json={
            "messaging_product": "whatsapp", "recipient_type": "individual", "to": sender,
            "context": {"message_id": message_id}, "type": "text",
            "text": {"body": body, "preview_url": False},
        })
        response.raise_for_status()
        return response.json()["messages"][0]["id"]


def maintenance_lookup(question):
    command, _, equipment = question.partition(" ")
    command, equipment = command.lower(), equipment.strip()
    if command not in ("/historique", "/tickets"):
        return None
    if not equipment:
        return f"Indiquez un équipement après {command}."
    try:
        with connect() as conn:
            if command == "/historique":
                data = get_equipment_history(conn, equipment)
                lines = [str(event["summary"])[:220] for event in data["events"][:5]]
            else:
                data = get_open_tickets(conn, equipment)
                lines = [str(ticket["payload"]["title"])[:220] for ticket in data["tickets"][:5]]
    except MaintenanceError:
        return "Équipement inconnu."
    return f"Données de démonstration · {equipment}\n" + "\n".join(lines or ["Aucun résultat."])


def response_text(result, document, *, has_image, visual_only):
    if result["status"] == "answered" and result["response"]:
        selected = [item for item in result["evidence"] if item["id"] in result["citations"]]
        text = result["response"].strip()[:3000]
    elif has_image:
        selected = [item for item in result["evidence"] if item["image_cosine"] is not None][:3]
        lines = [f"• p. {item['page']} · cosinus {item['image_cosine']:.3f}" for item in selected]
        text = "Images similaires dans le PDF\n" + "\n".join(lines) if lines else "Aucune image retrouvée dans le PDF."
        text += "\nAjoutez une légende pour poser une question." if visual_only else "\nLa question reste sans réponse vérifiée."
    elif result["status"] == "unavailable":
        return "Le moteur de réponse local est indisponible."
    else:
        return "Je n’ai pas trouvé de réponse vérifiable dans le PDF."
    if selected:
        pages = ", ".join(f"p. {page}" for page in sorted({item["page"] for item in selected}))
        text += f"\n\nSource · {Path(document).name} · {pages}"
    return text


class WhatsAppChannel:
    def __init__(self, search, validate_image):
        self.search = search
        self.validate_image = validate_image

    @asynccontextmanager
    async def lifespan(self, _app):
        settings, _ = Settings.from_environment()
        stop = Event()
        if settings:
            Thread(target=self.worker, args=(settings, stop), name="maintidoc-whatsapp", daemon=True).start()
        try:
            yield
        finally:
            stop.set()

    async def verify(self, request):
        settings, _ = Settings.from_environment()
        params = request.query_params
        challenge = params.get("hub.challenge", "")
        token = params.get("hub.verify_token", "")
        if (not settings or params.get("hub.mode") != "subscribe" or not re.fullmatch(r"[0-9]{1,40}", challenge)
                or not hmac.compare_digest(token.encode(), settings.verify_token.encode())):
            raise HTTPException(403, "Webhook verification refused.")
        return PlainTextResponse(challenge)

    async def receive(self, request):
        settings, _ = Settings.from_environment()
        if not settings:
            raise HTTPException(503, "WhatsApp is not configured.")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_WEBHOOK:
                raise HTTPException(413, "Webhook body too large.")
            body.extend(chunk)
        if not settings.verifies(body, request.headers.get("x-hub-signature-256", "")):
            raise HTTPException(403, "Invalid webhook signature.")
        try:
            messages = list(incoming(json.loads(body), settings))
        except (ValueError, RecursionError) as exc:
            raise HTTPException(400, "Invalid webhook JSON.") from exc
        if messages:
            try:
                await run_in_threadpool(self.enqueue, messages)
            except DatabaseError as exc:
                raise HTTPException(503, "Webhook inbox unavailable.") from exc
        return PlainTextResponse("OK")

    @staticmethod
    def enqueue(messages):
        with connect() as conn, conn.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO whatsapp_inbox (message_id, phone_number_id, sender, document, question, media_id)
                VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (message_id) DO NOTHING
            """, messages)

    def status(self, _request):
        settings, missing = Settings.from_environment()
        if not settings:
            return JSONResponse({"status": "configuration_required", "fields": missing, "webhook": WEBHOOK})
        try:
            with connect() as conn:
                counts = dict((row["state"], row["count"]) for row in conn.execute("""
                    SELECT state, count(*) AS count FROM whatsapp_inbox WHERE phone_number_id=%s GROUP BY state
                """, (settings.phone_id,)).fetchall())
        except DatabaseError:
            return JSONResponse({"status": "inbox_unavailable", "webhook": WEBHOOK})
        return JSONResponse({
            "status": "cloud_accepted" if counts.get("sent") else "configured",
            "webhook": WEBHOOK, "document": Path(settings.document).name, "counts": counts,
        })

    def worker(self, settings, stop):
        with httpx.Client(timeout=20, follow_redirects=False, trust_env=False) as http:
            cloud = CloudAPI(settings, http)
            while not stop.is_set():
                try:
                    if self.process_one(settings, cloud):
                        continue
                except Exception:
                    LOGGER.error("WhatsApp inbox processing failed")
                stop.wait(1.5)

    def process_one(self, settings, cloud):
        # Serialize across server processes so a follow-up sees the preceding turn.
        with connect() as conn:
            if not conn.execute("SELECT pg_try_advisory_lock(1873214902) AS acquired").fetchone()["acquired"]:
                return False
            row = conn.execute("""
                UPDATE whatsapp_inbox SET state='processing' WHERE sequence=(
                    SELECT sequence FROM whatsapp_inbox WHERE phone_number_id=%s AND state='pending'
                    ORDER BY sequence LIMIT 1
                ) RETURNING *
            """, (settings.phone_id,)).fetchone()
            conn.commit()
            if row is None:
                return False

            def update(state, outgoing_id=None):
                conn.execute("UPDATE whatsapp_inbox SET state=%s, outgoing_id=%s WHERE sequence=%s",
                             (state, outgoing_id, row["sequence"]))
                conn.commit()

            if row["sender"] not in settings.allowed or row["document"] != settings.document:
                update("failed")
                return True
            try:
                body = self.reply(conn, row, cloud)
            except Exception:
                conn.rollback()
                update("failed")
                return True
            update("sending")
            try:
                outgoing_id = cloud.send(row["sender"], row["message_id"], body)
            except Exception:
                update("delivery_uncertain")
                return True
            update("sent", outgoing_id)
            return True

    def reply(self, conn, row, cloud):
        question = row["question"]
        if not row["media_id"] and question.startswith("/"):
            return maintenance_lookup(question) or "Commandes disponibles · /historique et /tickets."
        previous = conn.execute("""
            SELECT question FROM whatsapp_inbox
            WHERE phone_number_id=%s AND sender=%s AND document=%s AND sequence<%s
              AND state='sent' AND question<>'' AND left(question, 1)<>'/'
              AND received_at > clock_timestamp() - interval '24 hours'
            ORDER BY sequence DESC LIMIT 1
        """, (row["phone_number_id"], row["sender"], row["document"], row["sequence"])).fetchone()
        conn.commit()
        image = None
        if row["media_id"]:
            try:
                image = self.validate_image(cloud.media(row["media_id"]))
            except (ValueError, httpx.HTTPError, KeyError):
                return "Impossible de lire cette image. Envoyez un fichier JPG ou PNG."
        result = self.search(row["document"], question, previous["question"] if previous else "", bool(question), image)
        return response_text(result, row["document"], has_image=image is not None, visual_only=not question)
