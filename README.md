# FormFit

[Try FormFit](https://formfit-pi.vercel.app/) · [Check service health](https://formfit-pi.vercel.app/api/health)

FormFit helps people whose application forms reject a photo or PDF. Send the file and its upload requirements to get a checked download in your browser or the original iMessage conversation.

## Run locally

Use Python 3.13 or uv on Linux or macOS. From the project directory, run `./start.sh` and open [FormFit](http://127.0.0.1:8000). The launcher creates a virtual environment and installs missing dependencies on first use. No provider keys are required for the browser demo.

1. Click **Try a sample**. The portrait and the ID photo preset load together.
2. Click **Fit my file** to produce a 200 × 230 JPEG between 20 and 50 KB. Check the crop and download the result.
3. Click **Adjust settings** and select **Screenshot → Read a sample screenshot**. Review the extracted fields. Enter 40 for the maximum size and fit again.
4. Open **Try iMessage** for a browser simulation using the same converter. Click **Send START**, then **Use sample photo**. Send the filled-in request. Change the suggested “Yes” to “under 40 KB instead” and send it, then confirm with **Yes**. Download the JPEG. This calls the same conversation code as Linq without sending a text or adding activity to the live feed.

For local HEIC support, install the system package that provides `heif-convert`. For higher quality local OCR, install Tesseract with English language data. Both are included in the Docker image. Without a vision key or Tesseract, the basic reader matches printed characters on clear, tightly cropped screenshots. Review extracted values before accepting them. It can miss or misread numbers.

## Public deployment

On Vercel, use the FastAPI preset with the included `app.py` entrypoint. The browser upload and result limit is 4 MB on this host. The chat tester limits its download to 3.3 MB before base64 encoding. The Vercel deployment uses the built-in reader unless a Nebius key is configured. It excludes the optional Luxor worker and has no system HEIC converter. Conversation state and recent messages are per instance and may reset or differ between function calls. Use shared storage or a single server for reliable multi-message delivery.

For a persistent server, deploy the included Dockerfile to a host supporting an HTTPS URL, one long-lived process, and the requested PORT. Make sure `GET /` and `GET /api/health` return HTTP 200 without signing in. The health response reports configuration only. It does not contact any provider. Use one replica and one worker because pending chat state lives in process memory. The Docker image includes the optional Luxor SDK. To run locally in Docker, use `docker build -t formfit .` then `docker run --rm -p 127.0.0.1:8000:8000 formfit`. Pass the provider settings through the hosting service's environment. Keep credentials out of source control.

The anonymous endpoints process real files. Apply request, upload and spending limits at the host before opening a public challenge link, especially with paid services enabled. Use test images for public demonstrations.

## Sponsor integrations

Locally, copy `.env.example` to `.env` and fill in the relevant values, then restart the launcher. Never put API credentials in browser JavaScript. The status endpoint shares the selected reader, processing mode, optional public phone number and web counter project ID.

### Linq

- Get a number from the [Merry Shipmas sandbox](https://linqapp.com/s/events/merry-shipmas). Set `LINQ_API_TOKEN`, `LINQ_WEBHOOK_SECRET` (the signing secret from the subscription) and `LINQ_PUBLIC_NUMBER` in international format. Only set the public number if people may use it.
- Subscribe to [message.received](https://docs.linqapp.com/channel/imessage/guides/webhooks/events/) with payload version `2026-02-03` at `https://formfit-pi.vercel.app/webhooks/linq`. The endpoint checks [Standard Webhooks signatures](https://docs.linqapp.com/channel/imessage/guides/webhooks/) using the raw body, event identifier and timestamp.
- From an iPhone, tap **Text START** and send the prefilled START to the sandbox number. Once FormFit replies, send a sample photo with “JPG 200 × 230 px, 20–50 KB”. Reply YES and save the returned file in iMessage. Check the dimensions and size on the phone, then open **Try online → Recent iMessages** on the public page.
- To test screenshot reading instead, start a new conversation with START. Send a requirements screenshot first, then a photo. You can also send both in that order in one message or send the photo with typed requirements. Check the proposed settings, make a correction such as “under 40 KB instead” and reply YES. CANCEL clears pending state.
- FormFit uses [Linq attachment pre-upload](https://docs.linqapp.com/channel/imessage/api/resources/attachments/methods/create/) to send the actual result. Verify the saved file on a real device before recording a demo. Group conversations are ignored.
- The demo inbox keeps incoming attachment references for about ten minutes and deduplicates events for up to 24 hours. A process restart loses pending work. Use durable storage and a retry queue before scaling.

### Public tester and visit counts

- `POST /api/brain` accepts JSON such as `{"message":"START"}`. Keep the returned `state` in the browser. Send `{"message":"JPG 200x230 20-50 KB","sample":true}`, then `{"message":"YES","state":...}` with the returned state. The response includes a reply, file metadata and a base64 download. Only the bundled photo is available to this route. The tester never forwards messages to Linq.
- `GET /api/turns` returns the last five signed inbound messages and successful outbound replies as fixed summaries with timestamps and directions. This in-memory list starts empty. It contains no free text, attachments or user identifiers.
- In Merry Shipmas, open **Connect your app** for FormFit. Set `MS_PROJECT_ID` to the public ID from the web snippet and `MS_INGEST_KEY` to the private ingest key on your server. Leave both unset for local tests.
- Public HTTPS pages load the Merry Shipmas web counter from `https://app.merryshipmas.com/u.js`. For signed inbound direct messages, the server sends a stable `u_` identifier made from the first 24 hexadecimal characters of HMAC-SHA256 over the sender handle. The platform counts distinct identifiers on the Linq channel. Rotating the key changes the identifiers.

### Shelled AI

Use the [crop preview feature brief](SHELLED.md) in a real Shelled session. Keep the share link or build evidence and complete the private feedback form separately.

### Nebius Token Factory

Set `NEBIUS_API_KEY` and choose an available vision-capable model in `NEBIUS_MODEL`. The example uses a Qwen vision model. See [Nebius vision models](https://nebius.com/solutions/vision). Only the requirements screenshot goes to this service. Typed constraints use the local parser. If the configured model fails, use manual settings.

### Luxor Agent Cloud

Set `FORMFIT_WORKER=luxor` and `LUXOR_API_KEY` to opt into real sandbox jobs. The local launcher needs Node 22 and npm for this mode. [Luxor SDK reference](https://luxor.ai/docs/sandbox/sdk).

The bridge in `luxor.mjs` opens an isolated session, transfers the same Python converter used locally, runs it against the input, retrieves its output and closes the session. New VMs need Python 3.12+ with venv and package download access. To skip dependency installation set `LUXOR_SNAPSHOT_ID` to a prepared snapshot with a `.fit` virtual environment in the working directory, Pillow and pypdfium2 from requirements.txt, and optionally heif-convert. Sandbox jobs may incur charges. There is no automatic fallback to local execution on failure.

## Processing details

- The original upload is capped at 15 MB, still images at 24 megapixels, and PDFs at 12 pages with a total rendering budget of 24 megapixels. One KB means 1,000 bytes.
- The converter supports JPG, PNG, WebP and PDF output. With a size target and no explicit output type, a photo defaults to JPEG. For transparency choose PNG or WebP. Exact width and height use a centered crop unless you choose padding. A single dimension preserves the aspect ratio.
- For PDF compression, the original is kept when already within range. Otherwise pages are flattened into images. Text selection, forms and signatures may be lost. Multi-page PDFs stay PDFs. Retain your original.
- Server-side verification checks actual bytes, format, dimensions or page count. It cannot guarantee acceptance by a third-party portal or verify the subject, background or other visual rules.
- The application does not persist original or converted files. HEIC conversion uses a temporary directory. Linq, Nebius and Luxor have separate data policies. Use redacted screenshots. The browser keeps a preview until removed or closed.

## Tests

Run `uv pip install pytest` in the project environment followed by `.venv/bin/python -m pytest -q`. For the browser interaction tests, install the Node dependencies with `npm install` and run `npm test`. The latter uses jsdom and the actual Python converter. Provider traffic is simulated in tests. A real Linq conversation and live provider execution require configured accounts.
