import asyncio
from base64 import b64encode
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict
import json
import os
import shutil
from urllib.parse import unquote

from fastapi import FastAPI, BackgroundTasks, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from formfit import linq, service
from formfit.rules import FitError, FORMATS, Rules, parse

WEB = service.ROOT / "web"


@asynccontextmanager
async def lifespan(app):
    cleaner = asyncio.create_task(linq.inbox.expire())
    yield
    cleaner.cancel()
    with suppress(asyncio.CancelledError):
        await cleaner


app = FastAPI(title="FormFit", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.exception_handler(FitError)
async def rejected(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=422)


@app.get("/")
def home():
    return FileResponse(WEB / "index.html")


@app.get("/api/status")
def status():
    return {"reader": service.reader(), "worker": "Luxor" if service.luxor_enabled() else "Local",
            "maxUpload": service.upload_limit(), "heic": bool(shutil.which("heif-convert")),
            "number": linq.public_number(), "webProject": os.getenv("MS_PROJECT_ID", "")}


@app.get("/api/health")
def health():
    return {"ok": True, "linqConfigured": bool(linq.public_number()), "reader": service.reader()}


@app.get("/api/turns")
async def turns():
    return JSONResponse({"turns": await linq.inbox.recent()}, headers={"Cache-Control": "no-store"})


async def limited_body(request, limit=None):
    if limit is None:
        limit = service.upload_limit()
    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > limit:
            raise HTTPException(413, "File exceeds the upload limit.")
        buf.extend(chunk)
    if not buf:
        raise FitError("Select a nonempty file.")
    return bytes(buf)


@app.post("/api/requirements")
async def read(request: Request):
    data = await limited_body(request)
    rules, telemetry, reader = await service.read_screen(data)
    return {"rules": asdict(rules), "description": rules.describe(), "reader": reader, "nebius": telemetry}


@app.post("/api/rules")
async def describe(request: Request):
    # Resolve typed settings for the preview without uploading the source image.
    text = (await limited_body(request, 2048)).decode("utf-8", errors="replace")
    return asdict(parse(text))


async def sample_photo(_):
    # Chat can only fetch this bundled file. A personal file stays in its browser tab.
    return await asyncio.to_thread((WEB / "assets/portrait.png").read_bytes)


BROWSER_HELP = ("Attach a photo or PDF, then send the settings you need, like "
                "“JPG 200 × 230 under 50 KB”. You can also try the sample photo.")


@app.post("/api/brain")
async def brain(request: Request):
    """Replay the same conversation rules without sending messages or recording users."""
    raw = await limited_body(request, 8192)
    try:
        payload = json.loads(raw)
        message = payload.get("message", payload.get("text", ""))
        previous = payload.get("state", {})
        options = previous.get("rules")
        sample = payload.get("sample", previous.get("sample", False))
        attached = payload.get("attached", previous.get("attached", False))
        if not isinstance(message, str) or len(message) > 500 or type(sample) is not bool:
            raise TypeError
        if type(attached) is not bool or (sample and attached):
            raise TypeError
        rules = Rules(**options) if options is not None else None
        if rules and not rules.describe():
            raise ValueError
    except (ValueError, TypeError, AttributeError, RecursionError):
        raise FitError("Send a message of up to 500 characters with valid settings.") from None
    cmd = message.strip().lower()
    if not cmd and not (sample or attached):
        raise FitError("Type START or send your upload rules.")
    if cmd in ("rules", "screenshot", "requirements", "read"):
        raise FitError("Use the Screenshot tab on the main page to read requirements.")
    if attached and cmd in linq.CONFIRM and rules:
        # Only the browser has the bytes. Reuse the bounded binary /api/fit upload
        # after confirmation, with no chat storage, filenames or remote media URLs.
        return JSONResponse({"action": "fit", "settings": asdict(rules)},
                            headers={"Cache-Control": "no-store"})
    source = "browser" if attached else "sample" if sample else ""
    conversation = linq.Conversation(source=source, rules=rules)
    reply, output = await conversation.reply(sample_photo, message, [])
    if reply == linq.HELP:
        reply = BROWSER_HELP
    state = {"sample": conversation.source == "sample",
             "rules": asdict(conversation.rules) if conversation.rules else None}
    if conversation.source == "browser":
        state["attached"] = True
        if not conversation.rules:
            reply = "What settings do you need? Try “JPG 200 × 230 under 50 KB” or “PDF under 1 MB”."
    result = {"reply": reply, "state": state}
    if output:
        body, meta = output
        if os.getenv("VERCEL") and len(body) > 3_300_000:
            raise FitError("The chat download is too large. Try a smaller size or JPEG.")
        result["file"] = {"meta": meta, "data": b64encode(body).decode("ascii")}
        result["state"] = {"sample": False, "rules": None}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


@app.post("/api/fit")
async def process(request: Request):
    try:
        options = json.loads(unquote(request.headers.get("x-formfit", "{}")))
        if not isinstance(options, dict):
            raise FitError("Invalid settings.")
        if "text" in options and isinstance(options["text"], str):
            rules = parse(options["text"])
        else:
            rules = Rules(**options)
    except (json.JSONDecodeError, TypeError):
        raise FitError("Invalid settings. Please check the requirements.") from None
    body, meta = await service.fit(await limited_body(request), rules)
    if len(body) > service.upload_limit():
        raise FitError("The result exceeds this server’s download limit. Try a smaller size or JPEG.")
    fmt = meta["format"]
    return Response(content=body, media_type=service.MIME[fmt],
        headers={"Content-Disposition": 'attachment; filename="formfit.' + FORMATS[fmt] + '"',
                 "X-FormFit-Result": json.dumps(meta), "Cache-Control": "no-store",
                 "X-Content-Type-Options": "nosniff"})


@app.post("/webhooks/linq")
async def hook(request: Request, tasks: BackgroundTasks):
    if not linq.configured():
        raise HTTPException(503, "Linq is not configured.")
    raw = await limited_body(request, 256_000)
    if not linq.verify(raw, request.headers):
        raise HTTPException(401, "Invalid webhook signature.")
    try:
        linq.inbox.accept(json.loads(raw), tasks)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400, "Invalid event.") from None
    return {"ok": True}


app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")
