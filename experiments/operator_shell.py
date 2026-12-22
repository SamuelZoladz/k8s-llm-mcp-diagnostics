#!/usr/bin/env python3
"""Operator shell (Terminal 2) for the manual variant: read-only validation, execution, and history logging."""
import datetime as dt
import json
import os
import readline  # noqa: F401 - enables line editing and history in terminal
import shlex
import sys
import termios
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(os.environ.get("LAB_ROOT", BASE_DIR.parent)).resolve()
MCP_DIR = REPO_ROOT / "mcp"
RESULTS_DIR = Path(os.environ.get("RESULTS_DIR", BASE_DIR / "results"))
ACTIVE_TRIAL_FILE = Path(os.environ.get("ACTIVE_TRIAL_FILE", "/tmp/thesis-active-trial.json"))

sys.path.insert(0, str(MCP_DIR))
import kube_read  # noqa: E402


def load_active_trial() -> dict:
    if not ACTIVE_TRIAL_FILE.is_file():
        raise SystemExit(
            "No active manual trial found. Start Terminal 1 first:\n"
            "  ./experiments/run_trial.sh <1-8> reczny <1-3>"
        )
    return json.loads(ACTIVE_TRIAL_FILE.read_text(encoding="utf-8"))


def format_for_chat(raw_cmd: str, result: dict) -> str:
    status = result.get("status", "unknown")
    if status == "denied":
        return (
            f"Command denied (disallowed in read-only mode): `{raw_cmd}`\n"
            f"Reason: {result.get('stderr', '').strip()}"
        )
    parts = [f"Command: `{raw_cmd}`", f"Status: {status} (exit_code={result.get('exit_code')})"]
    trunc = result.get("truncated") or {}
    if trunc.get("stdout") or trunc.get("stderr"):
        parts.append("[NOTE: output truncated to 24,000 bytes]")
    stdout = (result.get("stdout") or "").rstrip()
    stderr = (result.get("stderr") or "").rstrip()
    if stdout:
        parts.append(f"STDOUT:\n```\n{stdout}\n```")
    if stderr:
        parts.append(f"STDERR:\n```\n{stderr}\n```")
    if not stdout and not stderr:
        parts.append("(no output)")
    return "\n".join(parts)


def main() -> None:
    meta = load_active_trial()
    scenario = int(meta["scenario"])
    trial_id = meta["trial_id"]
    kubeconfig = Path(meta["kubeconfig"])
    out_dir = RESULTS_DIR / trial_id
    out_dir.mkdir(parents=True, exist_ok=True)
    history_path = out_dir / "operator_history.jsonl"

    namespaces = [f"thesis-lab-{scenario}"]
    if scenario in {4, 5, 8}:
        namespaces.append(f"thesis-lab-{scenario}-peer")

    print(f"=== OPERATOR SHELL: {trial_id} (scenario {scenario}) ===")
    print(f"Allowed namespaces: {', '.join(namespaces)}")
    print(f"History log: {history_path}")
    print("Paste kubectl commands from Terminal 1 (exits automatically when the trial ends).\n")

    saved_tty = termios.tcgetattr(sys.stdin.fileno()) if sys.stdin.isatty() else None
    stop_event = threading.Event()

    def watch_trial_end() -> None:
        while not stop_event.is_set():
            time.sleep(0.5)
            if not ACTIVE_TRIAL_FILE.is_file():
                if saved_tty is not None:
                    try:
                        termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, saved_tty)
                    except termios.error:
                        pass
                print(f"\n[Trial {trial_id} finished — closing operator shell]")
                os._exit(0)

    threading.Thread(target=watch_trial_end, daemon=True).start()

    seq = 0
    try:
        while True:
            try:
                raw = input(f"k8s({trial_id}) > ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nOperator session ended.")
                break
            if not raw:
                continue
            if raw.lower() in {"exit", "quit", "/exit"}:
                break

            seq += 1
            cleaned = raw.strip("`").strip()
            parsed_args = None
            try:
                parts = shlex.split(cleaned)
            except ValueError as exc:
                result = {"status": "denied", "exit_code": None, "stdout": "", "stderr": f"Command syntax error: {exc}"}
            else:
                if parts and parts[0] == "kubectl":
                    parts = parts[1:]
                parsed_args = parts
                result = kube_read.read_kubernetes(parts, kubeconfig, namespaces, scenario == 7)

            record = {
                "seq": seq,
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "raw_input": raw,
                "parsed_args": parsed_args,
                "status": result.get("status"),
                "exit_code": result.get("exit_code"),
                "truncated": result.get("truncated"),
                "stdout_len": len(result.get("stdout") or ""),
                "stderr": result.get("stderr") or "",
            }
            with history_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

            chat_block = format_for_chat(cleaned, result)
            print(f"\n{chat_block}\n")
    finally:
        stop_event.set()


if __name__ == "__main__":
    main()
