"""Research: the brief becomes a brand pack. This is the Task Setup stage of the Sakana loop.

  outputs/<brief>/brand/
    brand.json       the task: product truths, the style sheet, the assets, how the brand's own ads are built
    brand.md         the same, for people and agents to read
    site.png         a screenshot of the brand's page
    reference.jpg    screenshot + product photos on one sheet: what the judge compares every cut against
    assets/          real product photos and the logo, taken from the brand's own site
    candidates/      every image found, with a numbered contact sheet

How it runs (about 2 to 4 minutes):
  1. gather   headless Chrome loads the page: screenshot, page text, fonts, every image. No model.
  2. look     an agent looks at the screenshot and the images and writes the style sheet and picks the assets.
     dig      in parallel, an agent with web access finds product truths and how the brand's own ads are built.
  3. pack     merge, copy the chosen assets, build the reference sheet.

It degrades in tiers and never fails: brief -> brand page -> the brand's own ads -> comparable products.
A product with no footprint gets truths from the brief and a look from its category.
"""
from __future__ import annotations

import html
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .llm import CLAUDE_BIN, extract_json

CHROME = os.environ.get("LIGHTBULB_CHROME", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
RESEARCH_MODEL = os.environ.get("LIGHTBULB_RESEARCH_MODEL", "opus")
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
TOOLKIT_FONTS = ["helvetica", "helvetica_neue", "mono", "din", "din_alt", "futura", "impact", "courier"]


# ---------- the brief ----------

def parse_brief(path: Path) -> dict:
    text = Path(path).read_text().strip()
    name = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")), Path(path).stem)
    url = re.search(r"https?://[^\s)>\]]+", text)
    return {"path": str(path), "name": name, "url": url.group(0).rstrip(".,") if url else None, "text": text}


# ---------- 1. gather (no model) ----------

def _chrome(args: list[str], timeout: float) -> subprocess.CompletedProcess | None:
    if not Path(CHROME).exists():
        return None
    profile = tempfile.mkdtemp(prefix="lb-chrome-")
    try:
        return subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={profile}",
                               f"--user-agent={UA}", *args], capture_output=True, text=True, timeout=timeout,
                              stdin=subprocess.DEVNULL)
    except Exception:
        return None
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def screenshot(url: str, out: Path, width: int = 1280, height: int = 2400, timeout: float = 40) -> Path | None:
    _chrome([f"--window-size={width},{height}", "--virtual-time-budget=9000", f"--screenshot={out}", url], timeout)
    return out if out.exists() and out.stat().st_size > 20_000 else None


HIDE_OVERLAYS = """<style>
[role=dialog],[role=alertdialog],[aria-modal=true],dialog,[id*=cookie i],[class*=cookie i],[id*=consent i],[class*=consent i],
[id*=onetrust i],[class*=onetrust i],[id*=privacy i][class*=modal i],[class*=modal i],[class*=popup i],[id*=popup i],
[class*=klaviyo i],[class*=newsletter i][class*=overlay i],[class*=overlay i][class*=fixed i],[class*=backdrop i]{display:none!important}
html,body{overflow:visible!important;position:static!important}
body,body>*,main,#__next,#root{filter:none!important;backdrop-filter:none!important;opacity:1!important}
</style>"""


def clean_screenshot(dom: str, url: str, out: Path, width: int = 1280, height: int = 2400) -> Path | None:
    """The page again from its rendered DOM, with cookie banners and sign-up pop-ups hidden and scripts removed."""
    page = re.sub(r"(?is)<script\b.*?</script>", "", dom)
    head = f'<base href="{html.escape(url)}">{HIDE_OVERLAYS}'
    page = re.sub(r"(?i)<head[^>]*>", lambda m: m.group(0) + head, page, count=1) if re.search(r"(?i)<head", page) else head + page
    local = out.with_suffix(".clean.html")
    local.write_text(page)
    _chrome([f"--window-size={width},{height}", "--virtual-time-budget=6000", "--disable-web-security",
             "--allow-file-access-from-files", f"--screenshot={out}", local.as_uri()], 40)
    local.unlink(missing_ok=True)
    return out if out.exists() and out.stat().st_size > 20_000 else None


def dump_dom(url: str, timeout: float = 40) -> str:
    proc = _chrome(["--virtual-time-budget=9000", "--dump-dom", url], timeout)
    dom = proc.stdout if proc and len(proc.stdout) > 2000 else ""
    if not dom:  # no Chrome, or the page blocked it: plain fetch
        try:
            dom = _get(url, 10).decode("utf-8", "ignore")
        except Exception:
            dom = ""
    return dom


def _get(url: str, timeout: float = 10, cap: int = 12_000_000) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read(cap)
    except urllib.error.URLError as exc:
        if "nodename" not in str(exc) and "not known" not in str(exc):
            raise
    # The system resolver sometimes holds a stale "no such host" (seen on venue Wi-Fi). Ask DNS directly and pin the address.
    host = urllib.parse.urlsplit(url).hostname or ""
    ips = subprocess.run(["dig", "+short", "A", host], capture_output=True, text=True, timeout=6).stdout.split()
    ip = next((x for x in ips if re.fullmatch(r"[\d.]+", x)), None)
    if not ip:
        raise urllib.error.URLError(f"cannot resolve {host}")
    port = 443 if url.startswith("https") else 80
    r = subprocess.run(["curl", "-sfL", "--max-time", str(int(timeout)), "--max-filesize", str(cap), "-A", UA,
                        "--resolve", f"{host}:{port}:{ip}", url], capture_output=True, timeout=timeout + 5)
    if r.returncode != 0:
        raise urllib.error.URLError(f"curl {r.returncode} for {host}")
    return r.stdout


def page_text(dom: str, limit: int = 9000) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg|template)[^>]*>.*?</\1>", " ", dom)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw))).strip()[:limit]


def page_fonts(dom: str, base: str) -> list[str]:
    css = dom
    for href in re.findall(r'<link[^>]+rel=["\']?stylesheet[^>]*href=["\']([^"\']+)', dom)[:3]:
        try:
            css += _get(urllib.parse.urljoin(base, html.unescape(href)), 6, 2_000_000).decode("utf-8", "ignore")
        except Exception:
            pass
    counts: dict[str, int] = {}
    for decl in re.findall(r"font-family\s*:\s*([^;}{]+)", css):
        fam = decl.split(",")[0].strip().strip("'\"")
        if fam and not fam.startswith(("var(", "inherit", "-")) and len(fam) < 60:
            counts[fam] = counts.get(fam, 0) + 1
    return [f for f, _ in sorted(counts.items(), key=lambda kv: -kv[1])][:8]


def image_urls(dom: str, base: str) -> list[dict]:
    """Every image the page shows, largest version of each, in page order."""
    found: dict[str, dict] = {}

    def add(url: str, alt: str = "", hint: str = "") -> None:
        url = urllib.parse.urljoin(base, html.unescape(url.strip()))
        if url.startswith("http") and url not in found:
            found[url] = {"url": url, "alt": html.unescape(alt)[:120], "hint": hint}

    def best(srcset: str) -> str | None:
        options = []
        for part in srcset.split(","):
            bits = part.strip().split()
            if bits:
                w = int(re.sub(r"\D", "", bits[1]) or 0) if len(bits) > 1 else 0
                options.append((w, bits[0]))
        good = [o for o in options if o[0] <= 2100] or options
        return max(good)[1] if good else None

    for m in re.finditer(r'<meta[^>]+property=["\']og:image["\'][^>]*content=["\']([^"\']+)', dom):
        add(m.group(1), hint="share image")
    for m in re.finditer(r'<link[^>]+rel=["\'](?:apple-touch-icon|icon)[^"\']*["\'][^>]*href=["\']([^"\']+)', dom):
        add(m.group(1), hint="site icon")
    for tag in re.findall(r"<(?:img|source)\b[^>]*>", dom):
        alt = (re.search(r'alt=["\']([^"\']*)', tag) or [None, ""])[1]
        srcset = re.search(r'(?:data-)?srcset=["\']([^"\']+)', tag)
        src = re.search(r'\s(?:data-)?src=["\']([^"\']+)', tag)
        hint = "logo" if re.search(r"logo", tag, re.I) else ""
        url = (srcset and best(srcset.group(1))) or (src and src.group(1))
        if url and not url.startswith("data:"):
            add(url, alt, hint)
    for m in re.finditer(r'<video\b[^>]*poster=["\']([^"\']+)', dom):
        add(m.group(1), hint="video poster")
    # one size per picture: sites list the same image at many widths
    by_stem: dict[str, dict] = {}
    for item in found.values():
        stem = re.sub(r"[_\-@](\d{2,4})(w|x\d+)?(?=\.\w+($|\?))", "", item["url"].split("?")[0])
        by_stem.setdefault(stem, item)
    return list(by_stem.values())[:48]


def _chrome_image(url: str, out_dir: Path, i: int) -> bytes:
    """Sites behind bot walls (Akamai) refuse plain downloads but serve a browser: let headless Chrome draw it, crop it out."""
    page = out_dir / f".img{i:02d}.html"
    shot = out_dir / f".img{i:02d}.png"
    page.write_text(f'<body style="margin:0;background:#ff00ff"><img src="{html.escape(url)}" style="display:block;max-width:1600px;max-height:1600px"></body>')
    _chrome(["--window-size=1600,1600", "--virtual-time-budget=6000", f"--screenshot={shot}", page.as_uri()], 30)
    page.unlink(missing_ok=True)
    im = Image.open(shot).convert("RGB")
    shot.unlink(missing_ok=True)
    arr = np.asarray(im).astype(int)
    keep = ~((arr[..., 0] > 245) & (arr[..., 1] < 10) & (arr[..., 2] > 245))
    ys, xs = np.nonzero(keep)
    if len(xs) == 0:
        raise ValueError("nothing drawn")
    buf = io.BytesIO()
    im.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1)).save(buf, "PNG")
    return buf.getvalue()


def _fetch_image(item: dict, out_dir: Path, i: int) -> dict | None:
    try:
        try:
            data = _get(item["url"], 12)
        except Exception:
            data = _chrome_image(item["url"], out_dir, i)
        if item["url"].split("?")[0].lower().endswith(".svg") or data[:200].lstrip().startswith((b"<svg", b"<?xml")):
            return None  # logos as SVG are rasterised separately
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return None
    if min(im.size) < 200:
        return None
    alpha = im.mode in ("RGBA", "LA", "P") and "transparency" in im.info or im.mode in ("RGBA", "LA")
    im = im.convert("RGBA" if alpha else "RGB")
    im.thumbnail((1600, 1600))
    path = out_dir / f"c{i:02d}.{'png' if alpha else 'jpg'}"
    im.save(path, **({} if alpha else {"quality": 90}))
    return {**item, "file": path.name, "width": im.width, "height": im.height, "alpha": bool(alpha), "palette": palette(im, 4)}


def _fetch_svg_logo(url: str, out: Path) -> Path | None:
    """Rasterise an SVG by screenshotting it."""
    page = out.with_suffix(".html")
    page.write_text(f'<body style="margin:0;background:#fff;display:grid;place-items:center;height:100vh">'
                    f'<img src="{html.escape(url)}" style="max-width:80%;max-height:70%"></body>')
    _chrome(["--window-size=800,400", "--virtual-time-budget=3000", f"--screenshot={out}", page.as_uri()], 20)
    page.unlink(missing_ok=True)
    return out if out.exists() else None


def palette(im: Image.Image, n: int = 6) -> list[dict]:
    """Dominant colours as exact hex, with the share of the picture each covers."""
    small = im.convert("RGB").resize((96, 96))
    q = small.quantize(colors=n, method=Image.Quantize.MEDIANCUT)
    pal, total = q.getpalette(), 96 * 96
    out = []
    for count, idx in sorted(q.getcolors(), reverse=True):
        r, g, b = pal[idx * 3: idx * 3 + 3]
        out.append({"hex": f"#{r:02x}{g:02x}{b:02x}", "share": round(count / total, 2)})
    return out


def accents(im: Image.Image, n: int = 2) -> list[str]:
    """The saturated colours of a picture (a product's signal colour), as exact hex."""
    import numpy as np
    rgba = np.asarray(im.convert("RGBA").resize((160, 160))).reshape(-1, 4).astype(np.float32)
    rgb, alpha = rgba[:, :3], rgba[:, 3]
    mx, mn = rgb.max(axis=1), rgb.min(axis=1)
    sat = (mx - mn) / np.maximum(mx, 1)
    keep = rgb[(sat > 0.6) & (mx > 150) & (alpha > 200)]
    if len(keep) < 40:
        return []
    strip = Image.fromarray(keep.astype("uint8").reshape(1, -1, 3), "RGB").quantize(colors=n, method=Image.Quantize.MEDIANCUT)
    pal = strip.getpalette()
    return [f"#{pal[i * 3]:02x}{pal[i * 3 + 1]:02x}{pal[i * 3 + 2]:02x}" for _, i in sorted(strip.getcolors(), reverse=True)]


def _label_font(size: int = 30):
    try:
        return ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", size)
    except OSError:
        return ImageFont.load_default(size)


def tile(images: list[tuple[str, Image.Image]], path: Path, cols: int = 4, cell: int = 420) -> Path:
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * (cell + 40)), (128, 128, 128))
    draw = ImageDraw.Draw(sheet)
    for i, (label, im) in enumerate(images):
        x, y = (i % cols) * cell, (i // cols) * (cell + 40)
        thumb = im.convert("RGBA")
        thumb.thumbnail((cell - 8, cell - 8))
        back = Image.new("RGB", (cell - 8, cell - 8), (255, 255, 255))
        back.paste(thumb, ((cell - 8 - thumb.width) // 2, (cell - 8 - thumb.height) // 2), thumb)
        sheet.paste(back, (x + 4, y + 40))
        draw.text((x + 8, y + 4), label, font=_label_font(), fill=(255, 255, 255))
    sheet.save(path, quality=85)
    return path


def gather(brief: dict, pack: Path, log) -> dict:
    """Everything a model does not need to be asked for."""
    t0 = time.monotonic()
    pack.mkdir(parents=True, exist_ok=True)
    cand_dir = pack / "candidates"
    cand_dir.mkdir(exist_ok=True)
    got = {"url": brief["url"], "screenshot": None, "text": "", "fonts": [], "candidates": [], "site_palette": []}
    if not brief["url"]:
        log.emit("tool_call", tool="gather", arguments={"url": None}, result={"ok": False, "why": "the brief has no URL"})
        return got
    with ThreadPoolExecutor(2) as pool:
        shot = pool.submit(screenshot, brief["url"], pack / "site.png")
        dom = pool.submit(dump_dom, brief["url"]).result()
        shot = shot.result()
    clean = clean_screenshot(dom, brief["url"], pack / "site_clean.png") if dom else None
    got["screenshot_clean"] = "site_clean.png" if clean else None
    if shot:
        im = Image.open(shot).convert("RGB")
        got["screenshot"] = "site.png"
        got["site_palette"] = palette(im.crop((0, 0, im.width, min(im.height, 1600))), 6)
    got["text"] = page_text(dom) + got["text"]
    got["fonts"] = page_fonts(dom, brief["url"]) if dom else []
    urls = image_urls(dom, brief["url"]) if dom else []
    for extra in brief.get("more_urls", [])[:3]:   # other pages the brief or the team's notes point at (a venue, a partner)
        try:
            more = dump_dom(extra)
            urls += [dict(u, hint=f"{u.get('hint', '')} (from {extra})") for u in image_urls(more, extra)[:15]] if more else []
            got["text"] += "\n\n" + page_text(more or "", 3000)
        except Exception:
            pass
    svgs = [u for u in urls if u["url"].split("?")[0].lower().endswith(".svg")]
    with ThreadPoolExecutor(12) as pool:
        fetched = [c for c in pool.map(lambda iu: _fetch_image(iu[1], cand_dir, iu[0]), enumerate(urls, 1)) if c]
    logo_svgs = [s for s in svgs if s["hint"] == "logo" or "logo" in s["url"].lower()][:2]
    for k, s in enumerate(logo_svgs, 1):
        path = _fetch_svg_logo(s["url"], cand_dir / f"svg{k:02d}.png")
        if path:
            im = Image.open(path)
            fetched.append({**s, "file": path.name, "width": im.width, "height": im.height, "alpha": False,
                            "hint": "logo (svg)", "palette": palette(im, 3)})
    fetched.sort(key=lambda c: -(c["width"] * c["height"]))
    fetched = fetched[:20]
    for n, c in enumerate(fetched, 1):
        c["n"] = n
    got["candidates"] = fetched
    if fetched:
        tile([(f"{c['n']}", Image.open(cand_dir / c["file"])) for c in fetched], cand_dir / "contact.jpg")
    (cand_dir / "index.json").write_text(json.dumps(fetched, indent=2))
    (pack / "page.txt").write_text(got["text"])
    log.emit("tool_call", tool="gather", arguments={"url": brief["url"]},
             result={"ok": bool(shot or got["text"]), "screenshot": bool(shot), "text_chars": len(got["text"]),
                     "fonts": got["fonts"], "images_found": len(urls), "images_kept": len(fetched),
                     "site_palette": got["site_palette"]},
             ms=int((time.monotonic() - t0) * 1000), usd=0)
    return got


# ---------- 2. the two agents ----------

def agent(prompt: str, *, system: str, tools: str, dirs: list[Path], cwd: Path, log, role: str, timeout: float,
          model: str | None = None) -> dict:
    """A headless Claude Code agent. Returns the JSON it ends on. Logged like every model call."""
    model = model or RESEARCH_MODEL
    cmd = [CLAUDE_BIN, "-p", "--model", model, "--tools", tools, "--allowedTools", tools, "--strict-mcp-config",
           "--setting-sources", "", "--system-prompt", system, "--output-format", "json", "--no-session-persistence",
           "--dangerously-skip-permissions"]
    for d in dirs:
        cmd += ["--add-dir", str(d)]
    t0 = time.monotonic()
    record = {"role": role, "model": model, "system": system, "prompt": prompt, "tools": tools}
    try:
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=max(20, timeout), cwd=str(cwd))
        envelope = json.loads(proc.stdout)
        text = envelope.get("result") or ""
        record.update(output=text, usd=envelope.get("total_cost_usd"), turns=envelope.get("num_turns"))
        if envelope.get("is_error"):
            raise RuntimeError(text or "the agent returned an error")
        return extract_json(text)
    except Exception as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"[:300]
        raise
    finally:
        record["ms"] = int((time.monotonic() - t0) * 1000)
        log.emit("llm_call", **record)


LOOK_SYSTEM = """You are an art director studying a brand before making an ad for it. You look at the brand's own page and
its own pictures and write down, exactly, how this brand looks: so exactly that someone who has never seen it could make
a frame that passes for the brand's own. Describe what you see, not what brands in general do. Measured colours are given;
use those hex values, do not invent others. Your last message is only JSON."""

LOOK_PROMPT = """PRODUCT: {name}
BRIEF: {brief}

In this directory:
- site.png: a screenshot of the brand's page ({url}). Read it first.{clean_note}
- candidates/contact.jpg: every picture found on the page, numbered. Read it second.
- candidates/<file>: the pictures at full size. Read the few you think are the product itself, to check them.

MEASURED
- Colours of the page by area: {site_palette}
- Fonts the page declares: {fonts}
- Pictures: {candidates}

Do two things.

A. Pick the assets an ad would need: 2 to 5 pictures that show the actual product clearly (clean background, whole product
   in frame, different angles or states if there are any), plus the logo if one of the pictures is it. Skip banners with
   text baked in, other products, and tiny crops.

B. Write the style sheet.

C. Write 3 hand actions. Each becomes a 4-second moving clip: a video model starts on one of the product pictures you
   picked and makes a real hand do one thing to the product. Choose what a person really does with THIS product when they
   use it, the three most satisfying to watch. Be exact, because vague prompts give mush:
   - start from a whole-product picture on a clean background when there is one (name it by its number)
   - name the exact part that is touched and where it sits in the picture ("the orange key in the bottom row, second from right")
   - say where the hand comes in from, the one thing it does, and that it leaves
   - say what on the product responds (the key travels down and springs back, the screen lights, the cap turns, liquid pours)
   - one action, one hand, no face. Do not describe the camera, the light or the background.

Return JSON:
{{
  "style": {{
    "one_line": "the look in one sentence a stranger could act on",
    "palette": [{{"hex": "#rrggbb", "role": "background | type | accent | product colour", "how_much": "most of the frame | small accents | ..."}}],
    "background": "what is behind things: flat colour, which one, any texture or gradient",
    "type": {{"brand_font": "what the page uses", "closest_available": "one of {toolkit_fonts}", "case": "lower | upper | sentence",
              "weight": "thin | regular | bold", "size_and_placement": "how big type is against the frame and where it sits",
              "how_much_text": "how many words a frame carries"}},
    "product_photography": ["how the product is shown: angle, light, shadow, scale in frame, what is around it"],
    "layout": ["rules of composition a frame must follow"],
    "voice": ["how the copy sounds, with 2 or 3 phrases quoted from the page"],
    "never": ["things this brand visibly never does, that a generic ad would"]
  }},
  "assets": [{{"n": 3, "name": "short_snake_case", "kind": "product | logo | detail | in_use", "shows": "what is in the picture",
               "background": "white | light grey | transparent | scene", "use_for": "what an ad should do with it"}}],
  "actions": [{{"name": "short_snake_case", "n": 3, "action": "two or three exact sentences as described in C", "shows": "what this proves about the product"}}],
  "logo": {{"n": null, "wordmark": "the brand name exactly as the brand writes it, with its case", "how_to_draw": "font, case, weight, colour, where it sits"}},
  "page_shot": "site.png or site_clean.png: the one that shows the brand's page best, with no pop-up over it and the layout intact"
}}"""

LOOK_BLIND = """PRODUCT: {name}
BRIEF: {brief}

There is no page to look at for this product. Work out how it should look from what it is: think of the two or three
best-known brands in exactly this category and what their ads and packaging have in common, then choose one specific,
committed look for this product that fits the brief's own words. Say which brands you drew on.

Return JSON with the same shape as a style sheet:
{{"style": {{"one_line": "", "palette": [{{"hex": "", "role": "", "how_much": ""}}], "background": "",
  "type": {{"brand_font": "unknown", "closest_available": "one of {toolkit_fonts}", "case": "", "weight": "", "size_and_placement": "", "how_much_text": ""}},
  "product_photography": [""], "layout": [""], "voice": [""], "never": [""], "drawn_from": ["brand: what was borrowed"]}},
 "assets": [], "logo": {{"n": null, "wordmark": "{name}", "how_to_draw": ""}}}}"""

DIG_SYSTEM = """You research a product for an ad team. You are literal and specific, and you only write down what a source says.
A product truth is something TRUE and DISTINCTIVE about this product that a camera or microphone could show: a physical
detail, a behaviour, a sound, a number. Not a benefit, not a slogan, not a feeling. Every truth carries its source.
You have web search and web fetch. Be quick: at most 6 tool calls. Your last message is only JSON."""

DIG_PROMPT = """BRIEF:
{brief}

{page_block}

{notes_block}

Find out, in this order, and stop early if the brand has little online:
1. What is true and showable about the product (the page above is the main source; search only to fill gaps).
2. How this brand's OWN ads and launch films are built. Search for them. For each one you can find described: what happens
   in the first second, how it is structured, what the sound is, how much text or voice there is, how it ends.
3. Only if the brand has no ads you can find: the same for the two best ads of comparable products, and say they are comparables.

Return JSON:
{{
  "product": "name",
  "category": "what kind of thing it is, in plain words",
  "audience": "who would stop scrolling for this, one line",
  "truths": [{{"id": "t1", "truth": "...", "source": "brief | page | <url> | notes", "showable_as": "what you would literally see or hear"}}],
  "must_see": "the single thing the viewer must come away knowing or having seen",
  "avoid": ["things that would be wrong, off-brand or generic for this product"],
  "tone": "how the brand talks, one line",
  "own_ads": [{{"title": "", "source": "url or notes", "comparable": false, "first_second": "", "structure": "", "sound": "", "text_and_voice": "", "ending": ""}}],
  "ad_grammar": ["3 to 6 rules an ad must follow to feel like this brand made it, drawn from its own ads"],
  "sound": ["what this brand's ads sound like: music or none, what kind, product sounds, voice"],
  "copy_bank": ["10 to 16 short lines copied WORD FOR WORD from the page text or the brand's own ads and notes: headlines, labels, taglines, calls to action. Keep the exact case and punctuation. No paraphrase, nothing you wrote."],
  "music_picks": [{{"id": "a track id from the music bank below", "why": "one line"}}],
  "footprint": "strong | some | none"
}}
Give 4 to 6 truths, most distinctive first.

MUSIC BANK (real, licensed tracks; pick the 3 that fit how this brand's ads sound, best first; [] if the bank is empty).
`heard` is what a listener actually heard (quality 0-3; 3 = a track a design-led brand would choose). Trust it over the
title and tags, prefer quality 2-3, and never pick a track whose avoid_for describes this brand:
{music_bank}"""


def brand_notes(brief: dict, repo_root: Path, limit: int = 12000) -> str:
    """The team's own notes on this brand, if we have any (Brand Info/). Hidden briefs will have none."""
    folder = repo_root / "Brand Info"
    if not folder.is_dir():
        return ""
    words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", brief["name"])]
    initials = "".join(w[0] for w in re.findall(r"[A-Za-z]+", brief["name"])[:2]).lower()
    out = []
    for path in sorted(folder.glob("*.md")):
        text = path.read_text(errors="ignore")
        head = (path.stem + " " + text[:600]).lower()
        if any(w in head for w in words[:2]) or (len(initials) == 2 and path.stem.lower().startswith(initials + " ")):
            out.append(f"--- {path.name} ---\n{text.strip()}")
    return "\n\n".join(out)[:limit]


# ---------- 3. pack ----------

def reference_sheet(pack: Path, assets: list[dict], page_shot: str = "site.png") -> Path | None:
    """One picture for the judge: the brand's page beside its product photos."""
    site = pack / page_shot if (pack / page_shot).exists() else pack / "site.png"
    tiles = []
    if site.exists():
        im = Image.open(site).convert("RGB")
        tiles.append(("the brand's own page", im.crop((0, 0, im.width, min(im.height, int(im.width * 1.25))))))
    for a in assets[:5]:
        path = pack / "assets" / a["file"]
        if path.exists():
            tiles.append((f"{a.get('kind', 'asset')}: {a.get('name', '')}"[:22], Image.open(path)))
    if not tiles:
        return None
    return tile(tiles, pack / "reference.jpg", cols=3, cell=640)


def brand_md(task: dict) -> str:
    s = task.get("style", {})
    t = s.get("type", {})
    lines = [f"# {task.get('product')}: brand pack", "", f"**The look, in one line:** {s.get('one_line', '')}", "",
             "## Colours (measured from the brand's page; use these exact values)"]
    lines += [f"- `{p.get('hex')}` {p.get('role', '')} ({p.get('how_much', '')})" for p in s.get("palette", [])]
    lines += ["", f"**Background:** {s.get('background', '')}", "", "## Type",
              f"- Brand font: {t.get('brand_font', '')}. Closest in the toolkit: `{t.get('closest_available', '')}`.",
              f"- Case: {t.get('case', '')}. Weight: {t.get('weight', '')}.",
              f"- Size and placement: {t.get('size_and_placement', '')}", f"- How much text: {t.get('how_much_text', '')}",
              f"- Logo: \"{task.get('logo', {}).get('wordmark', '')}\". {task.get('logo', {}).get('how_to_draw', '')}"]
    for title, key in (("How the product is photographed", "product_photography"), ("Layout", "layout"), ("Voice", "voice"),
                       ("This brand never", "never"), ("Look drawn from (no brand page was found)", "drawn_from")):
        if s.get(key):
            lines += ["", f"## {title}"] + [f"- {x}" for x in s[key]]
    if task.get("assets"):
        lines += ["", "## Real assets (in `assets/`; the product is always one of these, never redrawn)"]
        lines += [f"- `assets/{a['file']}` ({a.get('kind')}, {a.get('width')}x{a.get('height')}, background: {a.get('background')}): "
                  f"{a.get('shows', '')}. Use: {a.get('use_for', '')}" for a in task["assets"]]
    if task.get("ad_grammar"):
        lines += ["", "## How this brand's own ads are built"] + [f"- {x}" for x in task["ad_grammar"]]
    if task.get("sound"):
        lines += ["", "## Sound"] + [f"- {x}" for x in task["sound"]]
    if task.get("music_picks"):
        lines += ["", "## Music (real tracks from the team's bank, picked for this brand: `tk.music(id, seconds)`)"]
        lines += [f"- `{m['id']}`: {m.get('why', '')}" for m in task["music_picks"]]
    if task.get("copy_bank"):
        lines += ["", "## The brand's own copy (word for word; the only lines allowed on screen besides the product name)"]
        lines += [f"- {x}" for x in task["copy_bank"]]
    for ad in task.get("own_ads", []):
        tag = " (comparable product, not this brand)" if ad.get("comparable") else ""
        lines += ["", f"### {ad.get('title', 'ad')}{tag}", f"- First second: {ad.get('first_second', '')}",
                  f"- Structure: {ad.get('structure', '')}", f"- Sound: {ad.get('sound', '')}",
                  f"- Text and voice: {ad.get('text_and_voice', '')}", f"- Ending: {ad.get('ending', '')}"]
    lines += ["", "## Product truths"] + [f"- {x['truth']} (shown as: {x.get('showable_as', '')}; source: {x.get('source', '')})"
                                           for x in task.get("truths", [])]
    return "\n".join(lines) + "\n"


def find_url(brief: dict, log, pack: Path) -> str | None:
    """The brand's own official page for this product, found by web search. None if there isn't one."""
    pack.mkdir(parents=True, exist_ok=True)
    try:
        out = agent(f"Find the official web page, on the brand's own site, that best shows this product (or products) with real "
                    f"product photos. Prefer the brand's own product page over retailers, news or Wikipedia. If several products "
                    f"are named, the brand's range page that shows them all.\n\nBRIEF\n{brief['text'][:3000]}\n\n"
                    'End with only this JSON: {"url": "https://..." or null, "why": "one line"}',
                    system="You find official brand web pages. Brand sites often block automated fetches (403): that is fine, answer from "
                           "the search results. Never ask a question or explain at length. Your last message is only the JSON object.",
                    tools="WebSearch,WebFetch", dirs=[], cwd=pack, log=log, role="find_url", timeout=90)
        url = out.get("url")
    except Exception as exc:   # it answered in prose: take the first link it gave in its logged reply
        said = str(getattr(exc, "doc", "")) + str(exc)
        try:
            calls = [json.loads(l) for l in Path(log.path).read_text().splitlines()]
            said += " ".join(str(e.get("output", "")) for e in calls if e.get("role") == "find_url")
        except Exception:
            pass
        found = re.search(r"https?://[^\s)>\]`\"'*]+", said)
        url = found.group(0).rstrip(".,;") if found else None
        log.emit("note", text=f"brand page from the finder's prose: {url}")
    return url if isinstance(url, str) and url.startswith("http") else None


def research(brief: dict, log, deadline, pack: Path | None = None, repo_root: Path | None = None) -> dict:
    """Brief -> brand pack. Returns the task dict (also written to <pack>/brand.json)."""
    repo_root = repo_root or Path(__file__).resolve().parent.parent
    pack = Path(pack or repo_root / "outputs" / Path(brief["path"]).stem / "brand")
    if pack.exists():
        shutil.rmtree(pack)
    if not brief.get("url"):
        brief = {**brief, "url": find_url(brief, log, pack)}
    notes = brand_notes(brief, repo_root)
    brief = {**brief, "more_urls": [u for u in dict.fromkeys(re.findall(r"https?://[^\s)>\]`\"']+", brief["text"] + "\n" + notes))
                                    if u.rstrip("/.,") != str(brief.get("url") or "").rstrip("/")]}   # no link given: find the brand's own page, so we have real photos
    got = gather(brief, pack, log)
    tiers = ["brief"] + (["brand page"] if got["text"] or got["screenshot"] else [])
    notes = brand_notes(brief, repo_root)
    if notes:
        tiers.append("team notes")

    fmt = dict(name=brief["name"], brief=brief["text"], url=brief["url"], toolkit_fonts=", ".join(TOOLKIT_FONTS))
    music_dir = repo_root / "Music"
    bank = []
    if (music_dir / "tracks.json").exists():
        bank = [{k: t.get(k) for k in ("id", "genre", "mood", "energy", "archetype", "duration_seconds")}
                for t in json.loads((music_dir / "tracks.json").read_text()).get("tracks", [])
                if (music_dir / t.get("file_path", "")).is_file()]
        heard = {h["id"]: h for h in (json.loads((music_dir / "listened.json").read_text())
                                       if (music_dir / "listened.json").exists() else [])}
        for t in bank:   # what Gemini actually heard beats what the title says
            h = heard.get(t["id"])
            if h:
                t.update(heard={k: h.get(k) for k in ("sounds_like", "bpm", "quality", "suits", "avoid_for")})
        bank.sort(key=lambda t: -((t.get("heard") or {}).get("quality") or 0))
    can_look = bool(got["screenshot"] or got["candidates"])
    look_prompt = (LOOK_PROMPT.format(
        **fmt, clean_note=("\n- site_clean.png: the same page re-rendered with cookie banners and pop-ups hidden. Its layout can "
                           "break. Read it too if site.png has a pop-up over it.") if got.get("screenshot_clean") else "",
        site_palette=json.dumps(got["site_palette"]), fonts=", ".join(got["fonts"]) or "none found",
        candidates=json.dumps([{k: c[k] for k in ("n", "file", "width", "height", "alpha", "alt", "hint", "palette")}
                               for c in got["candidates"]])) if can_look else LOOK_BLIND.format(**fmt))
    dig_prompt = DIG_PROMPT.format(
        brief=brief["text"],
        page_block=f"TEXT OF {brief['url']}:\n{got['text']}" if got["text"] else "The brief's page gave no text. Search for the product.",
        notes_block=f"OUR TEAM'S NOTES ON THIS BRAND AND ITS ADS (trust these; source = notes):\n{notes}" if notes else "",
        music_bank=json.dumps(bank, ensure_ascii=False))
    budget = max(60, deadline.left() - 15)
    with ThreadPoolExecutor(2) as pool:
        look_f = pool.submit(agent, look_prompt, system=LOOK_SYSTEM, tools="Read" if can_look else "WebSearch",
                             dirs=[pack], cwd=pack, log=log, role="look", timeout=budget)
        dig_f = pool.submit(agent, dig_prompt, system=DIG_SYSTEM, tools="WebSearch,WebFetch", dirs=[], cwd=pack, log=log,
                            role="dig", timeout=budget)
        try:
            look = look_f.result()
        except Exception as exc:
            log.emit("note", text=f"Look agent failed ({exc}); the style sheet falls back to measured colours and fonts.")
            look = {}
        try:
            task = dig_f.result()
        except Exception as exc:
            log.emit("note", text=f"Dig agent failed ({exc}); truths fall back to the raw brief.")
            task = {}

    task.setdefault("product", brief["name"])
    for key, default in (("category", ""), ("audience", ""), ("must_see", brief["name"]), ("avoid", []), ("tone", ""),
                         ("own_ads", []), ("ad_grammar", []), ("sound", []), ("copy_bank", []), ("music_picks", [])):
        task.setdefault(key, default)
    known = {t["id"] for t in bank}
    task["music_picks"] = [m for m in task["music_picks"] if isinstance(m, dict) and m.get("id") in known]
    if bank and not task["music_picks"]:
        task["music_picks"] = [{"id": bank[0]["id"], "why": "fallback: the dig agent picked nothing usable"}]
    task["music_dir"] = str(music_dir)
    if not task.get("truths"):
        task["truths"] = [{"id": "t1", "truth": brief["text"].splitlines()[-1], "source": "brief", "showable_as": ""}]
    for i, t in enumerate(task["truths"], 1):
        t.setdefault("id", f"t{i}")
        t["verified"] = t.get("source") not in (None, "", "brief")
    if any(not a.get("comparable") for a in task["own_ads"]):
        tiers.append("the brand's own ads")
    if any(a.get("comparable") for a in task["own_ads"]) or not can_look:
        tiers.append("comparable products")

    # the style sheet: what the agent saw, or what was measured
    style = look.get("style") or {
        "one_line": "", "background": "",
        "palette": [{"hex": p["hex"], "role": "", "how_much": f"{int(p['share'] * 100)}% of the page"} for p in got["site_palette"]],
        "type": {"brand_font": ", ".join(got["fonts"][:2]), "closest_available": "helvetica_neue"}}
    task["style"] = style
    task["logo"] = look.get("logo") or {"n": None, "wordmark": brief["name"], "how_to_draw": ""}

    # the assets: copy what the agent picked; if it picked nothing, the three largest pictures
    by_n = {c["n"]: c for c in got["candidates"]}
    picks = [a for a in look.get("assets", []) if a.get("n") in by_n]
    if not picks:
        picks = [{"n": c["n"], "name": f"image_{c['n']}", "kind": "unsorted", "shows": c.get("alt", ""), "background": "",
                  "use_for": "check it before using"} for c in got["candidates"][:3]]
    (pack / "assets").mkdir(exist_ok=True)
    assets, used = [], set()
    for a in picks:
        c = by_n[a["n"]]
        name = re.sub(r"[^a-z0-9_]+", "_", str(a.get("name") or f"image_{a['n']}").lower()).strip("_") or f"image_{a['n']}"
        while name in used:
            name += "_b"
        used.add(name)
        file = f"{name}{Path(c['file']).suffix}"
        shutil.copyfile(pack / "candidates" / c["file"], pack / "assets" / file)
        assets.append({"file": file, "name": name, "kind": a.get("kind", ""), "shows": a.get("shows", ""),
                       "background": a.get("background", ""), "use_for": a.get("use_for", ""), "width": c["width"],
                       "height": c["height"], "alpha": c["alpha"], "source_url": c["url"]})
    task["assets"] = assets
    file_of = {a["source_url"]: a["file"] for a in assets}
    task["actions"] = [{"name": x.get("name"), "asset": file_of[by_n[x["n"]]["url"]], "action": x.get("action"), "shows": x.get("shows", "")}
                       for x in look.get("actions", []) if x.get("n") in by_n and by_n[x["n"]]["url"] in file_of and x.get("action")]
    # the product's own signal colours, measured from its photos (a page palette misses small bright accents)
    seen = {p.get("hex", "").lower() for p in style.get("palette", [])}
    for a in [a for a in assets if a["kind"] == "product"][:1] or assets[:1]:
        for hx in accents(Image.open(pack / "assets" / a["file"])):
            if hx not in seen:
                seen.add(hx)
                style.setdefault("palette", []).append({"hex": hx, "role": "accent (the product's own signal colour)",
                                                        "how_much": f"small hits only; measured from assets/{a['file']}"})
    task["research_tiers"] = tiers
    task["brand_pack"] = str(pack)
    shot = look.get("page_shot") if look.get("page_shot") in ("site.png", "site_clean.png") else "site.png"
    task["page_shot"] = shot
    ref = reference_sheet(pack, assets, shot)
    task["reference"] = ref.name if ref else None
    (pack / "brand.json").write_text(json.dumps(task, indent=2, ensure_ascii=False))
    (pack / "brand.md").write_text(brand_md(task))
    log.emit("decision", id="brand_pack", action="built", reason=f"tiers: {', '.join(tiers)}",
             assets=[a["file"] for a in assets], palette=[p.get("hex") for p in style.get("palette", [])],
             footprint=task.get("footprint"))
    return task


if __name__ == "__main__":  # python3 -m lightbulb.research briefs/01-ep-133.md
    import sys

    from .clock import Deadline
    from .events import EventLog

    for arg in sys.argv[1:]:
        b = parse_brief(Path(arg))
        out = Path(__file__).resolve().parent.parent / "outputs" / "_research" / Path(arg).stem
        t = time.monotonic()
        task = research(b, EventLog(out), Deadline(300), pack=out / "brand")
        print(f"{arg}: {time.monotonic() - t:.0f}s, tiers {task['research_tiers']}, {len(task['assets'])} assets -> {out / 'brand'}")
