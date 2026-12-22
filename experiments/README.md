# `experiments/` — Diagnostic Runner, Protocol & 72-Trial Replication Dataset

This directory contains everything needed to run diagnostic trials, verify proposed repairs on a live cluster, and reproduce all thesis metrics and charts.

## 1. Execution & Analysis Scripts
- **`diagnostic_client.py`** — unified API client (`deepseek-flash` with thinking enabled) supporting all 3 study variants (`V1: sam_opis`, `V2: reczny`, `V3: mcp`), enforcing the 300 s data-collection limit and logging latency, operation counts, rejections, and token usage.
- **`operator_shell.py`** — interactive Terminal 2 console for manual variant `V2`; routes every operator `kubectl` command through the shared read-only validator (`../mcp/kube_read.py`) and logs history to `operator_history.jsonl`.
- **`run_trial.sh` / `run_batch_auto.sh`** — end-to-end orchestration scripts (scenario teardown & deploy → short-lived RBAC kubeconfig → `diagnostic_client.py` → cleanup) for a single trial or the automated 48-trial batch (`V1` + `V3`).
- **`verify_repairs.py` + `repair_commands.json`** — reproducible live-cluster verification harness that loads the 47 verbatim repair command sets from `repair_commands.json` (extracted from section 3 of `results/<TRIAL_ID>/answer.md`, verified character-for-character at runtime), executes them on a fresh fault instance, checks the objective recovery criteria (`repair_exec_1_0`), and writes `repair_verification.jsonl`.
- **`generate_charts.py`** — generates the 4 vector PDF charts used in Chapter 5 directly from `trials_registry.csv`.

## 2. Frozen Experiment Inputs (Polish — as used in the 72 trials)
- **`prompts/`** — frozen system/variant instructions for `V1` (`v1_wariant1_sam_opis.txt`), `V2` (`v1_wariant2_reczny.txt`), `V3` (`v1_wariant3_mcp.txt`), and the 300 s timeout prompt (`v1_komunikat_po_limicie.txt`).
- **`incidents/`** — frozen user-facing incident reports for scenarios `S01`–`S08` (`s01.txt`–`s08.txt`), shared identically across all three variants.

## 3. Replication Dataset (72 Trials)
- **`trials_registry.csv`** — master table of all 72 trials (`8 scenarios × 3 variants × 3 repeats`) with timings, operation/denial counts, token/cache usage, diagnosis/repair scores (`0–2`), and live repair verification (`1/0`).
- **`repair_verification.jsonl`** — detailed stdout/stderr and health-check logs from live repair verification in `k3d`.
- **`results/<TRIAL_ID>/`** — 72 per-trial folders (`S01-V1-R1` through `S08-V3-R3`), each containing:
  - `transcript.json` — full message history, reasoning trace, tool/command events, and token/timing stats,
  - `answer.md` — final model diagnosis and repair proposal,
  - `operator_history.jsonl` (variant `V2` only) — exact operator commands executed in `operator_shell.py`.

See [EXPERIMENT_PROTOCOL.md](EXPERIMENT_PROTOCOL.md) for step-by-step instructions.
