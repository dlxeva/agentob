"""macOS Vision OCR backend: a thread-local long-lived worker built from vision_ocr.swift.

Used when AGENTOB_OCR=vision, or when tesseract is missing on macOS. Needs only
Xcode command line tools (swiftc); nothing is downloaded.
"""

from __future__ import annotations

import io
import json
import shutil
import struct
import subprocess
import sys
import threading
from pathlib import Path

from PIL import Image

_SRC = Path(__file__).with_name("vision_ocr.swift")
_BIN = Path(sys.prefix) / "bin" / "agentob-vision-ocr"
_lock = threading.Lock()
_local = threading.local()


def available() -> bool:
    return sys.platform == "darwin" and (_BIN.exists() or shutil.which("swiftc") is not None)


def _binary() -> Path:
    with _lock:
        if not _BIN.exists() or _BIN.stat().st_mtime < _SRC.stat().st_mtime:
            subprocess.run(["swiftc", "-O", str(_SRC), "-o", str(_BIN)], check=True)
    return _BIN


def words(img: Image.Image, fast: bool = False) -> list[dict]:
    """Text lines with pixel boxes: [{t, c, x, y, w, h}].

    The accurate model silently drops isolated two-letter words ("JT"); the fast
    character-based one reads them.
    """
    p = getattr(_local, "proc", None)
    if p is None or p.poll() is not None:
        p = _local.proc = subprocess.Popen([str(_binary())], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=1)
    b = buf.getvalue()
    p.stdin.write(struct.pack("<BI", int(fast), len(b)) + b)
    p.stdin.flush()
    head = p.stdout.read(4)
    if len(head) < 4:
        raise RuntimeError(f"vision OCR worker died (exit {p.wait()})")
    return json.loads(p.stdout.read(struct.unpack("<I", head)[0]))


def text(img: Image.Image, fast: bool = False) -> str:
    return " ".join(w["t"] for w in words(img, fast)).strip()
