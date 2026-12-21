# FormFit

[Try FormFit](https://formfit-pi.vercel.app/) · [Check service health](https://formfit-pi.vercel.app/api/health)

FormFit helps people whose application forms reject a photo or PDF. Send the file and its upload requirements to get a checked download in your browser or the original text conversation.

## Run locally

Use Python 3.13 or uv on Linux or macOS. From the project directory, run `./start.sh` and open [FormFit](http://127.0.0.1:8000). The launcher creates a virtual environment and installs missing dependencies on first use. No provider keys are required for the browser demo.

1. Click **Try a sample**. The portrait and the ID photo preset load together.
2. Click **Fit my file** to produce a 200 × 230 JPEG between 20 and 50 KB. Check the crop and download the result.
3. Click **Adjust settings** and select **Screenshot → Read a sample screenshot**. Review the extracted fields. Enter 40 for the maximum size and fit again.
4. Open **Try online** for a browser simulation using the same converter. Click **Send START**, then **Use sample photo**. Send the filled-in request. Change the suggested “Yes” to “under 40 KB instead” and send it, then confirm with **Yes**. Download the JPEG. This calls the same conversation code as Linq without sending a text or adding activity to the live feed.

For local HEIC support, install the system package that provides `heif-convert`. For higher quality local OCR, install Tesseract with English language data. Both are included in the Docker image. Without a vision key or Tesseract, the basic reader matches printed characters on clear, tightly cropped screenshots. Review extracted values before accepting them. It can miss or misread numbers.

## Public deployment

On Vercel, use the FastAPI preset with the included `app.py` entrypoint. The browser upload and result limit is 4 MB on this host. The chat tester limits its download to 3.3 MB before base64 encoding. The Vercel deployment uses the built-in reader unless a Nebius key is configured. It excludes the optional Luxor worker and has no system HEIC converter. When Linq is configured, the [regional runtime cache](https://vercel.com/docs/functions/functions-api-reference/vercel-sdk-python) shares pending settings and attachment references for up to ten minutes. The cache is temporary and can evict entries early. Concurrent messages in different instances can race. Keep the function in one region.

For a persistent server, deploy the included Dockerfile to a host supporting an HTTPS URL, one long-lived process, and the requested PORT. Make sure `GET /` and `GET /api/health` return HTTP 200 without signing in. The health response reports configuration only. It does not contact any provider. Use one replica and one worker because pending chat state lives in process memory. The Docker image includes the optional Luxor SDK. To run locally in Docker, use `docker build -t formfit .` then `docker run --rm -p 127.0.0.1:8000:8000 formfit`. Pass the provider settings through the hosting service's environment. Keep credentials out of source control.

The anonymous endpoints process real files. Apply request, upload and spending limits at the host before opening a public challenge link, especially with paid services enabled. Use test images for public demonstrations.

## Sponsor integrations

Locally, copy `.env.example` to `.env` and fill in the relevant values, then restart the launcher. Never put API credentials in browser JavaScript. The status endpoint shares the selected reader, processing mode, optional public phone number and web counter project ID.

### Linq

- Get a number from the [Merry Shipmas sandbox](https://linqapp.com/s/events/merry-shipmas). Set `LINQ_API_TOKEN`, `LINQ_WEBHOOK_SECRET` (the signing secret from the subscription) and `LINQ_PUBLIC_NUMBER` in international format. Only set the public number if people may use it.
- Subscribe to [message.received](https://docs.linqapp.com/channel/imessage/guides/webhooks/events/) with payload version `2026-02-03` at `https://formfit-pi.vercel.app/webhooks/linq`. The endpoint checks [Standard Webhooks signatures](https://docs.linqapp.com/channel/imessage/guides/webhooks/) using the raw body, event identifier and timestamp.
- On iPhone or Android, tap **Text START** and send the prefilled START to the sandbox number. Once FormFit replies, send a sample photo with “JPG 200 × 230 px, 20–50 KB”. Reply YES and save the returned file in Messages. Check the dimensions and size on the phone, then open **Try online → Recent messages** on the public page.
- To test screenshot reading instead, start a new conversation with START. Send a requirements screenshot first, then a photo. You can also send both in that order in one message or send the photo with typed requirements. Check the proposed settings, make a correction such as “under 40 KB instead” and reply YES. CANCEL clears pending state.
- FormFit uses [Linq attachment pre-upload](https://docs.linqapp.com/channel/imessage/api/resources/attachments/methods/create/) to send the actual result. Verify the saved file on a real device before recording a demo. Group conversations are ignored.
- The local demo inbox keeps incoming attachment references for about ten minutes and deduplicates events for up to 24 hours. A process restart loses pending work. Use durable storage and a retry queue before scaling.

### Public tester and visit counts

- For a personal photo or PDF, use **Try online → Attach file**. Review the suggested settings, send them, optionally make a correction and reply **Yes** to convert. Remove the attachment, send CANCEL or choose Restart to discard a pending file. Browser chat works independently of iMessage and Android messaging.
- The browser holds your attachment while `/api/brain` handles the conversation. Only an `attached` flag, settings and text are sent for review. On confirmation the browser posts the file directly to `/api/fit` for processing and a binary download. The production file limit is 4 MB. No attachment URL or server-side chat record is needed.

- `POST /api/brain` accepts JSON such as `{"message":"START"}`. Keep the returned `state` in the browser. Send `{"message":"JPG 200x230 20-50 KB","sample":true}`, then `{"message":"YES","state":...}` with the returned state. The response includes a reply, file metadata and a base64 download. Only the bundled photo is available to this route. The tester never forwards messages to Linq.
- `GET /api/turns` returns the last five signed inbound messages and successful outbound replies as fixed summaries with timestamps and directions. This list starts empty and is cached for up to a day on Vercel. It contains no free text, attachments or user identifiers.
- In Merry Shipmas, open **Connect your app** for FormFit. Set `MS_PROJECT_ID` to the public ID from the web snippet and `MS_INGEST_KEY` to the private ingest key on your server. Leave both unset for local tests.
- Public HTTPS pages load the Merry Shipmas web counter from `https://app.merryshipmas.com/u.js`. For signed inbound direct messages, the server sends a stable `u_` identifier made from the first 24 hexadecimal characters of HMAC-SHA256 over the sender handle. The platform counts distinct identifiers on the Linq channel. Rotating the key changes the identifiers.

### Shelled AI

Choose **Try a sample → Preview crop**. Switch to padding, set width to 0, then use Undo. Apply restores the selected width, height and resize mode to Manual while keeping the file-size range. Only the instructions go to `POST /api/rules` for parsing. The preview runs in the browser.

Shelled built the first React preview from [this feature request](SHELLED.md). The [integrated implementation](web/assets/crop.js) adapts its drawing, validation and undo logic to the existing browser UI. It calculates padding from the selected image and passes settings to the converter directly.

### Nebius Token Factory

Set `NEBIUS_API_KEY` and `NEBIUS_MODEL_ID` on the server. The default is [nvidia/Nemotron-3.5-Super-VL](https://nebius.com/models/nvidia/Nemotron-3.5-Super-VL). On December 21, 2026 its public endpoint listed $0.30 per million input tokens and $0.90 per million output tokens. Check pricing and model access before enabling paid requests. The older `NEBIUS_MODEL` setting remains supported.

1. Open **Screenshot → Read a sample screenshot**. FormFit sends the requirements image to Token Factory. Typed requests stay local.
2. Compare the model and elapsed milliseconds on the review screen with the `nebius` object in the `/api/requirements` response. Time covers the HTTP request and response. Tokens per second uses the returned completion token count divided by that time. Local OCR has no Nebius badge.
3. Verify usage in your [Token Factory console](https://tokenfactory.nebius.com/). The [inference code](formfit/service.py) and [.env.example](.env.example) contain the model ID. Never publish your actual .env file.

Use a redacted requirements image. If Token Factory rejects a request for insufficient quota (HTTP 402), FormFit tries Basic OCR on the server. The response identifies the reader and returns `null` for `nebius`. Check the billing status in Token Factory before retrying. If the screenshot is unclear, enter the values manually.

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
