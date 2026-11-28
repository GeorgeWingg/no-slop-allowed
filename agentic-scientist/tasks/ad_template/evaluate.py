"""Evaluator for ad programs (Lightbulb Labs fork of Sakana's Agentic Scientist).

Same contract as Sakana's evaluators: run the candidate program, write metrics.json (with
`combined_score`) and correct.json into --results_dir.

  1. Run   program.solution(out_dir) -> final.mp4, in a child process with a hard timeout.
  2. Gates scripted pass/fail: duration, 9:16, audio present and audible, not frozen, not black.
           A cut that fails a gate is `correct=false` and scores 0.
  3. Judge a cold viewer sees frames from the cut with no brief and says what the ad was for;
           a grader then scores it against the task. combined_score is 0..10.

Claude judges frames against the brand. At the same time Gemini (through the Antigravity CLI, on the
team's Google subscription) watches the mp4 with its sound and scores what frames cannot show: the
music, whether the cut sits on it, and the motion. If Gemini is unavailable those three are left out.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import multiprocessing as mp
import os
import re
import subprocess
import sys
import traceback
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from capture import OutputCapture

# Filled in per brief by run.py. The evaluator keeps its own copy so a program cannot change the target.
TASK = json.loads(r'''__TASK_JSON__''')
BRAND_DIR = Path(r"__BRAND_DIR__")  # the brand pack from research: reference.jpg is the brand's own page and product photos
REFERENCE = BRAND_DIR / "reference.jpg"

PROGRAM_TIMEOUT_SECONDS = 6 * 60
JUDGE_MODEL = os.environ.get("LIGHTBULB_JUDGE_MODEL", "opus")
MIN_S, MAX_S = 8.0, 20.0

CRITERIA = {
    "comprehension": "Did the cold viewer correctly get what the product is and the one thing the ad had to show?",
    "hook": "Does the first second give a reason to stop scrolling?",
    "one_idea": "Is it one clear idea, carried through to an ending that lands?",
    "truth_shown": "Is a real, specific product truth literally visible or audible, and correct?",
    "craft": "Composition, type, rhythm of the cut against the sound. Does it look made on purpose?",
    "shown_not_told": "Does the picture and sound carry the idea, or do captions explain it? Heavy explanatory text = 0.",
    "look": "One committed visual medium, carried through. Fake photoreal objects built from gradients and soft "
            "shading, drawn hands or faces, glossy generated-image sheen = 0.",
    "not_generic": "Would this be mistaken for a template or a typical AI-made ad? 3 = clearly not.",
    "brand_fit": "Put the ad's frames next to the brand reference sheet (the brand's own page and its own product photos). "
                 "Same colours, same feel of type, same kind of composition and restraint? Is the product on screen the real "
                 "photographed product, undistorted? Would a fan of this brand believe the brand made it? A product redrawn "
                 "in code, colours the brand does not use, or anything on the brand's never list = 0.",
    "copy": "Read every word on screen. Each line must be the brand's own line (see the brand's copy below), the product's "
            "name, or sit so close to the brand's own lines that it could be one. Invented taglines, puns, clever one-liners "
            "and anything that sounds written by an AI = 0. No added words beyond the name = 2.",
}
# Scored by Gemini, which watches the mp4 with sound.
HEARD = {
    "music": "Is the music good and right for this brand: a real, well-produced track that a brand like this would choose? "
             "Thin, cheesy, stock-library, mismatched or synthesised beeps = 0.",
    "sync": "Do cuts, moves and on-screen events land on the music's beats and accents, on purpose? Random against the music = 0.",
    "motion": "Does the movement feel real and intentional: a real hand, real physics, a camera that means something? Stiff "
              "2D tilts, the same move repeated, jittery zooms, or a product that warps or melts = 0.",
}
WEIGHT = {"brand_fit": 3, "look": 2, "copy": 2, "music": 2}  # everything else counts once
AGY = os.environ.get("LIGHTBULB_AGY", str(Path(os.environ.get("LIGHTBULB_HOME") or Path.home()) / ".local" / "bin" / "agy"))

COLD_SYSTEM = ("You are a person scrolling a phone feed who just saw a short vertical ad. You get a sheet of frames "
               "from it in time order with timestamps, and a summary of its sound. You know nothing else about it. "
               "Answer only from what the frames and sound show. If something is unclear, say so. Output only JSON.")

GRADE_SYSTEM = ("You grade a short vertical ad strictly, as someone who is bored by ads. You see frames in time order, "
                "a summary of the sound, what a cold viewer took away, and what the ad had to get across. "
                "Score each criterion 0 to 3 (0 = fails, 1 = weak, 2 = solid, 3 = excellent; 3 is rare). "
                "Name the single biggest problem concretely enough that an editor could fix it. Output only JSON.")


# ---------- run the program ----------

def _worker(program_path: str, out_dir: str, queue) -> None:
    try:
        program_path = os.path.abspath(program_path)
        program_dir = os.path.dirname(program_path)
        sys.path.insert(0, program_dir)
        os.chdir(program_dir)
        spec = importlib.util.spec_from_file_location("program_module", program_path)
        module = importlib.util.module_from_spec(spec)
        sys.modules["program_module"] = module
        spec.loader.exec_module(module)
        queue.put({"ok": True, "video": str(module.solution(out_dir))})
    except Exception as exc:
        queue.put({"ok": False, "error": str(exc), "traceback": traceback.format_exc()})


def run_program(program_path: str, out_dir: str) -> str:
    ctx = mp.get_context("spawn")
    queue = ctx.Queue(maxsize=1)
    proc = ctx.Process(target=_worker, args=(os.path.abspath(program_path), out_dir, queue))
    proc.start()
    proc.join(PROGRAM_TIMEOUT_SECONDS)
    if proc.is_alive():
        proc.terminate()
        proc.join(5)
        raise TimeoutError(f"program did not finish in {PROGRAM_TIMEOUT_SECONDS}s")
    payload = queue.get(timeout=5)
    if not payload["ok"]:
        raise RuntimeError(f"program failed: {payload['error']}\n{payload.get('traceback', '')}")
    return payload["video"]


# ---------- gates ----------

def probe(video: str) -> dict:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", video],
                         capture_output=True, text=True, check=True).stdout
    info = json.loads(out)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    return {"duration": float(info["format"]["duration"]), "width": v and int(v["width"]),
            "height": v and int(v["height"]), "has_audio": a is not None}


def sample_frames(video: str, duration: float, n: int, work: Path) -> list[tuple[float, Image.Image]]:
    frames = []
    for i in range(n):
        t = 0.15 if i == 0 else duration * i / (n - 1) - (0.15 if i == n - 1 else 0)
        path = work / f"frame_{i:02d}.jpg"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", video, "-frames:v", "1",
                        "-q:v", "3", str(path)], check=True)
        frames.append((t, Image.open(path).convert("RGB")))
    return frames


def audio_summary(video: str, work: Path) -> dict:
    wav = work / "audio.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", video, "-vn", "-ac", "1", "-ar", "22050", str(wav)], check=True)
    with wave.open(str(wav)) as f:
        x = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        sr = f.getframerate()
    if len(x) == 0:
        return {"rms_db": -120.0, "onsets_s": [], "loud_from_s": None}
    rms = float(np.sqrt(np.mean(x ** 2)) + 1e-9)
    hop = sr // 50
    env = np.array([np.sqrt(np.mean(x[i:i + hop] ** 2)) for i in range(0, len(x) - hop, hop)])
    rise = np.diff(env, prepend=env[:1])
    thresh = max(0.02, float(rise.std() * 2.5))
    onsets, last = [], -1.0
    for i in np.where(rise > thresh)[0]:
        t = i * hop / sr
        if t - last > 0.12:
            onsets.append(round(float(t), 2))
            last = t
    return {"rms_db": round(20 * np.log10(rms), 1), "onsets_s": onsets[:60],
            "silent_stretches_s": _silences(env, hop / sr)}


def _silences(env: np.ndarray, step: float) -> list[list[float]]:
    quiet = env < 0.004
    out, start = [], None
    for i, q in enumerate(quiet):
        if q and start is None:
            start = i
        if not q and start is not None:
            if (i - start) * step >= 1.0:
                out.append([round(start * step, 1), round(i * step, 1)])
            start = None
    if start is not None and (len(quiet) - start) * step >= 1.0:
        out.append([round(start * step, 1), round(len(quiet) * step, 1)])
    return out


def gates(info: dict, frames: list, audio: dict) -> list[str]:
    fails = []
    if not (MIN_S <= info["duration"] <= MAX_S):
        fails.append(f"duration {info['duration']:.1f}s is outside {MIN_S:.0f}-{MAX_S:.0f}s")
    if not info["width"] or abs(info["width"] / info["height"] - 9 / 16) > 0.02:
        fails.append(f"frame is {info['width']}x{info['height']}, not 9:16")
    if not info["has_audio"]:
        fails.append("no audio track")
    elif audio["rms_db"] < -55:
        fails.append(f"audio is effectively silent ({audio['rms_db']} dB)")
    small = [np.asarray(f.resize((54, 96)), dtype=np.float32) for _, f in frames]
    if max(float(s.mean()) for s in small) < 12:
        fails.append("the picture is black throughout")
    if max(float(np.abs(a - b).mean()) for a, b in zip(small, small[1:])) < 1.0:
        fails.append("the picture never changes (frozen)")
    return fails


# ---------- judge ----------

def contact_sheet(frames: list, path: Path) -> Path:
    cols, tw, th = 4, 405, 720
    rows = (len(frames) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * (th + 44)), (24, 24, 24))
    draw = ImageDraw.Draw(sheet)
    try:
        label = ImageFont.truetype("/System/Library/Fonts/Menlo.ttc", 28)
    except OSError:
        label = ImageFont.load_default(28)
    for i, (t, frame) in enumerate(frames):
        x, y = (i % cols) * tw, (i // cols) * (th + 44)
        sheet.paste(frame.resize((tw, th)), (x, y + 44))
        draw.text((x + 10, y + 6), f"{t:4.1f}s", font=label, fill=(255, 255, 255))
    sheet.save(path, quality=88)
    return path


def ask(system: str, prompt: str, sheet: Path, reference: Path | None = None) -> dict:
    cmd = ["claude", "-p", "--model", JUDGE_MODEL, "--tools", "Read", "--allowedTools", "Read", "--add-dir", str(sheet.parent),
           "--strict-mcp-config", "--setting-sources", "", "--system-prompt", system, "--output-format", "json",
           "--no-session-persistence", "--dangerously-skip-permissions"]
    look_at = f"First read the image at {sheet}."
    if reference is not None:
        cmd += ["--add-dir", str(reference.parent)]
        look_at = (f"First read two images. The ad's frames: {sheet}. The brand reference sheet (the brand's own page and "
                   f"its own product photos, NOT part of the ad): {reference}.")
    env = dict(os.environ)
    if env.get("LIGHTBULB_HOME"):  # Sakana's evaluator sandbox swaps HOME; the judge CLI needs the real one
        env["HOME"] = env["LIGHTBULB_HOME"]
    last = ""
    for _ in range(2):
        proc = subprocess.run(cmd, input=f"{look_at}\n\n{prompt}", capture_output=True,
                              text=True, timeout=180, cwd=str(sheet.parent), env=env)
        try:
            text = json.loads(proc.stdout).get("result") or ""
            last = text
            fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
            text = fenced.group(1) if fenced else text
            return json.loads(text[text.find("{"): text.rfind("}") + 1])
        except (json.JSONDecodeError, ValueError):
            last = last or (proc.stdout or proc.stderr)[:300]
    raise RuntimeError(f"judge gave no usable verdict: {last[:300]!r}")


def watch(video: str, work: Path) -> dict | None:
    """Gemini watches and hears the cut. Returns scores for HEARD, or None if Gemini is not available."""
    if os.environ.get("LIGHTBULB_NO_GEMINI") or not os.path.exists(AGY):
        return None
    room = work / "watch"
    room.mkdir(exist_ok=True)
    clip = room / "ad.mp4"
    if not clip.exists():
        os.link(video, clip) if os.stat(video).st_dev == os.stat(room).st_dev else __import__("shutil").copy(video, clip)
    crit = "\n".join(f"- {k}: {v}" for k, v in HEARD.items())
    prompt = (f"Do not run any commands or tools except opening the file. Open ad.mp4 in this folder and watch it, WITH its sound, "
              f"as a bored viewer who has seen too many ads. It is an ad for {TASK.get('product')}. The brand's look: "
              f"{TASK.get('style', {}).get('one_line', '')}\n\nScore each criterion 0 to 3 (3 is rare):\n{crit}\n\n"
              'End with only this JSON: {"heard_audio": true|false, "scores": {"music": 0-3, "sync": 0-3, "motion": 0-3}, '
              '"reasons": {"music": "", "sync": "", "motion": ""}, "music_is": "genre, tempo, mood in a few words", '
              '"moments": [{"t": <seconds>, "good": true|false, "note": "what you saw or heard at exactly this second"}]}')
    env = dict(os.environ)
    if env.get("LIGHTBULB_HOME"):
        env["HOME"] = env["LIGHTBULB_HOME"]
    try:
        proc = subprocess.run([AGY, "-p", prompt, "--dangerously-skip-permissions"], capture_output=True, text=True,
                              timeout=150, cwd=str(room), env=env, stdin=subprocess.DEVNULL)
        text = proc.stdout
        fenced = re.findall(r"```(?:json)?\s*(\{.+?\})\s*```", text, re.S)
        blob = fenced[-1] if fenced else text[text.rfind('{"heard_audio"'): text.rfind("}") + 1]
        out = json.loads(blob)
        out["scores"] = {k: max(0, min(3, int(out.get("scores", {}).get(k, 0)))) for k in HEARD}
        return out
    except Exception as exc:
        print(f"[judge] Gemini did not answer: {type(exc).__name__}: {exc}"[:300])
        return None


def judge(sheet: Path, info: dict, audio: dict, heard: dict | None = None) -> dict:
    sound = (f"SOUND (you cannot hear it; this is measured): overall level {audio['rms_db']} dB, "
             f"{len(audio['onsets_s'])} distinct hits at seconds {audio['onsets_s']}, "
             f"silent stretches {audio.get('silent_stretches_s') or 'none'}.")
    cold = ask(COLD_SYSTEM, f"The ad is {info['duration']:.1f} seconds long. {sound}\n\nReturn JSON:\n"
               '{"what_is_it_for": "the product or brand as best you can tell", "what_happened": "one sentence", '
               '"one_thing_remembered": "the single image or moment that stays", '
               '"scroll_away_at": "the second you would scroll away, and why; or \\"stayed\\""}', sheet)
    reference = REFERENCE if REFERENCE.exists() else None
    criteria = {k: v for k, v in CRITERIA.items() if k != "brand_fit" or reference}
    crit = "\n".join(f"- {k}: {v}" for k, v in criteria.items())
    style = TASK.get("style", {})
    brand = (f"THE BRAND\nThe look: {style.get('one_line', '')}\n"
             f"Its colours: {json.dumps([p.get('hex') for p in style.get('palette', [])])}\n"
             f"It never: {json.dumps(style.get('never', []), ensure_ascii=False)}\n"
             f"The brand's own copy, word for word: {json.dumps(TASK.get('copy_bank', []), ensure_ascii=False)}\n"
             f"Music used must be a real track from the team's bank, not synthesised beeps.\n"
             f"How its own ads are built: {json.dumps(TASK.get('ad_grammar', []), ensure_ascii=False)}\n\n") if style else ""
    grade = ask(GRADE_SYSTEM,
                f"The ad is {info['duration']:.1f} seconds long. {sound}\n\n"
                f"WHAT IT HAD TO GET ACROSS\nProduct: {TASK.get('product')}\nMust see: {TASK.get('must_see')}\n"
                f"Product truths: {json.dumps([t.get('truth') for t in TASK.get('truths', [])], ensure_ascii=False)}\n"
                f"Must avoid: {json.dumps(TASK.get('avoid', []), ensure_ascii=False)}\n\n{brand}"
                f"WHAT A COLD VIEWER TOOK AWAY\n{json.dumps(cold, ensure_ascii=False)}\n\nCRITERIA\n{crit}\n\n"
                'Return JSON: {"scores": {"<criterion>": 0-3, ...}, "reasons": {"<criterion>": "one sentence", ...}, '
                '"biggest_problem": "...", "best_thing": "...", '
                '"moments": [{"t": <seconds, from the frame timestamps>, "good": true|false, "note": "what works or fails '
                'at exactly this moment, concrete enough to fix"}, ...3 to 6 moments, in time order]}', sheet, reference)
    scores = {k: max(0, min(3, int(grade.get("scores", {}).get(k, 0)))) for k in criteria}
    reasons = dict(grade.get("reasons", {}))
    heard = heard.result() if hasattr(heard, "result") else heard   # Gemini has been listening meanwhile
    if heard:
        scores.update(heard["scores"])
        reasons.update({k: f"(Gemini, with sound) {v}" for k, v in (heard.get("reasons") or {}).items() if k in HEARD})
        criteria = {**criteria, **HEARD}
    total = sum(scores[k] * WEIGHT.get(k, 1) for k in criteria)
    moments = []
    for m in (grade.get("moments") or []) + [dict(m, note=f"(heard) {m.get('note', '')}") for m in ((heard or {}).get("moments") or [])
                                              if isinstance(m, dict)]:  # feedback pinned to points in the cut, so it can be shown on the video
        try:
            t = float(m.get("t"))
        except (TypeError, ValueError, AttributeError):
            continue
        if 0 <= t <= info["duration"] + 0.5 and str(m.get("note", "")).strip():
            moments.append({"t": round(t, 2), "good": bool(m.get("good")), "note": str(m["note"]).strip()[:400]})
    return {"cold_viewer": cold, "scores": scores, "reasons": reasons, "moments": sorted(moments, key=lambda m: m["t"]),
            "gemini": {"heard_audio": heard.get("heard_audio"), "music_is": heard.get("music_is")} if heard else None,
            "biggest_problem": grade.get("biggest_problem", ""), "best_thing": grade.get("best_thing", ""),
            "reference": str(reference) if reference else None,
            "score": round(total / (3 * sum(WEIGHT.get(k, 1) for k in criteria)) * 10, 2)}


# ---------- main ----------

def main(program_path: str, results_dir: str, verbose: bool = True) -> None:
    os.makedirs(results_dir, exist_ok=True)
    work = Path(results_dir).resolve()
    metrics: dict = {"combined_score": 0.0}
    correct, message = False, None
    with OutputCapture(results_dir, tee=verbose):
        try:
            print("[1/4] Rendering the ad program...")
            video = run_program(program_path, str(work / "render"))
            if not os.path.exists(video):
                raise RuntimeError(f"program returned {video} but the file does not exist")
            print(f"[2/4] Gates on {video}...")
            info = probe(video)
            frames = sample_frames(video, info["duration"], 8, work)
            audio = audio_summary(video, work) if info["has_audio"] else {"rms_db": -120.0, "onsets_s": []}
            fails = gates(info, frames, audio)
            code = "\n".join(f.read_text(errors="ignore") for f in Path(program_path).resolve().parent.glob("*.py")
                              if f.name != "toolkit.py")
            if TASK.get("music_picks") and "music(" not in code:
                fails.append("no real track: the music must come from the team's bank through tk.music(), not be synthesised")
            metrics["public"] = {"video": video, "probe": info, "audio": audio, "gate_failures": fails}
            if fails:
                message = "Gate failures: " + "; ".join(fails)
                print(f"[2/4] FAILED: {message}")
            else:
                print("[3/4] Judging...")
                sheet = contact_sheet(frames, work / "contact_sheet.jpg")
                from concurrent.futures import ThreadPoolExecutor
                with ThreadPoolExecutor(1) as pool:
                    heard = pool.submit(watch, video, work)   # Gemini listens while Claude looks
                    verdict = judge(sheet, info, audio, heard)
                metrics["combined_score"] = verdict["score"]
                metrics["public"].update(judge=verdict, contact_sheet=str(sheet))
                correct, message = True, f"passed gates; judge score {verdict['score']}/10"
                print(f"[3/4] Judge: {json.dumps(verdict, indent=1, ensure_ascii=False)}")
        except Exception as exc:
            message = f"Evaluation error: {exc}"
            print(f"[ERROR] {message}\n{traceback.format_exc()}", file=sys.stderr)
            metrics = {"combined_score": 0.0, "error": message}
        print("[4/4] Writing metrics.json and correct.json")
        with open(os.path.join(results_dir, "metrics.json"), "w") as f:
            json.dump(metrics, f, indent=2, ensure_ascii=False)
        with open(os.path.join(results_dir, "correct.json"), "w") as f:
            json.dump({"correct": correct, "message": message}, f, indent=2)
        print(f"combined_score: {metrics['combined_score']}  correct: {correct}  {message}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ad evaluator (saves metrics.json + correct.json)")
    parser.add_argument("--program_path", type=str, default="program_0/src/program.py")
    parser.add_argument("--results_dir", type=str, default="results")
    args = parser.parse_args()
    main(args.program_path, args.results_dir)
