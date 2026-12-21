import asyncio
import base64
import hashlib
import hmac
from io import BytesIO
import json
from pathlib import Path
import time
from urllib.parse import quote

import httpx
import pytest
from PIL import Image

from formfit import linq, service
from formfit.app import app
from formfit.convert import convert, load_photo
from formfit.rules import FitError, Rules, parse


PHOTO = Path("web/assets/portrait.png").read_bytes()
MEDIA = "https://cdn.linqapp.com/attachments/demo.png"
EXAMPLE = "JPG, 200 × 230 px, 20–50 KB"


def run(coro):
    # Keep timeouts bounded even in environments without socket notifications.
    loop = asyncio.new_event_loop()
    def tick():
        loop.call_later(.02, tick)
    tick()
    try:
        return loop.run_until_complete(asyncio.wait_for(coro, timeout=25))
    finally:
        loop.run_until_complete(asyncio.sleep(.01))
        loop.run_until_complete(loop.shutdown_asyncgens())
        loop.close()


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for k in ["FORMFIT_WORKER", "LUXOR_API_KEY", "NEBIUS_API_KEY", "LINQ_API_TOKEN",
              "LINQ_WEBHOOK_SECRET", "LINQ_PUBLIC_NUMBER", "NEBIUS_MODEL_ID", "NEBIUS_MODEL",
              "MS_INGEST_KEY", "MS_PROJECT_ID"]:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(linq, "inbox", linq.Inbox())


@pytest.mark.parametrize("text, target", [
    (EXAMPLE, Rules("JPEG", 200, 230, 20000, 50000)),
    ("200px by 230px JPEG, 20 KB to 50 KB", Rules("JPEG", 200, 230, 20000, 50000)),
    ("JPG 200x230, between 20 and 50 KB", Rules("JPEG", 200, 230, 20000, 50000)),
    ("Convert my PNG to PDF under 1.5 MB", Rules("PDF", max_bytes=1500000)),
    ("WEBP 300px wide", Rules("WEBP", width=300)),
    ("600x600px PNG without cropping", Rules("PNG", 600, 600, resize="pad")),
    ("under 10 KB", Rules(max_bytes=10000)),
    ("300 x 500 px, 1,500 KB", Rules(width=300, height=500, max_bytes=1500000)),
])
def test_parse(text, target):
    assert parse(text) == target


@pytest.mark.parametrize("text", ["please help", "100–50 KB", "0 x 200", "25MB", "300 x 200 PDF",
                                 "20 KB 80 KB", "5x5 cm", "100x200 and 300x200"])
def test_invalid_rules(text):
    with pytest.raises(FitError):
        parse(text)


def test_change():
    assert parse("under 30 KB instead", parse(EXAMPLE)).max_bytes == 30000
    assert parse("under 30 KB instead", parse(EXAMPLE)).height == 230


def test_image_and_metadata():
    out, meta = convert(PHOTO, parse(EXAMPLE))
    im = Image.open(BytesIO(out))
    assert im.size == (200, 230)
    assert im.format == "JPEG" and 20_000 <= len(out) <= 50_000
    assert not im.getexif()
    assert meta["bytes"] == len(out)


def test_screenshot_to_verified_download(monkeypatch):
    monkeypatch.setattr(service, "reader", lambda: "Basic OCR")
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            response = await client.post("/api/requirements", content=Path("web/assets/requirements.png").read_bytes())
            rules = response.json()["rules"]
            assert Rules(**rules) == parse(EXAMPLE)
            out = await client.post("/api/fit", content=PHOTO, headers={"x-formfit": quote(json.dumps(rules))})
            assert Image.open(BytesIO(out.content)).size == (200, 230)
            assert 20_000 <= len(out.content) <= 50_000
            blank = BytesIO()
            Image.new("RGB", (500,300), "white").save(blank,"PNG")
            bad = await client.post("/api/requirements", content=blank.getvalue())
            assert bad.status_code == 422
    run(scenario())


def test_dimensions_and_padding():
    out, _ = convert(PHOTO, Rules("PNG", 200, 100, resize="pad"))
    assert Image.open(BytesIO(out)).getpixel((0, 0)) == (255, 255, 255)
    out, _ = convert(PHOTO, Rules("WEBP", width=175))
    assert Image.open(BytesIO(out)).size == (175, 175)


def test_orientation():
    im = Image.new("RGB", (60, 100))
    exif = im.getexif()
    exif[274] = 6
    file = BytesIO()
    im.save(file, format="JPEG", exif=exif)
    assert load_photo(file.getvalue())[0].size == (100, 60)


def test_pdf_roundtrip():
    pdf, meta = convert(PHOTO, parse("PDF under 1 MB"))
    assert meta["pages"] == 1 and len(pdf) <= 1_000_000
    small, info = convert(pdf, parse("PDF under 100 KB"))
    assert small.startswith(b"%PDF-") and info["pages"] == 1 and len(small) <= 100000
    out, _ = convert(small, parse("jpg 300 x 300"))
    assert Image.open(BytesIO(out)).size == (300, 300)
    keep, _ = convert(small, parse("under 100 KB"))
    assert keep == small


def test_multipage_pdf():
    buf = BytesIO()
    page = Image.open(BytesIO(PHOTO))
    page.save(buf, "PDF", save_all=True, append_images=[page])
    data, meta = convert(buf.getvalue(), parse("PDF under 150KB"))
    assert meta["pages"] == 2 and len(data) <= 150000
    with pytest.raises(FitError):
        convert(data, parse("JPG"))


@pytest.mark.parametrize("data,rules", [
    (b"garbage", "JPG"), (b"%PDF-bad", "PDF"), (b"", "png"),
    (PHOTO, "200x230 JPG 0.1KB"), (PHOTO, "20x20 JPG 50–80KB")
])
def test_refuse_bad_outputs(data, rules):
    with pytest.raises(FitError):
        convert(data, parse(rules))


def test_endpoints():
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            assert "FormFit" in (await client.get("/")).text
            assert (await client.get("/assets/app.js")).is_success
            assert (await client.get("/api/status")).json()["number"] == ""
            assert (await client.post("/webhooks/linq")).status_code == 503
            for settings in ({"text": EXAMPLE}, {"format":"JPEG","width":200,"height":230,"max_bytes":50000}):
                res = await client.post("/api/fit", content=PHOTO,
                    headers={"x-formfit": quote(json.dumps(settings))})
                assert res.status_code == 200
                assert Image.open(BytesIO(res.content)).size == (200, 230)
                assert json.loads(res.headers["x-formfit-result"])["bytes"] == len(res.content)
                assert res.headers["cache-control"] == "no-store"
            for header in ("bad", "{}", '{"max_bytes":-1}'):
                res = await client.post("/api/fit", content=b"bad", headers={"x-formfit":header})
                assert res.status_code == 422
            assert (await client.post("/api/fit", content=b"a"*15000001,
                                      headers={"x-formfit":'{"text":"png"}'})).status_code == 413
    run(scenario())


def test_linq_signed_conversation(monkeypatch):
    monkeypatch.setenv("LINQ_WEBHOOK_SECRET", "whsec_" + base64.b64encode(b"test-secret").decode())
    monkeypatch.setenv("LINQ_API_TOKEN", "test")
    monkeypatch.setenv("MS_PROJECT_ID", "formfit")
    monkeypatch.setenv("MS_INGEST_KEY", "test-ingest")
    monkeypatch.setenv("LINQ_PUBLIC_NUMBER", "+12025550123")
    sent, uploads, visits = [], [], []
    def provider(request):
        if str(request.url) == linq.INGEST:
            assert "authorization" not in request.headers
            assert request.headers["x-ms-ingest-key"] == "test-ingest"
            visits.append(json.loads(request.content))
            return httpx.Response(200)
        if request.url.host == "cdn.linqapp.com":
            assert "authorization" not in request.headers
            return httpx.Response(200, content=PHOTO)
        if request.url.host == "uploads.linqapp.com":
            assert "authorization" not in request.headers
            uploads.append(request.content)
            return httpx.Response(200)
        assert request.headers["authorization"] == "Bearer test"
        if request.url.path.endswith("/attachments"):
            return httpx.Response(200,json={"attachment_id":"test-file", "required_headers":{},
                "upload_url":"https://uploads.linqapp.com/example"})
        assert request.url.path.endswith("/chats/demo/messages")
        sent.append(json.loads(request.content)["message"]["parts"])
        return httpx.Response(200)

    async def scenario():
        make_client = httpx.AsyncClient
        async with make_client(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            def mock_client(**kwargs):
                return make_client(transport=httpx.MockTransport(provider), **kwargs)
            monkeypatch.setattr(httpx, "AsyncClient", mock_client)
            async def event(eid, parts, delta=0, invalid=False, group=False, direction="inbound"):
                body = json.dumps({"event_type":"message.received", "event_id":eid, "data":{
                    "chat":{"id":"demo","is_group":group}, "direction":direction, "parts":parts,
                    "sender_handle":{"handle":"+12025550187"}}}).encode()
                stamp = str(int(time.time())+delta)
                signature = hmac.new(b"test-secret", f"{eid}.{stamp}.".encode()+body, hashlib.sha256).digest()
                return (await client.post("/webhooks/linq",content=body,headers={
                    "webhook-id":eid, "webhook-timestamp":stamp,
                    "webhook-signature":"v1,"+("broken" if invalid else base64.b64encode(signature).decode())
                })).status_code
            def text(s):
                return [{"type":"text","value":s}]
            assert await event("a", text("hello"), invalid=True) == 401
            assert await event("b", text("hello"), delta=-400) == 401
            assert await event("c", text("hello"), group=True) == 200
            assert await event("d", text("hello"), direction="outbound") == 200
            assert not visits and not sent and not (await client.get("/api/turns")).json()["turns"]
            assert (await client.get("/api/status")).json()["number"] == "+12025550123"
            assert (await client.get("/api/health")).json()["linqConfigured"]
            assert await event("start", text("START")) == 200
            assert sent[0][0]["value"] == linq.HELP
            assert await event("first", text(EXAMPLE)) == 200
            assert await event("first", text(EXAMPLE)) == 200
            assert len(sent) == 2 and len(visits) == 2 and not uploads
            assert await event("pic", [{"type":"media","url":MEDIA}]) == 200
            assert "YES" in sent[-1][0]["value"]
            assert await event("adjust", text("under 40KB for Sam, sam@example.org +12025550187")) == 200
            assert not uploads
            assert await event("confirm", text("YES")) == 200
            assert len(uploads) == 1 and 20000 <= len(uploads[0]) <= 40000
            assert Image.open(BytesIO(uploads[0])).size == (200,230)
            assert sent[-1][1]["attachment_id"] == "test-file"
            assert not linq.inbox.sessions
            mirror = await client.get("/api/turns")
            assert len(mirror.json()["turns"]) == 5
            assert mirror.json()["turns"][-1]["direction"] == "outbound"
            assert "JPEG" in mirror.json()["turns"][-1]["text"]
            assert mirror.headers["cache-control"] == "no-store"
            for private in ("12025550187", "Sam", "example.org", "cdn.linqapp", "demo", "test-ingest", "40KB"):
                assert private not in mirror.text
            expected = hmac.new(b"test-ingest", b"+12025550187", hashlib.sha256).hexdigest()[:24]
            assert visits == [{"project_id":"formfit", "channel":"linq", "hashed_person_id":"u_"+expected}] * 5
    run(scenario())


def test_nebius_and_attachment_pair(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "test")
    def provider(request):
        if request.url.host == "cdn.linqapp.com":
            return httpx.Response(200,content=PHOTO)
        assert request.url.host == "api.tokenfactory.nebius.com"
        assert json.loads(request.content)["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
        return httpx.Response(200,json={"choices":[{"message":{"content":EXAMPLE}}]})
    make_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs:make_client(transport=httpx.MockTransport(provider), **kwargs))

    async def scenario():
        async with httpx.AsyncClient() as client:
            state = linq.Conversation()
            msg, _ = await state.reply(lambda url: linq.fetch(client, url), "", [MEDIA, MEDIA])
            assert "YES" in msg and state.rules == parse(EXAMPLE) and "Nebius" in msg
            await state.reply(None, "CANCEL", [])
            assert not state.source and not state.rules
    run(scenario())


def test_brain_fits_a_sample_without_sending_or_recording_messages(monkeypatch):
    monkeypatch.setenv("MS_PROJECT_ID", "formfit")
    monkeypatch.setenv("MS_INGEST_KEY", "test-ingest")
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            assert (await client.get("/api/health")).json()["ok"]
            assert "test-ingest" not in (await client.get("/api/status")).text
            async def turn(message, state=None, sample=False):
                payload = {"message":message, "state":state or {}}
                if sample:
                    payload["sample"] = True
                response = await client.post("/api/brain", json=payload)
                assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
                return response.json()
            start = await turn("START")
            assert "Attach a photo or PDF" in start["reply"]
            request = await turn(EXAMPLE, start["state"], sample=True)
            assert "YES" in request["reply"]
            edit = await turn("under 40 KB instead", request["state"])
            assert edit["state"]["rules"]["max_bytes"] == 40000
            assert edit["state"]["rules"]["min_bytes"] == 20000
            finish = await turn("YES", edit["state"])
            result = base64.b64decode(finish["file"]["data"])
            assert 20000 <= len(result) <= 40000 and len(result) == finish["file"]["meta"]["bytes"]
            assert Image.open(BytesIO(result)).size == (200, 230)
            assert finish["state"] == start["state"]
            assert (await turn("CANCEL", request["state"]))["state"] == start["state"]
            assert (await turn("START", request["state"]))["state"] == start["state"]
            assert "file" not in await turn("YES")
            for bad in ({"message":"YES", "sample":"https://example.org"},
                        {"message":"yes", "state":{"rules":{"width":6001}}}, {"message":1}, []):
                assert (await client.post("/api/brain", json=bad)).status_code == 422
            assert (await client.get("/api/turns")).json() == {"turns":[]}
            assert not linq.inbox.sessions
    run(scenario())


def test_own_file_chat_only_requests_upload_after_confirmation(monkeypatch):
    async def no_sample_or_file(*args):
        pytest.fail("Browser chat must wait for a separate, confirmed upload")
    monkeypatch.setattr(service, "fit", no_sample_or_file)
    monkeypatch.setattr(service, "read_screen", no_sample_or_file)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            async def turn(text, state):
                resp = await client.post("/api/brain", json={"message":text, "state":state})
                assert resp.status_code == 200 and resp.headers["cache-control"] == "no-store"
                return resp.json()
            prompt = await turn("YES", {"attached": True})
            assert "action" not in prompt and "settings" in prompt["reply"]
            review = await turn("JPG 200x230 under 50 KB", prompt["state"])
            assert "YES" in review["reply"] and review["state"]["attached"]
            edit = await turn("under 40 KB instead", review["state"])
            assert "action" not in edit and "40 KB" in edit["reply"]
            confirmed = await turn("Yes", edit["state"])
            assert confirmed["action"] == "fit" and "file" not in confirmed
            assert Rules(**confirmed["settings"]) == parse("JPG 200x230 under 40 KB")
            for command in ("CANCEL", "START"):
                assert (await turn(command, edit["state"]))["state"] == {"sample":False, "rules":None}
            first = await turn("PDF under 1 MB", {})
            attached = await turn("", {**first["state"], "attached":True})
            assert "YES" in attached["reply"] and "action" not in attached
            assert (await turn("yes", attached["state"]))["settings"]["format"] == "PDF"
            for state in ({"sample": True, "attached": True}, {"attached": MEDIA},
                          {"attached": True, "rules": {}}):
                assert (await client.post("/api/brain", json={"message":"YES","state":state})).status_code == 422
            assert (await client.get("/api/turns")).json() == {"turns":[]}
    run(scenario())


def test_screenshot_telemetry_from_nebius_response(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "test-key")
    monkeypatch.setenv("NEBIUS_MODEL_ID", "test/vision")
    def provider(request):
        assert str(request.url) == "https://api.tokenfactory.nebius.com/v1/chat/completions"
        assert json.loads(request.content)["model"] == "test/vision"
        assert request.headers["authorization"] == "Bearer test-key"
        return httpx.Response(200, json={"model":"test/vision-returned",
            "choices":[{"message":{"content":EXAMPLE}}],
            "usage":{"prompt_tokens":100,"completion_tokens":20,"total_tokens":120}})
    async def scenario():
        make_client = httpx.AsyncClient
        async with make_client(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            monkeypatch.setattr(httpx, "AsyncClient",
                                lambda **kw: make_client(transport=httpx.MockTransport(provider), **kw))
            screenshot = Path("web/assets/requirements.png").read_bytes()
            outcome = await client.post("/api/requirements", content=screenshot)
            assert outcome.status_code == 200 and "test-key" not in outcome.text
            assert outcome.json()["reader"] == "Nebius"
            proof = outcome.json()["nebius"]
            assert proof["model"] == "test/vision-returned" and proof["latencyMs"] > 0
            assert proof["total_tokens"] == 120 and proof["tokensPerSec"] > 0
            monkeypatch.delenv("NEBIUS_API_KEY")
            monkeypatch.setattr(service, "reader", lambda: "Basic OCR")
            assert (await client.post("/api/requirements", content=screenshot)).json()["nebius"] is None
    run(scenario())


def test_nebius_quota_falls_back_without_claiming_inference(monkeypatch):
    monkeypatch.setenv("NEBIUS_API_KEY", "test-key")
    screenshot = Path("web/assets/requirements.png").read_bytes()
    calls = []

    def exhausted(request):
        calls.append(request.url.path)
        return httpx.Response(402, json={"error": {"type": "insufficient_quota"}})

    async def scenario():
        make_client = httpx.AsyncClient
        async with make_client(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            monkeypatch.setattr(httpx, "AsyncClient",
                                lambda **kw: make_client(transport=httpx.MockTransport(exhausted), **kw))
            outcome = await client.post("/api/requirements", content=screenshot)
            assert outcome.status_code == 200
            result = outcome.json()
            assert result["reader"] == "Basic OCR" and result["nebius"] is None
            assert Rules(**result["rules"]) == parse(EXAMPLE)
            assert "test-key" not in outcome.text and "insufficient_quota" not in outcome.text

            async def load_media(url):
                return screenshot

            chat = linq.Conversation()
            message, _ = await chat.reply(load_media, "", [MEDIA, MEDIA])
            assert "YES" in message and "Basic OCR" in message and "Nebius" not in message
            assert chat.rules == parse(EXAMPLE)
            assert calls == ["/v1/chat/completions"] * 2
    run(scenario())


def test_vercel_browser_limits_and_converter(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            assert (await client.get("/api/status")).json()["maxUpload"] == 4000000
            headers = {"x-formfit":quote(json.dumps({"text":EXAMPLE}))}
            assert (await client.post("/api/fit",content=b"x"*4000001,headers=headers)).status_code == 413
            result = await client.post("/api/fit",content=PHOTO,headers=headers)
            assert Image.open(BytesIO(result.content)).size == (200, 230)
    run(scenario())


def test_shared_linq_state_and_mirror_between_instances(monkeypatch):
    class Cache:
        def __init__(self):
            self.items = {}
            self.lifetime = {}

        async def get(self, key):
            return self.items.get(key)

        async def set(self, key, value, options):
            self.items[key] = json.loads(json.dumps(value))
            self.lifetime[key] = options["ttl"]

        async def delete(self, key):
            self.items.pop(key, None)

    first, second = linq.Inbox(), linq.Inbox()
    cache = first.cache = second.cache = Cache()
    replies = []

    async def send(client, chat, event, msg, output):
        replies.append((msg, output))

    async def fetch(client, url):
        assert url == MEDIA
        return PHOTO

    monkeypatch.setattr(linq, "send", send)
    monkeypatch.setattr(linq, "fetch", fetch)

    async def scenario():
        parts = [{"type": "media", "url": MEDIA}, {"type": "text", "value": EXAMPLE}]
        await first.process("sample-chat", "request", parts)
        assert "YES" in replies[-1][0]
        assert cache.lifetime["session:sample-chat"] == 600
        await second.process("sample-chat", "request", parts)
        assert len(replies) == 1
        await second.process("sample-chat", "go", [{"type": "text", "value": "YES"}])
        assert replies[-1][1][1]["width"] == 200
        assert "session:sample-chat" not in cache.items
        turns = await first.recent()
        assert len(turns) == 4 and MEDIA not in str(turns)
        await first.process("sample-chat", "again", parts)
        cache.items["session:sample-chat"]["expires"] = time.time() - 1
        await second.process("sample-chat", "late", [{"type": "text", "value": "YES"}])
        assert replies[-1] == (linq.HELP, None)
        assert len(await second.recent()) == 5

    run(scenario())


def test_preview_rules_only():
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
            r = await client.post("/api/rules", content=EXAMPLE)
            assert Rules(**r.json()) == parse(EXAMPLE)
            assert (await client.post("/api/rules", content="0x0")).status_code == 422
            assert (await client.post("/api/rules", content=b"a"*2049)).status_code == 413
    run(scenario())
