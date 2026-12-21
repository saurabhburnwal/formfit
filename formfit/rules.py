"""One set of constraints for typed requests, OCR, manual settings and chat."""

import re
from dataclasses import dataclass, replace
from decimal import Decimal

MAX_FILE = 15_000_000
MAX_PIXELS = 24_000_000
FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "PDF": "pdf"}


class FitError(ValueError):
    """A safe explanation that can be shown directly to the user."""


@dataclass(frozen=True)
class Rules:
    format: str = ""
    width: int = 0
    height: int = 0
    min_bytes: int = 0
    max_bytes: int = 0
    resize: str = "crop"

    def __post_init__(self):
        if not isinstance(self.format, str) or (self.format and self.format not in FORMATS):
            raise FitError("Choose JPG, PNG, WebP or PDF as the output format.")
        if self.resize not in ("crop", "pad"):
            raise FitError("Choose crop or fit with padding.")
        if any(type(n) is not int or n < 0 for n in
               (self.width, self.height, self.min_bytes, self.max_bytes)):
            raise FitError("Enter positive whole numbers for dimensions and file sizes.")
        if max(self.width, self.height) > 6000 or self.width * self.height > MAX_PIXELS:
            raise FitError("Use at most 6,000 pixels per side and 24 megapixels in total.")
        if max(self.min_bytes, self.max_bytes) > MAX_FILE:
            raise FitError("The maximum output size is 15 MB.")
        if self.max_bytes and self.max_bytes < self.min_bytes:
            raise FitError("The minimum file size exceeds the maximum.")
        if self.format == "PDF" and (self.width or self.height):
            raise FitError("Remove the pixel dimensions to create a PDF.")

    def describe(self):
        bits = [self.format] if self.format else []
        if self.width and self.height:
            bits.append(f"{self.width} × {self.height} px ({self.resize})")
        elif self.width:
            bits.append(f"{self.width} px wide")
        elif self.height:
            bits.append(f"{self.height} px tall")
        if self.min_bytes:
            bits.append(f"at least {self.min_bytes / 1000:g} KB")
        if self.max_bytes:
            bits.append(f"up to {self.max_bytes / 1000:g} KB")
        return ", ".join(bits)


def parse(text: str, previous: Rules | None = None) -> Rules:
    """Accept unambiguous pixel dimensions, decimal size limits and formats."""
    if len(text) > 2000:
        raise FitError("Send just the upload rules for one file.")
    s = text.lower().replace("–", "-").replace("—", "-").replace("×", "x")
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    found = {}
    formats = re.findall(r"\b(?:jpe?g|png|webp|pdf)\b", s)
    if formats:
        found["format"] = formats[-1].upper().replace("JPG", "JPEG")
    if re.search(r"\b(?:gif|bmp|tiff?|docx|xlsx)\b", s) and not formats:
        raise FitError("Choose JPG, PNG, WebP or PDF for the output.")
    px = r"(?:px|pixels?)?"
    pairs = re.findall(rf"(?<![.\d])(\d+)\s*{px}\s*(?:x|by|\*)\s*(\d+)\b(?!\.\d|\s*(?:mm|cm|inches|in)\b)", s.replace("px", " "))
    if len(set(pairs)) > 1:
        raise FitError("I found several dimensions. Specify one file at a time.")
    if pairs:
        found["width"], found["height"] = map(int, pairs[0])
    else:
        for key, adj in (("width", "wide"), ("height", "tall")):
            match = re.search(rf"\b{key}\s*(?:of|=|:)?\s*(\d+)|\b(\d+)\s*{px}\s*(?:{key}|{adj})\b", s)
            if match:
                found[key] = int(match[1] or match[2])
    if re.search(r"\d\s*(?:mm|cm|inches|dpi)\b", s) and not ("width" in found or "height" in found):
        raise FitError("Give dimensions in pixels, e.g. 600 × 600 px.")
    if re.search(r"\b(?:pad|padding|contain|no crop|without cropping|don't crop|fit inside)\b", s):
        found["resize"] = "pad"
    elif "crop" in s:
        found["resize"] = "crop"

    unit = r"(?:k(?:ilo)?b(?:ytes?)?|m(?:ega)?b(?:ytes?)?|bytes?)\b"
    number = r"\d+(?:\.\d+)?"
    sizes = list(re.finditer(rf"(?:({number})\s*({unit})?\s*(?:-|to|and)\s*)?({number})\s*({unit})", s))
    def size(n, u):
        return int(Decimal(n) * {"b": 1, "k": 1000, "m": 1_000_000}[u[0]])
    for m in sizes:
        low, low_unit, high, high_unit = m.groups()
        if low:
            found["min_bytes"] = size(low, low_unit or high_unit)
        prefix = s[:m.start()].rstrip(" :")[-18:]
        is_min = not low and re.search(r"(?:at least|min(?:imum)?(?: size)?|>=|over|more than)$", prefix)
        if prefix.endswith(("no more than", "not more than")):
            is_min = False
        key = "min_bytes" if is_min else "max_bytes"
        if key in found and found[key] != size(high, high_unit):
            raise FitError("I found conflicting size limits. Enter the desired range manually.")
        found[key] = size(high, high_unit)
    if not found:
        raise FitError("Include a format, pixel dimensions or file size, e.g. JPG under 100 KB.")
    if any(v == 0 for v in found.values()):
        raise FitError("Dimensions and file sizes must be greater than zero.")
    return replace(previous or Rules(), **found)
