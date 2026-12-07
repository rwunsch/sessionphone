"""imgtext_tesseract - the Linux helper behind imgtext.py, over the tesseract CLI.

It keeps imgtext.swift's contract, so imgtext.py reads both the same way:

  imgtext_tesseract.py [--max-pixels N] PATH   -> {"height": H, "lines": [...], "width": W}
  imgtext_tesseract.py --warm                  -> {"height": 0, "lines": [], "width": 0}
                                                  once `tesseract --version` runs

Exit codes: 0 ok, 2 usage, 3 cannot decode, 4 OCR error (tesseract missing,
failed or past its timeout), 5 over the pixel cap. Every exit prints one JSON
object; a failure's object is {"error": "..."}.

The pixel cap is read from the image header BEFORE tesseract decodes
anything: by Pillow when it is installed (it opens lazily, reading the header
only), else by the small header readers below (PNG, GIF, JPEG, BMP, WebP). An
image whose size neither can read is refused (3), never handed over uncapped.

On-device only: tesseract runs locally on the one file, with stdin closed.
No network. The warm-up has no model to load (tesseract reads its traineddata
per run), so it only proves the binary runs.

imgtext.py runs this file as `python -I imgtext_tesseract.py ...` with a
timeout. That kill reaches this process, not its child, so tesseract gets its
own, shorter, timeout here, and a hung tesseract never outlives the call.
"""
from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys

USAGE = "usage: imgtext [--max-pixels N] PATH | imgtext --warm"
DEFAULT_MAX_PIXELS = 50_000_000
TESSERACT_TIMEOUT_S = 8          # under imgtext.OCR_TIMEOUT_S (10), so this process reports it
VERSION_TIMEOUT_S = 20
HEADER_BYTES = 64 * 1024         # enough for a JPEG's SOF behind a normal EXIF block


def emit(obj: dict, code: int) -> int:
    sys.stdout.write(json.dumps(obj, sort_keys=True) + "\n")
    sys.stdout.flush()
    return code


# ---- the size from the header ------------------------------------------------------

def _png(b: bytes):
    if b[:8] == b"\x89PNG\r\n\x1a\n" and b[12:16] == b"IHDR" and len(b) >= 24:
        return struct.unpack(">II", b[16:24])
    return None


def _gif(b: bytes):
    if b[:6] in (b"GIF87a", b"GIF89a") and len(b) >= 10:
        return struct.unpack("<HH", b[6:10])
    return None


def _bmp(b: bytes):
    if b[:2] == b"BM" and len(b) >= 26:
        w, h = struct.unpack("<ii", b[18:26])
        return abs(w), abs(h)
    return None


def _webp(b: bytes):
    if b[:4] != b"RIFF" or b[8:12] != b"WEBP" or len(b) < 30:
        return None
    kind = b[12:16]
    if kind == b"VP8 " and b[23:26] == b"\x9d\x01\x2a":
        w, h = struct.unpack("<HH", b[26:30])
        return w & 0x3FFF, h & 0x3FFF
    if kind == b"VP8L" and b[20:21] == b"\x2f":
        bits = int.from_bytes(b[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if kind == b"VP8X":
        return int.from_bytes(b[24:27], "little") + 1, int.from_bytes(b[27:30], "little") + 1
    return None


_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def _jpeg(b: bytes):
    if b[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(b):
        if b[i] != 0xFF:
            return None
        marker = b[i + 1]
        if marker == 0xFF:               # fill byte
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:   # no length
            i += 2
            continue
        seg = struct.unpack(">H", b[i + 2:i + 4])[0]
        if marker in _SOF:
            if i + 9 > len(b):
                return None
            h, w = struct.unpack(">HH", b[i + 5:i + 9])
            return w, h
        i += 2 + seg
    return None


def _pillow_size(path: str):
    """(width, height) by Pillow, which opens lazily (a header read, nothing
    decodes); None without Pillow or for a file it does not know."""
    try:
        from PIL import Image  # optional
    except ImportError:
        return None
    Image.MAX_IMAGE_PIXELS = None   # the cap is ours, applied by main(), not Pillow's warning
    try:
        with Image.open(path) as im:
            return im.size
    except Exception:  # noqa: BLE001 - not an image Pillow knows: the readers try next
        return None


def header_size(path: str):
    """(width, height) from the file's header, by Pillow if it is installed,
    else by the readers above; None when neither can tell."""
    size = _pillow_size(path)
    if size:
        return size
    try:
        with open(path, "rb") as f:
            b = f.read(HEADER_BYTES)
    except OSError:
        return None
    for reader in (_png, _jpeg, _gif, _webp, _bmp):
        size = reader(b)
        if size:
            return size
    return None


# ---- the run -------------------------------------------------------------------------

def _tesseract(argv: list[str], timeout: float, run=subprocess.run):
    return run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
               stdin=subprocess.DEVNULL, timeout=timeout)


def main(args: list[str], *, run=subprocess.run, which=shutil.which) -> int:
    tess = which("tesseract")
    if args == ["--warm"]:
        if not tess:
            return emit({"error": "no tesseract on PATH"}, 4)
        try:
            r = _tesseract([tess, "--version"], VERSION_TIMEOUT_S, run)
        except (OSError, subprocess.SubprocessError) as e:
            return emit({"error": f"tesseract: {e}"}, 4)
        if r.returncode != 0:
            return emit({"error": f"tesseract --version rc={r.returncode}"}, 4)
        return emit({"height": 0, "lines": [], "width": 0}, 0)

    max_pixels = DEFAULT_MAX_PIXELS
    if len(args) == 3 and args[0] == "--max-pixels":
        try:
            max_pixels = int(args[1])
        except ValueError:
            return emit({"error": USAGE}, 2)
        if max_pixels <= 0:
            return emit({"error": USAGE}, 2)
        args = args[2:]
    if len(args) != 1:
        return emit({"error": USAGE}, 2)
    path = args[0]

    size = header_size(path)
    if not size or size[0] <= 0 or size[1] <= 0:
        return emit({"error": "cannot decode image"}, 3)
    width, height = size
    if width * height > max_pixels:
        return emit({"error": f"over the pixel cap: {width}x{height} > {max_pixels}",
                     "width": width, "height": height}, 5)
    if not tess:
        return emit({"error": "no tesseract on PATH"}, 4)
    try:
        r = _tesseract([tess, path, "stdout"], TESSERACT_TIMEOUT_S, run)
    except subprocess.TimeoutExpired:
        return emit({"error": f"tesseract ran past {TESSERACT_TIMEOUT_S}s"}, 4)
    except (OSError, subprocess.SubprocessError) as e:
        return emit({"error": f"tesseract: {e}"}, 4)
    if r.returncode != 0:
        first = next((ln for ln in (r.stderr or "").splitlines() if ln.strip()), "")
        return emit({"error": f"tesseract rc={r.returncode} {first}".strip()}, 4)
    lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
    return emit({"height": height, "lines": lines, "width": width}, 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
