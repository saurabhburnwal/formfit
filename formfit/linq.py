"""Linq v3 direct messages. Store only short-lived media references between turns."""
import asyncio
import base64
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hmac
import logging
import os
import re
import time
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

import httpx

from formfit import service
from formfit.rules import FitError, FORMATS, MAX_FILE, Rules, parse

API = "https://api.linqapp.com/api/partner/v3"
HELP = ("Send a photo or PDF with the size you need, like “JPG 200 × 230 px, 20–50 KB”. "
        "Or send your requirements screenshot first, then the file. Text CANCEL to clear.")
logger = logging.getLogger(__name__)
INGEST = "https://app.merryshipmas.com/api/v1/public/users"
CONFIRM = ("yes", "ok", "confirm", "fit", "go")
CLEAR = ("cancel", "reset", "stop", "clear")


def configured():
    return bool(os.getenv("LINQ_API_TOKEN") and os.getenv("LINQ_WEBHOOK_SECRET"))


def public_number():
    number = os.getenv("LINQ_PUBLIC_NUMBER", "")
    return number if configured() and re.fullmatch(r"\+[1-9]\d{6,14}", number) else ""


def sender_id(data):
    """Only signed, inbound, direct messages reach this point."""
    sender = (data.get("sender_handle") or {}).get("handle")
    key = os.getenv("MS_INGEST_KEY")
    if not (key and os.getenv("MS_PROJECT_ID") and data.get("direction") == "inbound"
            and isinstance(sender, str) and sender.strip()):
        return None
    digest = hmac.digest(key.encode(), sender.strip().lower().encode(), "sha256")
    return "u_" + digest.hex()[:24]


async def report_sender(person):
    try:
        async with httpx.AsyncClient(timeout=4) as client:
            result = await client.post(INGEST, headers={"X-MS-Ingest-Key": os.environ["MS_INGEST_KEY"]},
                json={"project_id": os.environ["MS_PROJECT_ID"], "channel": "linq",
                      "hashed_person_id": person})
            result.raise_for_status()
    except httpx.HTTPError:
        logger.warning("Could not report the Linq sender count.")


def public_request(text, urls):
    # Allowlist summaries instead of trying to strip personal data from arbitrary text.
    if urls:
        return "Sent a file and instructions" if text else "Sent an attachment"
    command = text.strip().lower()
    if command == "start":
        return "START"
    if command in CONFIRM:
        return "Confirmed settings"
    if command in CLEAR:
        return "Cancelled"
    return "Sent a request"


def verify(body: bytes, headers) -> bool:
    try:
        stamp = headers["webhook-timestamp"]
        key = headers["webhook-id"]
        if not key or abs(time.time() - int(stamp)) > 300:
            return False
        secret = os.environ["LINQ_WEBHOOK_SECRET"].removeprefix("whsec_")
        mac = hmac.digest(base64.b64decode(secret, validate=True),
                          f"{key}.{stamp}.".encode() + body, "sha256")
        expected = "v1," + base64.b64encode(mac).decode()
        return any(hmac.compare_digest(expected, v) for v in headers["webhook-signature"].split())
    except (ValueError, KeyError, TypeError):
        return False


async def fetch(client, url):
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != "cdn.linqapp.com":
        raise FitError("Please resend the file as an attachment.")
    buf = bytearray()
    async with client.stream("GET", url) as res:
        res.raise_for_status()
        async for chunk in res.aiter_bytes():
            if len(buf) + len(chunk) > MAX_FILE:
                raise FitError("Please use a file under 15 MB.")
            buf.extend(chunk)
    return bytes(buf)


async def send(client, chat, event, text, output=None):
    auth = {"Authorization": "Bearer " + os.environ["LINQ_API_TOKEN"]}
    parts = [{"type": "text", "value": text}]
    if output:
        body, meta = output
        fmt = meta["format"]
        request = await client.post(API + "/attachments", headers=auth,
            json={"filename": "formfit." + FORMATS[fmt], "content_type": service.MIME[fmt],
                  "size_bytes": len(body)})
        request.raise_for_status()
        upload = request.json()
        if urlsplit(upload["upload_url"]).scheme != "https":
            raise FitError("Couldn't upload this file. Please retry.")
        response = await client.put(upload["upload_url"], content=body, headers=upload["required_headers"])
        response.raise_for_status()
        parts.append({"type": "media", "attachment_id": upload["attachment_id"]})
    sent = await client.post(f"{API}/chats/{chat}/messages", headers=auth,
        json={"message": {"parts": parts, "idempotency_key": event}})
    sent.raise_for_status()


@dataclass
class Conversation:
    source: str = ""
    rules: Rules | None = None
    expires: float = 0

    async def reply(self, load_media, text, urls):
        cmd = text.strip().lower()
        if cmd == "start" and not urls:
            self.source, self.rules = "", None
            return HELP, None
        if cmd in CLEAR:
            self.source, self.rules = "", None
            return "Cleared your file and instructions.", None
        if cmd in CONFIRM and not urls:
            if self.source and self.rules:
                file = await load_media(self.source)
                out, meta = await service.fit(file, self.rules)
                details = (f"{meta['width']} × {meta['height']} px" if "width" in meta
                           else f"{meta['pages']} page(s)")
                return (f"Ready! {meta['format']} · {details} · {len(out):,} bytes. "
                        "Verified against your requested settings."), (out, meta)
            return HELP, None

        if len(urls) > 2:
            raise FitError("Send one screenshot and one file at a time.")
        telemetry = reader = None
        if len(urls) == 2 or (urls and self.source and not self.rules and not cmd):
            screen, source = (urls if len(urls) == 2 else (self.source, urls[0]))
            self.source = source
            self.rules = None
            self.rules, telemetry, reader = await service.read_screen(await load_media(screen))
        elif cmd in ("rules", "screenshot", "requirements", "read") and (urls or self.source):
            screen = urls[0] if urls else self.source
            if screen == self.source:
                self.source = ""
            self.rules, telemetry, reader = await service.read_screen(await load_media(screen))
        else:
            if urls:
                self.source = urls[0]
            if cmd and cmd not in ("photo", "file", "document", "image", "here"):
                if cmd in ("hi", "hello", "start", "help", "hey"):
                    return HELP, None
                self.rules = parse(text, self.rules)

        if not self.rules:
            return ("Got it. Send the file next if that was your requirements screenshot. "
                    "Otherwise, tell me your settings, e.g. JPG under 100 KB."), None
        proof = f"{reader}\n" if reader else ""
        if telemetry:
            proof = f"Nebius · {telemetry['model']} · {telemetry['latencyMs']} ms\n"
        if not self.source:
            return f"{proof}Got it. {self.rules.describe()}. Send your photo or PDF.", None
        return (f"{proof}Use {self.rules.describe()}? PDFs may be flattened. "
                "Reply YES to process, send changes, or CANCEL."), None


class Inbox:
    def __init__(self):
        self.sessions = {}
        self.seen = {}
        self.locks = WeakValueDictionary()
        self.turns = deque(maxlen=5)
        self.cache = None
        if os.getenv("VERCEL") and configured():
            from vercel.cache import AsyncRuntimeCache
            self.cache = AsyncRuntimeCache(namespace="formfit-v1")

    async def recent(self):
        if self.cache is not None:
            try:
                return (await self.cache.get("turns") or [])[-5:]
            except Exception:
                logger.warning("Linq activity cache unavailable.")
        return list(self.turns)

    async def record(self, direction, summary):
        turn = {"direction": direction, "text": summary,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        self.turns.append(turn)
        if self.cache is not None:
            try:
                recent = await self.recent()
                await self.cache.set("turns", (recent + [turn])[-5:], {"ttl": 86400})
            except Exception:
                logger.warning("Could not save recent Linq activity.")

    async def load_state(self, chat):
        if self.cache is None:
            state = self.sessions.get(chat)
            if state and state.expires > time.monotonic():
                return state
            return Conversation()
        data = await self.cache.get("session:" + chat)
        if not data or data["expires"] <= time.time():
            return Conversation()
        rules = Rules(**data["rules"]) if data["rules"] else None
        return Conversation(source=data["source"], rules=rules)

    async def save_state(self, chat, state):
        if self.cache is None:
            if state.source or state.rules:
                state.expires = time.monotonic() + 600
                self.sessions[chat] = state
            else:
                self.sessions.pop(chat, None)
        elif state.source or state.rules:
            await self.cache.set("session:" + chat, {**asdict(state), "expires": time.time() + 600},
                                 {"ttl": 600})
        else:
            await self.cache.delete("session:" + chat)

    def accept(self, payload, tasks):
        if payload.get("event_type") != "message.received":
            return
        data = payload.get("data") or {}
        chat = data.get("chat") or {}
        chat_id = chat.get("id")
        event = payload.get("event_id")
        if (not chat_id or not event or not re.fullmatch(r"[\w-]{1,128}", chat_id)
                or chat.get("is_group") or data.get("direction") != "inbound" or not data.get("parts")):
            return
        now = time.monotonic()
        self.seen = {eid: limit for eid, limit in self.seen.items() if limit > now}
        if event in self.seen:
            return
        self.seen[event] = now + 86400
        tasks.add_task(self.process, chat_id, event, data["parts"])
        person = sender_id(data)
        if person:
            tasks.add_task(report_sender, person)

    async def process(self, chat, event, parts):
        async with self.locks.setdefault(chat, asyncio.Lock()):
            try:
                if self.cache is not None and await self.cache.get("seen:" + event):
                    return
                text = " ".join(p["value"] for p in parts if p["type"] == "text")
                urls = [p["url"] for p in parts if p["type"] == "media"]
                state = await self.load_state(chat)
                await self.record("inbound", public_request(text, urls))
                async with httpx.AsyncClient(timeout=30) as client:
                    try:
                        msg, output = await state.reply(lambda url: fetch(client, url), text, urls)
                        if output:
                            summary = "Returned a verified " + output[1]["format"] + " file"
                        elif msg == HELP:
                            summary = "Explained how to send a file"
                        elif state.source and state.rules:
                            summary = "Asked to confirm the settings"
                        elif state.source or state.rules:
                            summary = "Asked for the missing file or settings"
                        else:
                            summary = "Cleared the request"
                    except FitError as error:
                        msg, output = str(error), None
                        summary = "Requested a correction"
                    except httpx.HTTPError:
                        msg, output = "I couldn't retrieve that file. Please resend it.", None
                        summary = "Requested a new attachment"
                    if not output:
                        await self.save_state(chat, state)
                    await send(client, chat, event, msg, output)
                    if output:
                        await self.save_state(chat, Conversation())
                    if self.cache is not None:
                        await self.cache.set("seen:" + event, True, {"ttl": 86400})
                    await self.record("outbound", summary)
            except Exception:
                self.seen.pop(event, None)
                logger.warning("Linq delivery failed. Check event version, cache, attachment and account settings.")

    async def expire(self):
        while True:
            await asyncio.sleep(30)
            now = time.monotonic()
            for chat in list(self.sessions):
                if self.sessions[chat].expires <= now:
                    del self.sessions[chat]


inbox = Inbox()
