"""VOD acquisition and HUD-crop extraction (ffmpeg)."""

from __future__ import annotations

import http.client
import json
import re
import shutil
import struct
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from agentob.pro_ob.hud import Box, HudProfile

TWITCH_CLIENT_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"  # public web-player client id
_GQL = """
query PlaybackAccessToken($vodID: ID!, $playerType: String!) {
  videoPlaybackAccessToken(id: $vodID, params: {platform: "web", playerBackend: "mediaplayer", playerType: $playerType}) { value signature }
}
"""


def twitch_master_url(video_id: str, timeout: float = 30) -> str:
    body = {"operationName": "PlaybackAccessToken",
            "variables": {"vodID": str(video_id), "playerType": "site"}, "query": _GQL}
    req = urllib.request.Request("https://gql.twitch.tv/gql", data=json.dumps(body).encode(),
                                 headers={"Client-ID": TWITCH_CLIENT_ID, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        tok = json.loads(r.read())["data"]["videoPlaybackAccessToken"]
    q = urllib.parse.urlencode({"allow_source": "true", "nauth": tok["value"], "nauthsig": tok["signature"],
                                "player": "twitchweb", "supported_codecs": "h264", "type": "any"})
    return f"https://usher.ttvnw.net/vod/{video_id}.m3u8?{q}"


def best_variant(master_text: str, base_url: str, max_height: int = 1080) -> str:
    """Pick the highest-resolution variant <= max_height from an HLS master playlist."""
    best, best_h = None, -1
    lines = master_text.splitlines()
    for i, ln in enumerate(lines):
        if ln.startswith("#EXT-X-STREAM-INF"):
            m = re.search(r"RESOLUTION=\d+x(\d+)", ln)
            h = int(m.group(1)) if m else 0
            uri = lines[i + 1].strip() if i + 1 < len(lines) else ""
            if uri and h <= max_height and h > best_h:
                best, best_h = urllib.parse.urljoin(base_url, uri), h
    if best is None:
        raise RuntimeError("no usable variant in HLS master playlist")
    return best


def _sidx_fragments(head: bytes) -> tuple[int, list[tuple[float, float, int, int]]]:
    """Parse a DASH mp4 head → (init length, [(start_s, end_s, byte_offset, size)])."""
    pos = 0
    init_end = None
    while pos + 8 <= len(head):
        size, kind = struct.unpack(">I4s", head[pos:pos + 8])
        if kind == b"moov":
            init_end = pos + size
        if kind == b"sidx":
            break
        if size < 8:
            raise RuntimeError("unsupported mp4 box size")
        pos += size
    else:
        raise RuntimeError("no sidx in mp4 head")
    if init_end is None or pos + size > len(head):
        raise RuntimeError("mp4 head is not init + complete sidx")
    q = pos + 8
    version = head[q]
    _, timescale = struct.unpack(">II", head[q + 4:q + 12])
    fmt, n = (">II", 8) if version == 0 else (">QQ", 16)
    t, first = struct.unpack(fmt, head[q + 12:q + 12 + n])
    q += 12 + n
    count = struct.unpack(">HH", head[q:q + 4])[1]
    q += 4
    off = pos + size + first
    frags = []
    for _ in range(count):
        ref, dur, _sap = struct.unpack(">III", head[q:q + 12])
        if ref >> 31:
            raise RuntimeError("hierarchical sidx not supported")
        frags.append((t / timescale, (t + dur) / timescale, off, ref))
        t, off, q = t + dur, off + ref, q + 12
    return init_end, frags


def fetch_youtube(vid: str, start_s: float, end_s: float, out: Path, max_height: int = 1080) -> Path:
    """Copy only the DASH fragments covering [start_s, end_s]; clip pts stay video-absolute.

    yt-dlp resolves the media URL; the bytes are read here, so neither an
    https-capable ffmpeg nor re-encoding is needed.
    """
    ytdlp = shutil.which("yt-dlp") or shutil.which("yt-dlp", path=str(Path(sys.prefix) / "bin"))
    if not ytdlp:
        raise RuntimeError("yt-dlp not installed")
    page = vid if vid.startswith("http") else f"https://www.youtube.com/watch?v={vid}"
    fmt = f"bv*[height<={max_height}][vcodec^=avc1][protocol=https][ext=mp4]"
    r = subprocess.run([ytdlp, "--js-runtimes", "node", "-f", fmt, "--print", "%(.{url,http_headers})j", page],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"yt-dlp failed: {r.stderr[-1500:]}")
    media = json.loads(r.stdout.strip().splitlines()[-1])

    def get(a: int, b: int) -> bytes:
        """Bytes [a, b), in pieces small enough not to be throttled."""
        buf = bytearray()
        tries = 0
        while len(buf) < b - a:
            lo = a + len(buf)
            hi = min(b, lo + (8 << 20)) - 1
            req = urllib.request.Request(media["url"], headers={**media["http_headers"], "Range": f"bytes={lo}-{hi}"})
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    if resp.status != 206:
                        raise RuntimeError(f"server ignored Range (HTTP {resp.status})")
                    d = resp.read()
                if not d:
                    raise OSError("empty range response")
                buf += d
                tries = 0
            except (OSError, http.client.HTTPException):
                tries += 1
                if tries > 4:
                    raise
                time.sleep(2 ** tries)
        return bytes(buf)

    init_len, frags = _sidx_fragments(head := get(0, 2 << 20))
    use = [f for f in frags if f[1] > start_s and f[0] < end_s]
    if not use:
        raise RuntimeError(f"[{start_s}, {end_s}] is outside the video (0-{frags[-1][1]:.0f}s)")
    part = out.with_suffix(out.suffix + ".part")
    with open(part, "wb") as f:
        f.write(head[:init_len])
        lo, hi = use[0][2], use[-1][2] + use[-1][3]
        for a in range(lo, hi, 32 << 20):
            f.write(get(a, min(hi, a + (32 << 20))))
    # Bare fragments have no seek index and report the full video's duration; remux keeps pts.
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-copyts", "-i", str(part), "-map", "0:v",
                    "-c", "copy", "-avoid_negative_ts", "disabled", "-f", "mp4", "-y", str(out)], check=True)
    part.unlink()
    return out


def fetch_segment(platform: str, vid: str, start_s: float, end_s: float, out: Path,
                  max_height: int = 1080) -> Path:
    """Download [start_s, end_s] of a VOD to `out` without re-encoding."""
    out.parent.mkdir(parents=True, exist_ok=True)
    dur = end_s - start_s
    if platform == "twitch":
        master = twitch_master_url(vid)
        with urllib.request.urlopen(master, timeout=30) as r:
            url = best_variant(r.read().decode(), master, max_height)
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{start_s:.3f}", "-i", url,
               "-t", f"{dur:.3f}", "-c", "copy", "-y", str(out)]
    elif platform == "youtube":
        return fetch_youtube(vid, start_s, end_s, out, max_height)
    else:
        raise ValueError(f"cannot fetch platform {platform!r}; give vod.path instead")
    subprocess.run(cmd, check=True)
    return out


@dataclass
class ClipInfo:
    width: int
    height: int
    start_time: float
    duration: float


def probe(path: Path) -> ClipInfo:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:format=start_time,duration", "-of", "json", str(path)],
                       capture_output=True, text=True, check=True)
    j = json.loads(r.stdout)
    s = j["streams"][0]
    f = j.get("format", {})
    return ClipInfo(int(s["width"]), int(s["height"]), float(f.get("start_time") or 0.0),
                    float(f.get("duration") or 0.0))


def pts_origin(info: ClipInfo, start_s: float, override: float | None) -> float:
    """VOD-absolute second corresponding to pts 0 of the clip.

    `-c copy` HLS cuts keep the source timeline (start_time ≈ start_s), so pts
    are already VOD seconds → origin 0. Re-muxed clips start at 0 → origin start_s.
    A constant error here only shifts the fitted calibration offset; labels stay correct.
    """
    if override is not None:
        return float(override)
    return 0.0 if info.start_time > 1.0 else float(start_s)


@dataclass
class CropStream:
    pts: np.ndarray  # (n,) seconds, clip pts timeline
    frames: dict[str, np.ndarray]  # key -> (n, h, w) uint8 gray


def extract_crops(path: Path, boxes: dict[str, Box], fps: float, work: Path,
                  ss: float | None = None, t: float | None = None) -> CropStream:
    """One decode pass, fps-resampled, writing each crop as raw gray video."""
    work.mkdir(parents=True, exist_ok=True)
    keys = list(boxes)
    n = len(keys)
    chain = f"[0:v]fps={fps},format=gray,showinfo,split={n}" + "".join(f"[s{i}]" for i in range(n))
    for i, k in enumerate(keys):
        x, y, w, h = boxes[k]
        chain += f";[s{i}]crop={w}:{h}:{x}:{y}:exact=1[o{i}]"
    cmd = ["ffmpeg", "-hide_banner", "-copyts"]
    if ss is not None:
        cmd += ["-ss", f"{ss - probe(path).start_time:.3f}"]
    cmd += ["-i", str(path)]
    if t is not None:
        cmd += ["-t", f"{t:.3f}"]
    cmd += ["-filter_complex", chain]
    outs = []
    for i, k in enumerate(keys):
        o = work / f"crop_{k}.gray"
        outs.append(o)
        cmd += ["-map", f"[o{i}]", "-f", "rawvideo", "-fps_mode", "passthrough", "-y", str(o)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg failed: {r.stderr[-2000:]}")
    shown = re.findall(r"pts_time:\s*([-\d.]+)", r.stderr)
    frames = {}
    for k, o in zip(keys, outs):
        x, y, w, h = boxes[k]
        buf = np.fromfile(o, dtype=np.uint8)
        if buf.size % (w * h):
            raise RuntimeError(f"crop {k}: {buf.size} bytes is not a whole number of {w}x{h} frames")
        frames[k] = buf.reshape(-1, h, w)
    m = min(f.shape[0] for f in frames.values())
    # The fps filter emits a regular grid; anchor it on the first shown pts.
    t0 = float(shown[0]) if shown else (ss or 0.0)
    pts = t0 + np.arange(m) / fps
    return CropStream(pts=pts, frames={k: v[:m] for k, v in frames.items()})


def grab_frame(path: Path, pts_s: float, out: Path) -> Path:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-copyts",
                    "-ss", f"{pts_s - probe(path).start_time:.3f}",  # input -ss counts from start_time
                    "-i", str(path), "-frames:v", "1", "-y", str(out)], check=True)
    if not out.exists():  # ffmpeg exits 0 when the seek lands past the end
        raise RuntimeError(f"no frame at pts {pts_s:.3f} in {path}")
    return out


def boxes_for(hud: HudProfile) -> dict[str, Box]:
    b = {f"name{i}": box for i, box in enumerate(hud.name_boxes)}
    if hud.timer_box:
        b["timer"] = hud.timer_box
    return b
