"""Toolkit for ad programs. Vetted building blocks; extend it freely in your own copy.

Everything on screen that must be exact (text, logos, product interfaces) is drawn here in code.
Generated stills and video come from fal and are used for pictures of the world, never for text.

  Brand:    asset(name), cutout(img), put(canvas, img, center, width), fill(img, zoom, focus), rgb("#hex")
            The product is always a real photo from assets/. Never redraw the product in code.
  Frames:   canvas(), text(), fit_font(), ease()
  Music:    tracks(), music(track_id, seconds), beats(audio)      real tracks from the team's bank; never synthesise music
  Audio:    click(), tone(), noise(), place(), save_wav()         small product sounds only (numpy, 44.1 kHz mono)
  Video:    write_video(frames, wav_path, out_path)               (ffmpeg, 1080x1920, 30 fps)
  Clips:    clips(), clip(name)                           moving clips of the real product with a real hand, made for this
                                                          brief while you plan; frames = list(video_frames(clip(name)))
  fal:      fal_animate(frame, motion, seconds, out_mp4)  real frame in, moving clip out; video_frames(mp4) reads it back
            fal_still(prompt, out_png)                    a new picture, for things that are not the product
"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import subprocess
import time
import urllib.request
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, SR = 1080, 1920, 30, 44100

FONTS = {
    "helvetica": "/System/Library/Fonts/Helvetica.ttc",
    "helvetica_neue": "/System/Library/Fonts/HelveticaNeue.ttc",
    "mono": "/System/Library/Fonts/Menlo.ttc",
    "din": "/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf",
    "din_alt": "/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf",
    "futura": "/System/Library/Fonts/Supplemental/Futura.ttc",
    "impact": "/System/Library/Fonts/Supplemental/Impact.ttf",
    "courier": "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
}


# ---------- frames ----------

def font(name: str = "helvetica", size: int = 96) -> ImageFont.FreeTypeFont:
    path = FONTS.get(name, name)
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default(size)


def canvas(color=(0, 0, 0)) -> Image.Image:
    return Image.new("RGB", (W, H), color)


def fit_font(s: str, name: str, max_width: int, start: int = 240) -> ImageFont.FreeTypeFont:
    """Largest size of the font at which the string fits max_width."""
    size = start
    while size > 12:
        f = font(name, size)
        if f.getlength(s) <= max_width:
            return f
        size -= 4
    return font(name, 12)


def text(img: Image.Image, s: str, xy, f: ImageFont.FreeTypeFont, fill=(255, 255, 255), anchor: str = "mm") -> None:
    ImageDraw.Draw(img).text(xy, s, font=f, fill=fill, anchor=anchor)


def ease(t: float) -> float:
    """Smooth 0..1 (cubic in-out)."""
    t = min(1.0, max(0.0, t))
    return 4 * t * t * t if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


# ---------- brand assets: real photos of the product, from the brand's own site ----------

ASSETS = Path(__file__).resolve().parent / "assets"


def rgb(hex_colour: str) -> tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def asset(name: str) -> Image.Image:
    """A real brand picture from assets/ as RGBA. `name` is the file name, with or without its extension."""
    path = ASSETS / name
    if not path.exists():
        path = next(iter(sorted(ASSETS.glob(f"{Path(name).stem}.*"))), path)
    return Image.open(path).convert("RGBA")


def cutout(img: Image.Image, tolerance: int = 22) -> Image.Image:
    """Make a flat studio background transparent (everything connected to the corners that matches them).
    For product photos on white or grey. Pictures that already have transparency come back unchanged."""
    img = img.convert("RGBA")
    if img.getextrema()[3][0] < 250:
        return img
    marker, flat = (255, 0, 254), img.convert("RGB")
    w, h = flat.size
    for xy in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
        if flat.getpixel(xy) != marker:
            ImageDraw.floodfill(flat, xy, marker, thresh=tolerance)
    keep = np.any(np.asarray(flat) != np.array(marker), axis=-1)
    out = np.asarray(img).copy()
    out[..., 3] = np.where(keep, out[..., 3], 0)
    return Image.fromarray(out, "RGBA")


def put(canvas_img: Image.Image, img: Image.Image, center, width: float | None = None, angle: float = 0.0) -> None:
    """Paste a picture onto the frame, centred at `center`, scaled to `width` pixels, keeping its transparency.
    Resizing a big picture every frame is slow: when the size does not change, resize once outside the frame loop."""
    img = img.convert("RGBA")
    if width and abs(width - img.width) > 0.5:
        img = img.resize((max(1, int(width)), max(1, int(img.height * width / img.width))), Image.LANCZOS)
    if angle:
        img = img.rotate(angle, resample=Image.BICUBIC, expand=True)
    canvas_img.paste(img, (int(center[0] - img.width / 2), int(center[1] - img.height / 2)), img)


def fill(img: Image.Image, zoom: float = 1.0, focus=(0.5, 0.5)) -> Image.Image:
    """Crop a photo to fill the 9:16 frame. zoom 1.0 fits the frame; higher pushes in on `focus` (0..1, 0..1).
    Animate zoom and focus slowly for a push-in or a pan across a real photo."""
    img = img.convert("RGB")
    scale = max(W / img.width, H / img.height) * max(1.0, zoom)
    cw, ch = W / scale, H / scale
    x = min(max(0.0, focus[0] * img.width - cw / 2), img.width - cw)
    y = min(max(0.0, focus[1] * img.height - ch / 2), img.height - ch)
    return img.resize((W, H), Image.BICUBIC, box=(x, y, x + cw, y + ch))


# ---------- audio ----------

def silence(seconds: float) -> np.ndarray:
    return np.zeros(int(seconds * SR), dtype=np.float32)


def click(freq: float = 1800, decay: float = 0.012, level: float = 0.9) -> np.ndarray:
    """A short mechanical click: noise burst plus a damped resonance."""
    n = int(0.08 * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(7)
    body = np.sin(2 * np.pi * freq * t) * np.exp(-t / decay)
    snap = rng.standard_normal(n) * np.exp(-t / (decay / 4))
    return (level * (0.6 * body + 0.4 * snap)).astype(np.float32)


def tone(freq: float, seconds: float, level: float = 0.4, decay: float | None = None) -> np.ndarray:
    t = np.arange(int(seconds * SR)) / SR
    env = np.exp(-t / decay) if decay else np.minimum(1, np.minimum(t, seconds - t) / 0.01)
    return (level * np.sin(2 * np.pi * freq * t) * env).astype(np.float32)


def noise(seconds: float, level: float = 0.2, decay: float = 0.05) -> np.ndarray:
    n = int(seconds * SR)
    t = np.arange(n) / SR
    return (level * np.random.default_rng(3).standard_normal(n) * np.exp(-t / decay)).astype(np.float32)


def place(track: np.ndarray, sound: np.ndarray, at_seconds: float) -> None:
    """Mix a sound into the track at a time, in place."""
    i = int(at_seconds * SR)
    j = min(len(track), i + len(sound))
    if i < len(track):
        track[i:j] += sound[: j - i]


def save_wav(track: np.ndarray, path: str | Path) -> str:
    pcm = (np.clip(track, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes(pcm.tobytes())
    return str(path)


# ---------- music: real tracks from the team's bank (Music/tracks.json). Never synthesise music in code. ----------

def _task() -> dict:
    path = Path(__file__).resolve().parent / "task.json"
    return json.loads(path.read_text()) if path.exists() else {}


MUSIC_DIR = Path(os.environ.get("LIGHTBULB_MUSIC") or _task().get("music_dir") or "Music")


def tracks() -> list[dict]:
    """The bank: [{id, title, genre, mood, energy (1-5), archetype, duration_seconds, attribution}]."""
    index = MUSIC_DIR / "tracks.json"
    if not index.exists():
        return []
    out = []
    for t in json.loads(index.read_text()).get("tracks", []):
        if (MUSIC_DIR / t.get("file_path", "")).is_file():
            out.append({k: t.get(k) for k in ("id", "title", "artist", "genre", "mood", "energy", "archetype",
                                              "duration_seconds", "attribution", "file_path")})
    return out


def _decode(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def beats(audio: np.ndarray) -> tuple[float, list[float]]:
    """(bpm, beat times in seconds) of a piece of audio. Cut the picture on these."""
    hop = 512
    n = (len(audio) - 2048) // hop
    if n < 32:
        return 120.0, [i * 0.5 for i in range(int(len(audio) / SR / 0.5))]
    window = np.hanning(2048)
    spec = np.abs(np.fft.rfft(np.stack([audio[i * hop: i * hop + 2048] * window for i in range(n)]), axis=1))
    flux = np.maximum(0, np.diff(np.log1p(spec), axis=0)).sum(axis=1)
    flux = flux - flux.mean()
    rate = SR / hop
    lags = np.arange(int(rate * 60 / 180), int(rate * 60 / 70))
    score = [float(np.dot(flux[:-lag], flux[lag:])) for lag in lags]
    lag = int(lags[int(np.argmax(score))])
    phase = int(np.argmax([flux[p::lag].sum() for p in range(lag)]))
    return round(60 * rate / lag, 1), [round((phase + k * lag) / rate, 3) for k in range((n - phase) // lag + 1)]


def _heard() -> dict:
    path = MUSIC_DIR / "listened.json"
    try:
        return {h["id"]: h for h in json.loads(path.read_text())}
    except (OSError, ValueError):
        return {}


def heard(track_id: str) -> dict:
    """What Gemini heard when it listened to this bank track (empty if it has not)."""
    return _heard().get(track_id, {})


def music(track_id: str, seconds: float, start: float | None = None, level: float = 0.8) -> tuple[np.ndarray, float, list[float]]:
    """`seconds` of a real track from the bank -> (audio, bpm, beat times within it).

    start=None begins where a listener (Gemini) heard the best stretch, on a beat; else the most energetic stretch.
    The end fades out. tk.heard(track_id) says what that listener heard: sounds_like, bpm, quality 0-3, suits, avoid_for.
    Mix it as the bed of the ad: track = audio.copy(); then tk.place(track, tk.click(), t) for product sounds on top.
    """
    info = next((t for t in tracks() if t["id"] == track_id), None)
    if info is None:
        raise ValueError(f"no track {track_id!r} in the bank; ids: {[t['id'] for t in tracks()]}")
    full = _decode(MUSIC_DIR / info["file_path"])
    bpm, grid = beats(full[: SR * 90])
    n = int(seconds * SR)
    candidates = [b for b in grid if b * SR + n < len(full)] or [0.0]
    heard = _heard().get(track_id) or {}
    if start is None and heard.get("best_start_s") is not None:   # where a listener said the best stretch begins
        start = min(candidates, key=lambda b: abs(b - float(heard["best_start_s"])))
    if start is None:
        power = np.cumsum(full.astype(np.float64) ** 2)
        start = max(candidates, key=lambda b: power[int(b * SR) + n - 1] - power[int(b * SR)])
    clip = full[int(start * SR): int(start * SR) + n].copy()
    if len(clip) < n:
        clip = np.concatenate([clip, np.zeros(n - len(clip), dtype=np.float32)])
    peak = float(np.abs(clip).max()) or 1.0
    clip *= level / peak
    fade = int(0.5 * SR)
    clip[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    clip[: int(0.02 * SR)] *= np.linspace(0, 1, int(0.02 * SR), dtype=np.float32)
    return clip, bpm, [round(b - start, 3) for b in grid if start <= b < start + seconds]


# ---------- video ----------

def write_video(frames, wav_path: str | Path | None, out_path: str | Path) -> str:
    """frames: an iterable of 1080x1920 RGB PIL images, one per frame at 30 fps."""
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    if wav_path:
        cmd += ["-i", str(wav_path)]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "veryfast"]
    if wav_path:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += ["-movflags", "+faststart", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for frame in frames:
        if frame.size != (W, H):
            frame = frame.resize((W, H))
        proc.stdin.write(frame.convert("RGB").tobytes())
    proc.stdin.close()
    if proc.wait() != 0:
        raise RuntimeError("ffmpeg failed")
    return str(out_path)


def video_frames(mp4_path: str | Path):
    """Yield the frames of a clip as 1080x1920 PIL images at 30 fps (cropped to fill)."""
    cmd = ["ffmpeg", "-loglevel", "error", "-i", str(mp4_path), "-vf",
           f"fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    size = W * H * 3
    while True:
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        yield Image.frombytes("RGB", (W, H), buf)
    proc.wait()


# ---------- clips: real hands on the real product, made for this brief by fal while you were planning ----------

def clips() -> list[dict]:
    """[{name, action, asset, ready}] for this brief. `ready` is whether the file has landed yet."""
    task = _task()
    folder = Path(task.get("clips_dir") or "clips")
    return [{**c, "ready": (folder / f"{c['name']}.mp4").exists(), "sheet": str(folder / f"{c['name']}.jpg")}
            for c in task.get("clips", [])]


def clip(name: str, wait: float = 200) -> str:
    """Path of a ready-made clip. If it is still being made, waits up to `wait` seconds for it."""
    folder = Path(_task().get("clips_dir") or "clips")
    path, end = folder / f"{name}.mp4", time.monotonic() + wait
    while not path.exists() or not (folder / f"{name}.jpg").exists():   # the sheet is written last
        if (folder / "clips.json").exists() or time.monotonic() > end:
            if path.exists():
                break
            raise FileNotFoundError(f"clip {name!r} is not available (see {folder}/clips.json); use another clip or the stills")
        time.sleep(3)
    return str(path)


# ---------- fal (needs FAL_KEY; every call is cached and written to the spend ledger) ----------

_HOME = Path(os.environ.get("LIGHTBULB_HOME") or Path.home())  # the evaluator sandbox swaps HOME
FAL_CACHE = Path(os.environ.get("LIGHTBULB_FAL_CACHE", _HOME / ".cache" / "lightbulb-fal"))
FAL_LEDGER = Path(os.environ.get("LIGHTBULB_FAL_LEDGER", FAL_CACHE / "ledger.jsonl"))
STILL_MODEL = os.environ.get("LIGHTBULB_STILL_MODEL", "fal-ai/flux/schnell")
VIDEO_MODEL = os.environ.get("LIGHTBULB_VIDEO_MODEL", "bytedance/seedance-2.5/flash/image-to-video")
VIDEO_USD_PER_S = {"480p": 0.1345, "720p": 0.3024}
VIDEO_MODEL_FAST = os.environ.get("LIGHTBULB_VIDEO_MODEL_FAST", "fal-ai/bytedance/seedance/v1/lite/image-to-video")  # ~30 s a clip


FAL_CAP_USD = float(os.environ.get("LIGHTBULB_FAL_CAP_USD", "110"))  # of the team's $150


def fal_available() -> bool:
    return bool(os.environ.get("FAL_KEY"))


def fal_spent() -> float:
    """Dollars spent on fal so far, from the ledger."""
    if not FAL_LEDGER.exists():
        return 0.0
    total = 0.0
    for line in FAL_LEDGER.read_text().splitlines():
        try:
            total += float(json.loads(line).get("usd") or 0)
        except (json.JSONDecodeError, ValueError):
            pass
    return total


def _fal(endpoint: str, payload: dict, timeout: float = 300) -> dict:
    key = os.environ.get("FAL_KEY")
    if not key:
        raise RuntimeError("FAL_KEY is not set: draw this shot in code instead, or set the key")
    headers = {"Authorization": f"Key {key}", "Content-Type": "application/json"}

    def call(url, data=None):
        req = urllib.request.Request(url, data=json.dumps(data).encode() if data is not None else None, headers=headers)
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read())

    job = call(f"https://queue.fal.run/{endpoint}", payload)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = call(job["status_url"])
        if status.get("status") == "COMPLETED":
            return call(job["response_url"])
        time.sleep(2)
    raise TimeoutError(f"fal {endpoint} did not finish in {timeout}s")


def _cached(kind: str, key_parts: dict, suffix: str, make) -> Path:
    FAL_CACHE.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(json.dumps(key_parts, sort_keys=True).encode()).hexdigest()[:20]
    path = FAL_CACHE / f"{kind}-{digest}{suffix}"
    if not path.exists():
        if fal_spent() >= FAL_CAP_USD:
            raise RuntimeError(f"fal budget cap of ${FAL_CAP_USD:.0f} reached: use the real photos and stills you already have")
        t0 = time.monotonic()
        url, usd = make()
        urllib.request.urlretrieve(url, path)
        with FAL_LEDGER.open("a") as f:
            f.write(json.dumps({**key_parts, "ts": time.time(), "kind": kind, "usd": usd,
                                "took_s": round(time.monotonic() - t0, 1), "file": str(path)}) + "\n")
    return path


def fal_still(prompt: str, out_png: str | Path) -> str:
    """Generate a 9:16 still. Describe one clear frame: subject, framing, light, look. Never ask for text."""
    parts = {"model": STILL_MODEL, "prompt": prompt}

    def make():
        res = _fal(STILL_MODEL, {"prompt": prompt, "image_size": "portrait_16_9", "num_images": 1})
        return res["images"][0]["url"], 0.01

    src = _cached("still", parts, ".png", make)
    Image.open(src).convert("RGB").save(out_png)
    return str(out_png)


def fal_animate(frame, motion: str, seconds: int, out_mp4: str | Path, resolution: str = "480p", fast: bool = False) -> str:
    """Bring a real frame to life: fal video starts on exactly `frame` and performs `motion`.

    frame    a 1080x1920 PIL image you composed (the real product photo on the brand's ground), or a path to one.
    motion   ONE simple physical action in plain words, e.g. "a fingertip enters from the bottom edge and presses the
             orange key once; the key goes down and comes back up; nothing else moves; locked camera".
    seconds  4 or 5. It takes two minutes and costs about $0.14 a second at 480p, so ask for it early.
    fast     True uses the quick model: a 5-second 480p clip in about 30 seconds. Use this inside an attempt.
    Returns the path of the clip; read it back with video_frames(). Always look at two of its frames before using it:
    if the product has changed shape or its labels have turned to mush, use less of the clip or drop it.
    """
    if isinstance(frame, Image.Image):
        buf = io.BytesIO()
        frame.convert("RGB").save(buf, "JPEG", quality=93)
        data, mime = buf.getvalue(), "image/jpeg"
    else:
        data = Path(frame).read_bytes()
        mime = "image/png" if str(frame).lower().endswith(".png") else "image/jpeg"
    model = VIDEO_MODEL_FAST if fast else VIDEO_MODEL
    seconds = 5 if fast else max(4, min(8, int(seconds)))
    resolution = "480p" if fast else resolution
    parts = {"model": model, "image": hashlib.sha256(data).hexdigest(), "motion": motion,
             "seconds": seconds, "resolution": resolution}

    def make():
        uri = f"data:{mime};base64," + base64.b64encode(data).decode()
        payload = {"image_url": uri, "prompt": motion, "duration": str(seconds), "resolution": resolution}
        if not fast:
            payload["generate_audio"] = False
        res = _fal(model, payload, timeout=420)
        return res["video"]["url"], round(VIDEO_USD_PER_S[resolution] * seconds, 2)

    src = _cached("video", parts, ".mp4", make)
    Path(out_mp4).write_bytes(src.read_bytes())
    return str(out_mp4)
