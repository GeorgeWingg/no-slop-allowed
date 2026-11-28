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
            hand_over(start_frame, clip)                  LAYERS: the real photo untouched underneath, only the hand from the clip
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


def music(track_id: str, seconds: float, start: float | None = None, level: float = 0.8) -> tuple[np.ndarray, float, list[float]]:
    """`seconds` of a real track from the bank -> (audio, bpm, beat times within it).

    start=None picks the most energetic stretch and begins it exactly on a beat. The end fades out.
    Mix it as the bed of the ad: track = audio.copy(); then tk.place(track, tk.click(), t) for product sounds on top.
    """
    info = next((t for t in tracks() if t["id"] == track_id), None)
    if info is None:
        raise ValueError(f"no track {track_id!r} in the bank; ids: {[t['id'] for t in tracks()]}")
    full = _decode(MUSIC_DIR / info["file_path"])
    bpm, grid = beats(full[: SR * 90])
    n = int(seconds * SR)
    if start is None:
        power = np.cumsum(full.astype(np.float64) ** 2)
        candidates = [b for b in grid if b * SR + n < len(full)] or [0.0]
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


def _edges(img: np.ndarray) -> np.ndarray:
    g = img.mean(axis=-1)
    e = np.zeros_like(g)
    e[1:-1, 1:-1] = np.abs(g[1:-1, 2:] - g[1:-1, :-2]) + np.abs(g[2:, 1:-1] - g[:-2, 1:-1])
    return e - e.mean()


def _register(plate: Image.Image, scene: np.ndarray) -> tuple[float, float, float]:
    """How the real plate must be scaled and shifted to sit exactly where the clip put the product: (k, dx, dy) at 1/4 size."""
    h, w = scene.shape[:2]
    target = np.fft.fft2(_edges(scene))
    best = (-1.0, 1.0, 0.0, 0.0)
    for k in np.arange(0.88, 1.2001, 0.01):
        kw, kh = int(round(w * k)), int(round(h * k))
        scaled = np.asarray(plate.resize((kw, kh), Image.BILINEAR), dtype=np.float32)
        canvas = np.zeros((h, w, 3), dtype=np.float32) + scaled[0, 0]
        ox, oy = (w - kw) // 2, (h - kh) // 2
        sx, sy = max(0, -ox), max(0, -oy)
        cw, ch = min(kw - sx, w - max(0, ox)), min(kh - sy, h - max(0, oy))
        canvas[max(0, oy): max(0, oy) + ch, max(0, ox): max(0, ox) + cw] = scaled[sy: sy + ch, sx: sx + cw]
        e = _edges(canvas)
        corr = np.fft.ifft2(target * np.conj(np.fft.fft2(e))).real
        iy, ix = np.unravel_index(int(np.argmax(corr)), corr.shape)
        score = corr[iy, ix] / (np.linalg.norm(e) + 1e-6)
        dy, dx = (iy - h if iy > h // 2 else iy), (ix - w if ix > w // 2 else ix)
        if score > best[0] and abs(dx) < w * 0.2 and abs(dy) < h * 0.2:
            best = (float(score), float(k), ox + dx, oy + dy)
    return best[1], best[2], best[3]


def hand_over(start_frame: Image.Image, clip_path: str | Path, strength: float = 1.0) -> list[Image.Image]:
    """LAYERS: the real photo stays untouched underneath; only the hand (and its shadow) comes from the generated clip.

    A video model softens the product and garbles its small print. The camera is locked, so the product never needs to
    come from the video: this uses `start_frame` (the exact frame the clip was started on, composed from the real photo)
    as the bottom layer of every frame, finds the hand in each clip frame as "what is not in the clip's hand-free scene",
    and lays only that on top, with the hand's shadow multiplied onto the real photo.

    Returns 1080x1920 frames at 30 fps. The model usually reframes a little, so the real plate is moved to sit exactly
    where the clip put the product: use the returned frames[0] (no hand yet) as your still, so nothing jumps.
    Anything the product itself does (a screen lighting up) you add from real photos on the frame the finger lands.
    """
    frames = list(video_frames(clip_path))
    if not frames:
        return []
    from scipy import ndimage
    sw, sh = W // 4, H // 4
    small = np.stack([np.asarray(f.resize((sw, sh), Image.BILINEAR), dtype=np.float32) for f in frames])

    # 1. the clip's own hand-free scene: the frames with the least skin in them (the hand comes in and leaves)
    warm = ((small[..., 0] > small[..., 2] + 18) & (small[..., 0] > 90)).reshape(len(frames), -1).sum(axis=1)
    quiet = np.where(warm <= warm.min() + 0.002 * sw * sh)[0]
    late = quiet[quiet > len(frames) // 2]
    refs = late if len(late) >= 3 else quiet
    scene = np.median(small[refs], axis=0)

    # 2. put the real plate exactly where the clip has the product
    plate = start_frame.convert("RGB").resize((W, H))
    k, dx, dy = _register(plate.resize((sw, sh), Image.BILINEAR), scene)
    ground = plate.getpixel((2, 2))
    base_img = Image.new("RGB", (W, H), ground)
    scaled = plate.resize((int(round(W * k)), int(round(H * k))), Image.LANCZOS)
    base_img.paste(scaled, (int(round(dx * 4)), int(round(dy * 4))))
    base = np.asarray(base_img, dtype=np.float32)

    out = []
    scene_safe = np.maximum(scene, 6.0)
    for f, s in zip(frames, small):
        ratio = (s + 1.0) / (scene_safe + 1.0)
        diff = np.abs(s - scene).max(axis=-1)
        # a shadow darkens all three channels alike; a hand does not
        shadow_like = (ratio.std(axis=-1) < 0.05) & (ratio.mean(axis=-1) < 0.99) & (ratio.mean(axis=-1) > 0.35)
        hand = (diff > 26) & ~shadow_like
        hand = ndimage.binary_opening(hand, iterations=1)
        labels, n = ndimage.label(ndimage.binary_dilation(hand, iterations=4))
        keep = np.zeros_like(hand)
        if n:
            sizes = np.asarray(ndimage.sum(hand, labels, range(1, n + 1)))
            edge = set(np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))) - {0}
            for i in range(1, n + 1):                       # a hand comes in from an edge of the frame
                if i in edge and sizes[i - 1] > 80:
                    keep |= labels == i
        hand = ndimage.binary_fill_holes(ndimage.binary_closing(keep & ndimage.binary_dilation(hand, iterations=2), iterations=3))
        alpha = ndimage.gaussian_filter(hand.astype(np.float32), 0.9)
        near = ndimage.gaussian_filter(ndimage.binary_dilation(hand, iterations=18).astype(np.float32), 7)
        shade = np.clip(ratio.mean(axis=-1), 0.45, 1.0)
        shade = ndimage.gaussian_filter(1.0 - (1.0 - shade) * near * strength, 1.5)
        up = lambda m: np.asarray(Image.fromarray((np.clip(m, 0, 1) * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC),
                                  dtype=np.float32)[..., None] / 255
        a, sd = up(alpha), up(shade)
        frame = base * sd * (1 - a) + np.asarray(f, dtype=np.float32) * a
        out.append(Image.fromarray(np.clip(frame, 0, 255).astype(np.uint8), "RGB"))
    return out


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
