#!/usr/bin/env python3
"""Batch 2 — high-energy, EDM-like, social-media-friendly.

Same licence rules as batch 1: Openverse, CC0 / CC BY only, licence +
attribution + source URL recorded per track. Brand name first in every
filename, e.g. Nike-01-....mp3, so a track is identifiable at a glance.

Each brand gets its own EDM flavour — same energy level, different
sound — so the music still works uniquely per brand:
  Nike               big-room / anthemic EDM, driving, 128 BPM feel
  TeenageEngineering electro / synthwave EDM, playful bleeps, 120 BPM
  MinorFigures       funky disco house, groovy bass, 122 BPM
  Granola            uplifting melodic house, warm but driving, 124 BPM
  LuxuryMinimal      melodic techno, sparse but driving
  StreetHype         trap / bass EDM, hard drop
  UpliftingWellness  tropical / uplifting house, bright, high energy
  BoldLaunch         festival big-room EDM, riser into a hit

Run: python3 scripts/fetch_batch2.py   (parallel downloads, ~5 min)
"""
import json, os, re, subprocess, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRACKS_DIR = os.path.join(BASE, "tracks")
OUT_JSON = os.path.join(BASE, "tracks.json")

# brand -> (energy, moods, queries in priority order, archetype key)
BRANDS = {
    "Nike": (5, ["anthemic", "driving", "determined"],
             ["big room house", "anthemic EDM", "epic electronic dance",
              "energetic EDM"], "anthemic-sport"),
    "TeenageEngineering": (4, ["playful", "electro", "synthwave"],
             ["electro house", "synthwave", "chiptune electronic dance",
              "retro electro"], "lofi-playful-tech"),
    "MinorFigures": (4, ["funky", "groovy", "bright"],
             ["funky house", "disco house", "groovy electronic dance",
              "funky EDM"], "quirky-indie-food"),
    "Granola": (4, ["uplifting", "warm", "driving"],
             ["uplifting house", "melodic house", "tropical house",
              "upbeat melodic electronic"], "warm-calm-saas"),
    "LuxuryMinimal": (4, ["minimal", "driving", "sleek"],
             ["melodic techno", "minimal techno", "deep techno driving",
              "techno electronic"], "luxury-minimal"),
    "StreetHype": (5, ["hype", "urban", "bold"],
             ["trap EDM", "bass house", "dubstep energetic",
              "hard trap beat"], "street-hype"),
    "UpliftingWellness": (4, ["uplifting", "bright", "energetic"],
             ["tropical house", "uplifting electronic", "feel good EDM",
              "summer house"], "calm-wellness"),
    "BoldLaunch": (5, ["bold", "cinematic", "festival"],
             ["festival EDM", "big room EDM", "epic electro house",
              "cinematic EDM"], "bold-launch"),
}

BAD_WORDS = re.compile(
    r"vocal|lyric|singing|singer|acapella|a cappella|ambient meditation|"
    r"sleep|relaxation|calm piano|soft piano|lullaby", re.IGNORECASE)


def api_search(query, page_size=20):
    params = urllib.parse.urlencode({
        "q": query, "page_size": page_size,
        "license": "cc0,by", "license_type": "commercial",
    })
    req = urllib.request.Request(
        f"https://api.openverse.org/v1/audio/?{params}",
        headers={"User-Agent": "hackathon-music-bank/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return None


def fetch_one(args):
    brand, query, r = args
    url = r.get("url") or ""
    title = (r.get("title") or "Untitled").strip()
    ext = {"mp3": "mp3", "ogg": "ogg", "ogx": "ogg", "wav": "wav"}.get(
        r.get("filetype"))
    if not ext:
        return None
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:45] or "track"
    dest = os.path.join(TRACKS_DIR, f"{brand}-XX-{slug}.{ext}")
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=25) as resp, \
                open(dest, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
        if os.path.getsize(dest) < 50_000:
            os.remove(dest)
            return None
        dur = probe_duration(dest)
        if dur is None or dur < 30:
            os.remove(dest)
            return None
    except Exception as e:
        if os.path.exists(dest):
            os.remove(dest)
        return None
    return dest, dur, r


def main():
    os.makedirs(TRACKS_DIR, exist_ok=True)
    bank = {"bank_name": "Hackathon music bank — batch 2 (high-energy EDM)",
            "batch": 2, "tracks": [], "brands": {}}
    seen_urls, seen_titles = set(), set()
    for brand, (energy, moods, queries, archetype) in BRANDS.items():
        picked = []
        candidates = []
        for query in queries:
            if len(candidates) >= 12:
                break
            try:
                data = api_search(query)
            except Exception as e:
                print(f"[{brand}] search {query!r} failed: {e}", file=sys.stderr)
                continue
            for r in data.get("results", []):
                url, title = r.get("url") or "", (r.get("title") or "").strip()
                dur_ms = r.get("duration") or 0
                if url in seen_urls or title.lower() in seen_titles:
                    continue
                if not (40_000 <= dur_ms <= 200_000):
                    continue
                if r.get("filetype") not in ("mp3", "ogg", "ogx", "wav"):
                    continue
                if BAD_WORDS.search(title):
                    continue
                seen_urls.add(url)
                seen_titles.add(title.lower())
                candidates.append((brand, query, r))
            time.sleep(0.3)
        # download in parallel, keep first 3 that verify
        with ThreadPoolExecutor(max_workers=4) as ex:
            for res in ex.map(fetch_one, candidates):
                if res is None or len(picked) >= 3:
                    continue
                dest, dur, r = res
                n = len(picked) + 1
                final = os.path.join(
                    TRACKS_DIR,
                    os.path.basename(dest).replace("-XX-", f"-{n:02d}-", 1))
                os.rename(dest, final)
                title = (r.get("title") or "Untitled").strip()
                picked.append({
                    "id": f"{brand}-{n:02d}",
                    "brand": brand,
                    "title": title,
                    "artist": r.get("creator") or "Unknown",
                    "source": r.get("provider") or r.get("source") or "openverse",
                    "source_url": r.get("foreign_landing_url") or "",
                    "download_url": r.get("url") or "",
                    "licence": f"{r.get('license','')} {r.get('license_version','')}".strip(),
                    "licence_url": r.get("license_url") or "",
                    "attribution_required": (r.get("license") or "") == "by",
                    "attribution": r.get("attribution") or "",
                    "bpm": None,
                    "bpm_source": "unmeasured — verify by ear before final cut",
                    "energy": energy,
                    "mood": moods,
                    "genre": "EDM / electronic dance",
                    "archetype": [archetype],
                    "hook_at_seconds": None,
                    "loopable": dur <= 120,
                    "has_vocals": False,
                    "duration_seconds": round(dur, 1),
                    "file_path": f"tracks/{os.path.basename(final)}",
                    "content_id_risk": "low — CC0/CC BY, not a commercial label track",
                    "notes": "Batch 2: high-energy EDM. Instrumental assumed from title/tags — listen before use in a brand video.",
                })
                print(f"[{brand}] {os.path.basename(final)} ({dur:.0f}s, {r.get('license')})")
        # clean up any extra verified downloads beyond the first 3
        bank["tracks"].extend(picked)
        bank["brands"][brand] = {
            "energy": energy, "moods": moods, "archetype": archetype,
            "track_ids": [t["id"] for t in picked]}
        if len(picked) < 3:
            print(f"WARNING [{brand}] only {len(picked)} tracks", file=sys.stderr)
    # clean up any extra verified downloads beyond the first 3
    for f in os.listdir(TRACKS_DIR):
        if "-XX-" in f:
            os.remove(os.path.join(TRACKS_DIR, f))
    with open(OUT_JSON, "w") as f:
        json.dump(bank, f, indent=2)
    print(f"\nDone: {len(bank['tracks'])} tracks -> {OUT_JSON}")


if __name__ == "__main__":
    main()
