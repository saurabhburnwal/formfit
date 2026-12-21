"""Small offline fallback for cropped, high-contrast printed upload instructions.

Match isolated glyphs at several font sizes. This intentionally handles only
short Latin snippets. The UI always offers correction before conversion.
"""
from functools import lru_cache
from itertools import groupby
import re
from string import ascii_letters, digits

from PIL import Image, ImageDraw, ImageFont, ImageOps

from formfit.rules import FitError


def runs(projection):
    i = 0
    for ink, run in groupby(projection):
        length = sum(1 for _ in run)
        if ink:
            yield i, i + length
        i += length


def descriptor(glyph):
    glyph = glyph.crop(glyph.getbbox())
    shape = glyph.resize((14, 18), Image.Resampling.BILINEAR)
    bits = shape.convert("1", dither=Image.Dither.NONE).tobytes()
    return int.from_bytes(bits, "big"), glyph.width / glyph.height


@lru_cache(maxsize=1)
def templates():
    models = []
    for font_name in ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf",
                      "DejaVuSans.ttf", "Inter-Regular.ttf", None):
        for size in (15, 20, 30, 42):
            try:
                font = ImageFont.truetype(font_name, size) if font_name else ImageFont.load_default(size)
            except OSError:
                continue
            for symbol in digits + ascii_letters + "×":
                glyph = Image.new("L", (72, 72))
                ImageDraw.Draw(glyph).text((4, 4), symbol, fill=255, font=font)
                glyph = glyph.point(lambda p: 255 if p > 127 else 0)
                if glyph.getbbox():
                    models.append((*descriptor(glyph), symbol))
    return models


def identify(glyph):
    bitmap, ratio = descriptor(glyph)
    best, result = 62, "?"
    for template, aspect, char in templates():
        distance = (template ^ bitmap).bit_count() + 45 * abs(aspect - ratio)
        if distance < best:
            result, best = char, distance
    return result


def read(img):
    gray = img.convert("L")
    if gray.resize((1,1)).getpixel((0,0)) < 128:
        gray = ImageOps.invert(gray)
    gray = ImageOps.autocontrast(gray)
    mask = gray.point(lambda p: 255 if p < 143 else 0)
    lines = []
    count = 0
    for y, bottom in runs(mask.getprojection()[1]):
        height = bottom - y
        if not 7 <= height <= 160:
            continue
        strip = mask.crop((0, y, mask.width, bottom))
        line = ""
        last = 0
        for x, right in runs(strip.getprojection()[0]):
            count += 1
            if count > 500:
                raise FitError("Crop the screenshot to just the requirements for one file.")
            if x - last > height * .32:
                line += " "
            last = right
            glyph = strip.crop((x, 0, right, height))
            _, top, _, end = glyph.getbbox()
            if end - top < .38 * height:
                line += "-" if right - x > 1.8 * (end - top) else "." if top > .6 * height else " "
            elif right - x < height * 1.55:
                line += identify(glyph)
            else:
                line += " "
        lines.append(line)
    text = re.sub(r"\bJP[0O]\b", "JPG", " ".join(lines), flags=re.I)
    text = re.sub(r"(\d)\s*[x×]\s*(\d+\s*[km]b)\b", r"\1-\2", text, flags=re.I)
    text = re.sub(r"(?<=\d)(?=pixels?\b)", " ", text, flags=re.I)
    # Similar outlines are only interchangeable next to a number.
    text = re.sub(r"(?<=\d)[oO]+", lambda m: "0" * len(m[0]), text)
    return re.sub(r"(?<=\d)[X×](?=\d)", "x", text)
