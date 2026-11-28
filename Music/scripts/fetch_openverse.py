#!/usr/bin/env python3
"""Fetch the starter music bank from Openverse (CC0 / CC BY audio only).

Sources: Wikimedia Commons audio + Freesound (+ Jamendo where the direct
URL works). No API key needed. Every track keeps its licence, attribution
line and source URL in tracks.json — that is the licence audit trail.

Run:  python3 scripts/fetch_openverse.py
Requires: ffmpeg/ffprobe on PATH, python3 with requests (or urllib only —
this script uses urllib so there are no dependencies).
"""
import json, os, re, subprocess, sys, time, urllib.parse, urllib.request

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRACKS_DIR = os.path.join(BASE, "tracks")
OUT_JSON = os.path.join(BASE, "tracks.json")

# archetype -> (energy 1-5, moods, queries in priority order)
ARCHETYPES = {
    "anthemic-sport": (5, ["anthemic", "driving", "determined"],
                       ["epic cinematic drums", "anthemic rock instrumental",
                        "sports anthem", "epic orchestral"]),
    "lofi-playful-tech": (3, ["playful", "deadpan", "lo-fi"],
                          ["lofi hip hop", "chiptune", "playful electronic",
                           "lofi beat"]),
    "quirky-indie-food": (4, ["funky", "quirky", "bright"],
                          ["funky bass", "upbeat funk", "quirky indie",
                           "playful funk"]),
    "warm-calm-saas": (2, ["warm", "calm", "reassuring"],
                       ["calm piano", "warm acoustic guitar",
                        "gentle piano", "soft acoustic"]),
    "luxury-minimal": (1, ["minimal", "luxurious", "spacious"],
                       ["minimal piano ambient", "sparse piano",
                        "ambient piano", "minimal ambient"]),
    "street-hype": (5, ["hype", "urban", "bold"],
                    ["trap beat", "hip hop beat energetic",
                     "energetic hip hop instrumental", "trap instrumental"]),
    "calm-wellness": (1, ["calm", "ambient", "soft"],
                      ["ambient meditation", "soft ambient pads",
                       "calm ambient", "meditation music"]),
    "bold-launch": (5, ["bold", "cinematic", "launch"],
                    ["epic cinematic trailer", "bold electro",
                     "cinematic trailer music", "epic launch"]),
}

BAD_WORDS = re.compile(r"vocal|lyric|singing|singer|song with|acapella|a cappella",
                       re.IGNORECASE)


def api_search(query, page_size=20):
    params = urllib.parse.urlencode({
        "q": query, "page_size": page_size,
        "license": "cc0,by", "license_type": "commercial",
    })
    req = urllib.request.Request(
        f"https://api.openverse.org/v1/audio/?{params}",
        headers={"User-Agent": "hackathon-music-bank/1.0 (research use)"})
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


def download(url, dest):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            f.write(chunk)
    return os.path.getsize(dest)


def slugify(s):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:50] or "track"


def main():
    os.makedirs(TRACKS_DIR, exist_ok=True)
    bank = {"bank_name": "Hackathon music bank — starter pack",
            "tracks": [], "archetypes": {}}
    seen_urls, seen_titles = set(), set()
    for archetype, (energy, moods, queries) in ARCHETYPES.items():
        picked = []
        for query in queries:
            if len(picked) >= 3:
                break
            try:
                data = api_search(query)
            except Exception as e:
                print(f"[{archetype}] search {query!r} failed: {e}", file=sys.stderr)
                continue
            for r in data.get("results", []):
                if len(picked) >= 3:
                    break
                url = r.get("url") or ""
                title = (r.get("title") or "Untitled").strip()
                dur_ms = r.get("duration") or 0
                if url in seen_urls or title.lower() in seen_titles:
                    continue
                if not (40_000 <= dur_ms <= 240_000):
                    continue
                if r.get("filetype") not in ("mp3", "ogg", "ogx", "wav"):
                    continue
                if BAD_WORDS.search(title):
                    continue
                ext = {"mp3": "mp3", "ogg": "ogg", "ogx": "ogg",
                       "wav": "wav"}[r["filetype"]]
                tid = f"{archetype}-{len(picked)+1:02d}-{slugify(title)}"
                dest = os.path.join(TRACKS_DIR, f"{tid}.{ext}")
                try:
                    size = download(url, dest)
                    if size < 50_000:
                        os.remove(dest)
                        continue
                    dur = probe_duration(dest)
                    if dur is None or dur < 30:
                        os.remove(dest)
                        continue
                except Exception as e:
                    print(f"[{archetype}] download {title!r} failed: {e}",
                          file=sys.stderr)
                    if os.path.exists(dest):
                        os.remove(dest)
                    continue
                seen_urls.add(url)
                seen_titles.add(title.lower())
                picked.append({
                    "id": tid,
                    "title": title,
                    "artist": r.get("creator") or "Unknown",
                    "source": r.get("provider") or r.get("source") or "openverse",
                    "source_url": r.get("foreign_landing_url") or "",
                    "download_url": url,
                    "licence": f"{r.get('license','')} {r.get('license_version','')}".strip(),
                    "licence_url": r.get("license_url") or "",
                    "attribution_required": (r.get("license") or "") == "by",
                    "attribution": r.get("attribution") or "",
                    "bpm": None,
                    "bpm_source": "unmeasured — verify by ear before final cut",
                    "energy": energy,
                    "mood": moods,
                    "genre": query,
                    "archetype": [archetype],
                    "hook_at_seconds": None,
                    "loopable": dur <= 120,
                    "has_vocals": False,
                    "duration_seconds": round(dur, 1),
                    "file_path": f"tracks/{os.path.basename(dest)}",
                    "content_id_risk": "low — CC0/CC BY, not a commercial label track",
                    "notes": f"Found via Openverse search {query!r}. Instrumental assumed from title/tags — listen before use in a brand video.",
                })
                print(f"[{archetype}] {tid} ({dur:.0f}s, {r.get('license')})")
            time.sleep(0.5)
        bank["tracks"].extend(picked)
        bank["archetypes"][archetype] = {
            "energy": energy, "moods": moods,
            "track_ids": [t["id"] for t in picked]}
        if len(picked) < 3:
            print(f"WARNING [{archetype}] only {len(picked)} tracks", file=sys.stderr)
    with open(OUT_JSON, "w") as f:
        json.dump(bank, f, indent=2)
    print(f"\nDone: {len(bank['tracks'])} tracks -> {OUT_JSON}")


if __name__ == "__main__":
    main()
