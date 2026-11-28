"""fal wrappers: cached by input hash, spend-ledgered, budget-guarded.

Stdlib only, so a clean checkout needs no install. Every call is written to
outputs/events.jsonl, which is also what traces.json is built from.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = Path(os.environ.get("FAL_CACHE_DIR", ROOT / "outputs" / ".cache" / "fal"))
LEDGER = Path(os.environ.get("FAL_LEDGER", ROOT / "outputs" / ".cache" / "ledger.json"))
EVENTS = Path(os.environ.get("FAL_EVENTS", ROOT / "outputs" / "events.jsonl"))
BUDGET = Path(os.environ.get("FAL_BUDGET", ROOT / "tools" / "budget.json"))
REGISTRY = Path(os.environ.get("FAL_REGISTRY", ROOT / "tools" / "models.json"))
QUEUE_BASE = os.environ.get("FAL_QUEUE_BASE", "https://queue.fal.run")
POLL_SECONDS = float(os.environ.get("FAL_POLL_SECONDS", "2"))
POLL_TIMEOUT = float(os.environ.get("FAL_POLL_TIMEOUT", "900"))


class FalError(RuntimeError):
    pass


class BudgetError(FalError):
    pass


@dataclass
class CallResult:
    path: str
    model: str
    kind: str
    cost_usd: float
    latency_ms: int
    cached: bool
    cache_key: str

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_key() -> str:
    key = os.environ.get("FAL_KEY", "").strip()
    if key:
        return key
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("FAL_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise FalError("FAL_KEY not set: put it in the environment or in .env at the repo root")


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def cache_key(model: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256(f"{model}|{_canonical(payload)}".encode()).hexdigest()


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, indent=2), encoding="utf-8")
    tmp.replace(path)


def registry() -> dict[str, Any]:
    return _read_json(REGISTRY, {})


def entry(name: str) -> dict[str, Any]:
    models = registry()
    if name not in models:
        raise FalError(f"unknown model slot '{name}'; known: {', '.join(sorted(models))}")
    return models[name]


def estimate_cost(slot: str, seconds: float = 0.0) -> float:
    model = entry(slot)
    per_second = float(model.get("price_usd_per_second", 0) or 0)
    flat = float(model.get("price_usd", 0) or 0)
    return round(flat + per_second * seconds, 4)


def _reserve_until(budget: dict[str, Any]) -> datetime | None:
    lift = budget.get("reserve_lift_local")
    if not lift:
        return None
    hour, minute = (int(part) for part in str(lift).split(":"))
    now = datetime.now()
    return now.replace(hour=hour, minute=minute, second=0, microsecond=0)


def check_budget(estimate: float, pot: str = "harness") -> None:
    budget = _read_json(BUDGET, {})
    if not budget:
        return
    ledger = _read_json(LEDGER, {"spent_usd": 0.0, "by_pot": {}})
    total = float(budget.get("total_usd", 0))
    reserve = float(budget.get("reserve_usd", 0))
    pots: dict[str, float] = budget.get("pots", {})

    lift = _reserve_until(budget)
    if lift is not None and datetime.now() < lift:
        spendable = total - reserve
    else:
        spendable = total

    spent = float(ledger.get("spent_usd", 0.0))
    if spent + estimate > spendable:
        raise BudgetError(
            f"refusing ${estimate:.2f} for pot '{pot}': ${spent:.2f} spent, "
            f"${spendable:.2f} spendable (${reserve:.2f} reserved until "
            f"{budget.get('reserve_lift_local', 'release')})"
        )

    cap = pots.get(pot)
    if cap is not None:
        pot_spent = float(ledger.get("by_pot", {}).get(pot, 0.0))
        if pot_spent + estimate > float(cap):
            raise BudgetError(
                f"refusing ${estimate:.2f}: pot '{pot}' has ${pot_spent:.2f} of ${cap:.2f} used"
            )


def _record(call: CallResult, pot: str, payload: dict[str, Any]) -> None:
    ledger = _read_json(LEDGER, {"spent_usd": 0.0, "by_pot": {}})
    if not call.cached:
        ledger["spent_usd"] = round(float(ledger.get("spent_usd", 0.0)) + call.cost_usd, 4)
        ledger["by_pot"][pot] = round(float(ledger["by_pot"].get(pot, 0.0)) + call.cost_usd, 4)
    ledger["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    _write_json(LEDGER, ledger)

    event = {
        **call.as_dict(),
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
        "event": "fal",
        "pot": pot,
        "payload": payload,
    }
    EVENTS.parent.mkdir(parents=True, exist_ok=True)
    with EVENTS.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event) + "\n")


def _request_json(url: str, payload: dict[str, Any] | None, key: str, method: str = "POST") -> dict[str, Any]:
    data = None if payload is None else _canonical(payload).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", f"Key {key}")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            return json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:800]
        raise FalError(f"{method} {url} -> {exc.code}: {body}") from exc


def _submit(slot_model: str, payload: dict[str, Any], key: str) -> dict[str, Any]:
    submitted = _request_json(f"{QUEUE_BASE}/{slot_model}", payload, key)
    status_url = submitted.get("status_url")
    response_url = submitted.get("response_url")
    if not status_url or not response_url:
        return submitted

    deadline = time.monotonic() + POLL_TIMEOUT
    while time.monotonic() < deadline:
        status = _request_json(status_url, None, key, method="GET")
        state = str(status.get("status", "")).upper()
        if state in {"COMPLETED", "OK", "SUCCESS"}:
            return _request_json(response_url, None, key, method="GET")
        if state in {"FAILED", "ERROR", "CANCELLED"}:
            raise FalError(f"fal job failed: {json.dumps(status)[:600]}")
        time.sleep(POLL_SECONDS)
    raise FalError(f"fal job timed out after {POLL_TIMEOUT:.0f}s")


def _first_url(response: dict[str, Any], kind: str) -> str:
    candidates: list[Any] = []
    if kind == "still":
        candidates = response.get("images") or []
    elif kind == "video":
        candidates = [response.get("video")] if response.get("video") else []
        candidates += response.get("videos") or []
    elif kind == "audio":
        candidates = [response.get("audio")] if response.get("audio") else []
        candidates += response.get("audios") or []
    for item in candidates:
        if isinstance(item, dict) and item.get("url"):
            return str(item["url"])
        if isinstance(item, str) and item.startswith("http"):
            return item
    for value in response.values():
        if isinstance(value, dict) and value.get("url"):
            return str(value["url"])
        if isinstance(value, list) and value and isinstance(value[0], dict) and value[0].get("url"):
            return str(value[0]["url"])
    raise FalError(f"no {kind} url in fal response: {json.dumps(response)[:600]}")


def _download(url: str, out: Path, key: str) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url)
    if url.startswith("https://fal.") or ".fal." in url:
        req.add_header("Authorization", f"Key {key}")
    with urllib.request.urlopen(req, timeout=300) as resp, out.open("wb") as handle:
        while chunk := resp.read(1 << 20):
            handle.write(chunk)


def run(
    slot: str,
    payload: dict[str, Any],
    out: Path,
    *,
    kind: str = "still",
    seconds: float = 0.0,
    pot: str = "harness",
) -> CallResult:
    """Call a fal model slot once. Identical inputs never pay twice."""
    model = str(entry(slot)["model"])
    out = Path(out)
    key_hash = cache_key(model, payload)
    cached_meta = CACHE_DIR / f"{key_hash}.json"

    if cached_meta.exists():
        meta = json.loads(cached_meta.read_text(encoding="utf-8"))
        cached_path = Path(meta["path"])
        if cached_path.exists():
            result = CallResult(
                path=str(cached_path),
                model=model,
                kind=kind,
                cost_usd=0.0,
                latency_ms=0,
                cached=True,
                cache_key=key_hash,
            )
            _record(result, pot, payload)
            return result

    cost = estimate_cost(slot, seconds)
    check_budget(cost, pot)

    key = load_key()
    started = time.monotonic()
    response = _submit(model, payload, key)
    url = _first_url(response, kind)
    _download(url, out, key)
    latency_ms = int((time.monotonic() - started) * 1000)

    _write_json(cached_meta, {"path": str(out), "model": model, "payload": payload, "response": response})
    result = CallResult(
        path=str(out),
        model=model,
        kind=kind,
        cost_usd=cost,
        latency_ms=latency_ms,
        cached=False,
        cache_key=key_hash,
    )
    _record(result, pot, payload)
    return result


def data_uri(path: Path) -> str:
    import base64

    raw = Path(path).read_bytes()
    return "data:image/png;base64," + base64.b64encode(raw).decode()


def still(prompt: str, out: Path, *, slot: str = "still_fast", **params: Any) -> CallResult:
    payload = {"prompt": prompt, **entry(slot).get("params", {}), **params}
    return run(slot, payload, out, kind="still", pot="harness")


def animate(
    prompt: str,
    image: Path,
    out: Path,
    *,
    slot: str = "i2v_draft",
    seconds: float = 3.0,
    end_image: Path | None = None,
    **params: Any,
) -> CallResult:
    payload: dict[str, Any] = {
        "prompt": prompt,
        "image_url": data_uri(image),
        "duration": str(int(round(seconds))),
        **entry(slot).get("params", {}),
        **params,
    }
    if end_image is not None:
        payload["end_image_url"] = data_uri(end_image)
    return run(slot, payload, out, kind="video", seconds=seconds, pot="harness")


def speak(text: str, out: Path, *, slot: str = "tts", **params: Any) -> CallResult:
    payload = {"text": text, **entry(slot).get("params", {}), **params}
    return run(slot, payload, out, kind="audio", pot="harness")


def music(prompt: str, seconds: float, out: Path, *, slot: str = "music", **params: Any) -> CallResult:
    payload = {"prompt": prompt, "seconds_total": int(round(seconds)), **entry(slot).get("params", {}), **params}
    return run(slot, payload, out, kind="audio", pot="harness")