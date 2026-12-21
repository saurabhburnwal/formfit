"""Format conversion worker. Also runs unmodified inside a Luxor session."""
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from PIL import Image, ImageOps, UnidentifiedImageError
import pypdfium2 as pdfium

from formfit.rules import MAX_FILE, MAX_PIXELS, FitError, Rules

Image.MAX_IMAGE_PIXELS = MAX_PIXELS


def check_pixels(w, h):
    if min(w, h) < 1 or max(w, h) > 16000 or w * h > MAX_PIXELS:
        raise FitError("Use an image up to 24 megapixels and 16,000 pixels per side.")


def load_photo(data):
    if data[4:8] == b"ftyp" and data[8:12] in (b"heic", b"heix", b"mif1", b"hevc"):
        if not shutil.which("heif-convert"):
            raise FitError("HEIC processing is unavailable here. Export this photo as a JPG.")
        with TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "input.heic", Path(tmp) / "frame.png"
            src.write_bytes(data)
            try:
                subprocess.run(["heif-convert", str(src), str(dst)], check=True,
                               capture_output=True, timeout=15)
                data = dst.read_bytes()
            except (subprocess.SubprocessError, OSError):
                raise FitError("This HEIC could not be read. Try a single JPG photo.") from None
    try:
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as img:
            check_pixels(*img.size)
            if getattr(img, "is_animated", False):
                raise FitError("Choose a still image instead of an animation.")
            fmt = img.format
            img = ImageOps.exif_transpose(img)
            alpha = "A" in img.getbands() or "transparency" in img.info
            img = img.convert("RGBA" if alpha else "RGB")
            img.info.clear()
            return img, fmt
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError, SyntaxError):
        raise FitError("Can't read this file. Try a JPG, PNG, WebP, HEIC or unencrypted PDF.") from None


def opaque(img):
    if img.mode == "RGB":
        return img
    bg = Image.new("RGB", img.size, "white")
    bg.paste(img, mask=img.getchannel("A"))
    return bg


def reshape(img, rules):
    w, h = rules.width, rules.height
    if not w and not h:
        return img
    w = w or max(1, round(img.width * h / img.height))
    h = h or max(1, round(img.height * w / img.width))
    check_pixels(w, h)
    if rules.resize == "pad":
        return ImageOps.pad(img, (w, h), Image.Resampling.LANCZOS, color="white")
    return ImageOps.fit(img, (w, h), Image.Resampling.LANCZOS)


def encode(img, fmt, q):
    out = BytesIO()
    if fmt == "PNG":
        if q < 100:
            img = img.quantize(colors=max(2, round(q / 99 * 256)))
        img.save(out, "PNG", optimize=True)
    elif fmt == "JPEG":
        img.save(out, "JPEG", quality=q, optimize=True, subsampling=0 if q >= 93 else 2)
    else:
        img.save(out, "WEBP", quality=q, method=3)
    return out.getvalue()


def best(encoder, rules):
    """Find a high quality encoding within both limits. Never pad with fake bytes."""
    lo, hi = 8, 100 if rules.min_bytes else 95
    current = None
    while lo <= hi:
        quality = (lo + hi) // 2
        buf = encoder(quality)
        if len(buf) <= (rules.max_bytes or MAX_FILE):
            current = buf
            lo = quality + 1
        else:
            hi = quality - 1
    if current is not None and len(current) < rules.min_bytes:
        raise FitError("The file is below your minimum even at full quality. Increase the dimensions or lower the minimum.")
    return current


def encode_photo(img, fmt, rules):
    if fmt == "JPEG":
        img = opaque(img)
    for _ in range(12):
        if fmt == "PNG":
            lossless = encode(img, fmt, 100)
            if rules.min_bytes <= len(lossless) <= (rules.max_bytes or MAX_FILE):
                return lossless
        result = best(lambda q: encode(img, fmt, q), rules)
        if result:
            return result
        if rules.width or rules.height or min(img.size) < 32:
            break
        img = img.resize((round(img.width * .75), round(img.height * .75)), Image.Resampling.LANCZOS)
    raise FitError("These dimensions won't fit the size limit. Raise the limit or reduce the dimensions.")


def pdf_pages(data):
    try:
        with pdfium.PdfDocument(data) as doc:
            if not 1 <= len(doc) <= 12:
                raise FitError("Use a PDF with 1–12 pages.")
            pages = []
            pixels = 0
            for page in doc:
                w, h = page.get_size()
                if min(w, h) < 1 or max(w, h) > 8000:
                    raise FitError("This PDF has an unsupported page size.")
                scale = min(2, 1800 / max(w, h))
                pixels += round(w * scale) * round(h * scale)
                if pixels > MAX_PIXELS:
                    raise FitError("This document is too large to render. Try fewer pages.")
                pages.append(page.render(scale=scale).to_pil().convert("RGB"))
                page.close()
            return pages
    except pdfium.PdfiumError:
        raise FitError("Choose a readable PDF without password protection.") from None


def encode_pdf(pages, rules):
    def render(q):
        output = BytesIO()
        pages[0].save(output, "PDF", save_all=True, append_images=pages[1:], resolution=144, quality=q)
        return output.getvalue()

    for _ in range(6):
        result = best(render, rules)
        if result:
            return result
        if min(max(p.size) for p in pages) <= 480:
            break
        pages = [p.resize(tuple(max(1, int(n * .80)) for n in p.size),
                          Image.Resampling.LANCZOS) for p in pages]
    raise FitError("The PDF cannot meet that limit while staying readable. Try a larger size.")


def verify(data, fmt, rules, pages=1):
    if not data or not rules.min_bytes <= len(data) <= (rules.max_bytes or MAX_FILE):
        raise FitError("The result failed its file size check.")
    meta = {"format": fmt, "bytes": len(data)}
    if fmt == "PDF":
        with pdfium.PdfDocument(data) as doc:
            if len(doc) != pages:
                raise FitError("The output PDF failed its page count check.")
        meta["pages"] = pages
    else:
        with Image.open(BytesIO(data)) as img:
            img.load()
            if (fmt != img.format or rules.width not in (0, img.width)
                    or rules.height not in (0, img.height)):
                raise FitError("The result failed its format or dimensions check.")
            meta.update(width=img.width, height=img.height)
    return meta


def convert(data, rules):
    if not data or len(data) > MAX_FILE:
        raise FitError("Choose a nonempty file up to 15 MB.")
    if data[:5] == b"%PDF-":
        pages = pdf_pages(data)
        if len(pages) > 1 and (rules.format not in ("", "PDF") or rules.width or rules.height):
            raise FitError("Use a single-page PDF to convert it to an image.")
        source = "PDF"
        fmt = rules.format or ("JPEG" if rules.width or rules.height else "PDF")
    else:
        img, source = load_photo(data)
        pages = [img]
        fmt = rules.format or ("JPEG" if rules.max_bytes else source)
    if fmt == "PDF":
        if source == "PDF" and rules.min_bytes <= len(data) <= (rules.max_bytes or MAX_FILE):
            out = data
        else:
            out = encode_pdf([opaque(p) for p in pages], rules)
    else:
        out = encode_photo(reshape(pages[0], rules), fmt, rules)
    return out, verify(out, fmt, rules, len(pages))


if __name__ == "__main__":
    try:
        payload = sys.stdin.buffer.read(MAX_FILE + 1)
        result, info = convert(payload, Rules(**json.loads(sys.argv[1])))
        sys.stdout.buffer.write(json.dumps(info).encode() + b"\n" + result)
    except FitError as exc:
        print(json.dumps({"error": str(exc)}))
