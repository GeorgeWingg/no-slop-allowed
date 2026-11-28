"""Call one fal music model and keep the audio. Stdlib only, so it runs on a clean checkout.

    python tools/music_test.py --prompt-file music/nike.md --variant creative --seconds 12
"""

from __future__ import annotations

import argparse
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QUEUE = os.environ.get("FAL_QUEUE_BASE", "https://queue.fal.run")
MODEL = "fal-ai/lyria2"
PRICES = {
    "fal-ai/lyria2": 0.08,
    "fal-ai/minimax-music/v2.6": 0.15,
    "mureka/v9.5/generate/instrumental": 0.15,
}
POLL_SECONDS = 2.0
TIMEOUT = 300.0


def load_key() -> str:
    key = os.environ.get("FAL_KEY", "").strip()
    if key:
        return key
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("FAL_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("FAL_KEY not found in the environment or .env")


def call(url: str, payload: dict | None, key: str, method: str = "POST") -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Key {key}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")
        raise SystemExit(f"{method} {url} -> {exc.code}\n{body[:1200]}")


def find_url(response: dict) -> str | None:
    for value in response.values():
        if isinstance(value, dict) and value.get("url"):
            return str(value["url"])
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and item.get("url"):
                    return str(item["url"])
    return None


def download(url: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as resp, out.open("wb") as handle:
        while chunk := resp.read(1 << 20):
            handle.write(chunk)


def read_prompt(path: Path, variant: str) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    block = ""
    capture = False
    for line in text.splitlines():
        if line.strip().lower().startswith(f"## {variant}"):
            capture = True
            continue
        if capture and line.startswith("## "):
            break
        if capture:
            block += line + "\n"
    if not block.strip():
        raise SystemExit(f"variant '{variant}' not found in {path}")

    prompt_line = ""
    negative_line = ""
    for line in block.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("prompt:"):
            prompt_line = stripped.split(":", 1)[1].strip()
        elif stripped.lower().startswith("negative:"):
            negative_line = stripped.split(":", 1)[1].strip()
    if not prompt_line:
        raise SystemExit(f"variant '{variant}' has no 'prompt:' line")
    return prompt_line, negative_line


def build_payload(model: str, prompt: str, negative: str, seconds: int) -> dict:
    if model == "fal-ai/lyria2":
        payload: dict = {"prompt": prompt, "seconds_total": seconds}
        if negative:
            payload["negative_prompt"] = negative
        return payload
    if model == "fal-ai/minimax-music/v2.6":
        return {
            "prompt": prompt,
            "is_instrumental": True,
            "audio_setting": {"format": "mp3", "bitrate": 128000},
        }
    if model == "mureka/v9.5/generate/instrumental":
        return {"prompt": prompt}
    raise SystemExit(f"no payload builder for {model}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate one music bed with fal.")
    parser.add_argument("--prompt-file", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--seconds", type=int, default=12)
    parser.add_argument("--out", required=True)
    parser.add_argument("--model", default=MODEL)
    args = parser.parse_args()

    prompt, negative = read_prompt(ROOT / args.prompt_file, args.variant)
    payload = build_payload(args.model, prompt, negative, args.seconds)

    key = load_key()
    print(f"model   {args.model}")
    print(f"payload {json.dumps(payload)[:400]}")

    started = time.time()
    submitted = call(f"{QUEUE}/{args.model}", payload, key)
    status_url = submitted.get("status_url")
    response_url = submitted.get("response_url")
    if not status_url or not response_url:
        print(json.dumps(submitted, indent=2)[:1500])
        return 1

    result = None
    deadline = time.time() + TIMEOUT
    while time.time() < deadline:
        status = call(status_url, None, key, method="GET")
        state = str(status.get("status", "")).upper()
        if state in {"COMPLETED", "OK", "SUCCESS"}:
            result = call(response_url, None, key, method="GET")
            break
        if state in {"FAILED", "ERROR", "CANCELLED"}:
            detail = ""
            try:
                detail = json.dumps(call(response_url, None, key, method="GET"))[:1200]
            except SystemExit as exc:
                detail = str(exc)
            print(f"job {state}\n{json.dumps(status)[:600]}\n{detail}")
            return 1
        time.sleep(POLL_SECONDS)

    if result is None:
        print("timed out waiting for the job")
        return 1

    print("response " + json.dumps(result)[:600])
    url = find_url(result)
    if not url:
        print("no audio url in the response")
        return 1

    out = Path(args.out)
    meta = result.get("audio") if isinstance(result.get("audio"), dict) else {}
    suffix = Path(str(meta.get("file_name") or "")).suffix
    if not suffix:
        suffix = {"audio/wav": ".wav", "audio/mpeg": ".mp3", "audio/mp3": ".mp3"}.get(
            str(meta.get("content_type", "")), ".wav"
        )
    out = out.with_suffix(suffix)
    download(url, out)
    elapsed = time.time() - started
    print(f"audio   {out}  {out.stat().st_size / 1024:.0f} KB  {elapsed:.1f}s  est ${PRICES.get(args.model, 0):.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())