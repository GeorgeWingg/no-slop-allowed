# Lightbulb Labs fork of Sakana's Agentic Scientist

This directory is a fork of [SakanaAI/AI-Scientist-v3](https://github.com/SakanaAI/AI-Scientist-v3)
(Apache-2.0, see `LICENSE`), taken at commit `f8ae47d324edcb6c0d430552f1c7729748c0d411`.
The first commit that added this directory is the upstream tree (minus `tests/`), so
`git log -- agentic-scientist/` and `git diff 1bea6b6 -- agentic-scientist/` show exactly what we changed.

Sakana built it to run research campaigns and write papers. We are adapting it to make video ads:
the same loop of parallel coding agents that each propose an idea, edit a program, run an evaluator
and share memory, pointed at a different task.

## What we keep

- `agsci investigate`: the investigation loop, parallel workers, shared memory and conclusions.
- The task contract: `task.md`, `evaluate.py` (writes `metrics.json` with `combined_score`, and `correct.json`), `program_0/`.
- The agent runtime (Headless CLI driving Claude Code and other coding agents) and the skills mechanism.
- The run directory layout and event logs.

## What we change

| Area | Change | Status |
|---|---|---|
| macOS support | Script headers use `#!/usr/bin/env bash` (the scripts need bash 4+, macOS ships 3.2) | done |
| macOS support | `src/investigation/evaluate_program.py`: process-tree lookup falls back to `ps` where there is no `/proc` | done |
| macOS support | `scripts/setup_mac.sh` and `../agsci`: build the pinned Headless CLI locally (the `npx git+https` route fails on npm 10), set a non-symlink temp root | done |
| Task | `tasks/ad_template/`: the program agents rewrite is an ad program (`solution(out_dir)` renders `final.mp4`), with a toolkit for frames, type, audio, ffmpeg and fal | first version working |
| Evaluator | `tasks/ad_template/evaluate.py`: gates (duration, 9:16, audible audio, not frozen or black), then a cold viewer and a strict grader score frames from the cut | first version working; judge cannot hear yet |
| Evaluator sandbox | `evaluate_program.py` passes named service credentials (`LIGHTBULB_EVAL_ENV`) and the real home through, because ad evaluators render with fal and call a model judge | done |
| Worker seeding | `../lightbulb/task_builder.py` writes a different creative seed per worker into `task.md` (truth x format x constraint), so parallel workers do not converge | done |
| Front door | `../run.py`: brief -> research -> task dir -> `agsci investigate` -> best cut + `traces.json` | done |
| Prompts and skills | Ideation and execution prompts for ad concepts; skills for fal, audio bank, look bank, formats | planned |
| UI | Our own monitor in place of the run inspector | planned |

## What we do not use

Task drafting gates, ablations, post-hoc analysis, paper writing, literature search, GPU scheduling and the
Docker image. The code is left in place so the fork stays easy to compare with upstream.
