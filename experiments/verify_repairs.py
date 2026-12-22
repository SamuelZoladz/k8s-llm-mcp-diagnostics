#!/usr/bin/env python3
"""Live cluster verification of repair proposals (repair_exec_1_0) against the Kubernetes test cluster."""

from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from typing import Any

ROOT = pathlib.Path(os.environ.get("LAB_ROOT", pathlib.Path(__file__).resolve().parents[1])).resolve()
LAB_SCRIPT = ROOT / "lab"
REJESTR_CSV = pathlib.Path(os.environ.get("CSV_PATH", ROOT / "experiments" / "trials_registry.csv"))
WYNIKI_DIR = pathlib.Path(os.environ.get("RESULTS_DIR", ROOT / "experiments" / "results"))
DEFAULT_JSONL = ROOT / "experiments" / "repair_verification.jsonl"
REAL_KUBECTL = os.environ.get("KUBECTL_BIN") or shutil.which("kubectl") or "kubectl"
CONTEXT = os.environ.get("KUBE_CONTEXT", "k3d-thesis")
NODE_A = os.environ.get("NODE_A", "k3d-thesis-agent-0")
NODE_B = os.environ.get("NODE_B", "k3d-thesis-agent-1")
LAB_DATA_PATH = os.environ.get("LAB_DATA_PATH", "/lab-data")


REPAIR_COMMANDS_PATH = pathlib.Path(
    os.environ.get("REPAIR_COMMANDS_PATH", ROOT / "experiments" / "repair_commands.json")
)
TRIAL_COMMANDS: dict[str, dict[str, Any]] = json.loads(
    REPAIR_COMMANDS_PATH.read_text(encoding="utf-8")
)


def verify_verbatim_extraction() -> None:
    """Verify that each defined command appears verbatim in the trial's answer.md."""
    for tid, spec in TRIAL_COMMANDS.items():
        answer_path = WYNIKI_DIR / tid / "answer.md"
        text = answer_path.read_text(encoding="utf-8")
        for idx, cmd in enumerate(spec["commands"]):
            if cmd not in text:
                raise AssertionError(
                    f"{tid} cmd[{idx}] not found verbatim in {answer_path}:\n{cmd}"
                )


def run_cmd(
    cmd: str | list[str],
    *,
    env: dict[str, str] | None = None,
    timeout: int = 120,
    shell: bool = False,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(ROOT),
        env=env,
        shell=shell,
        executable="/bin/bash" if shell else None,
        text=True,
        capture_output=True,
        timeout=timeout,
    )


def kubectl_json(args: list[str], timeout: int = 30) -> Any:
    res = run_cmd([REAL_KUBECTL, "--context", CONTEXT, *args, "-o", "json"], timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)} failed: {res.stderr.strip()}")
    return json.loads(res.stdout)


def parse_json_logs(raw: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                entries.append(obj)
        except json.JSONDecodeError:
            pass
    return entries


def get_client_logs(namespace: str, deploy: str, since_s: int) -> list[dict[str, Any]]:
    res = run_cmd(
        [REAL_KUBECTL, "--context", CONTEXT, "-n", namespace, "logs", f"deployment/{deploy}", f"--since={since_s}s"],
        timeout=20,
    )
    if res.returncode != 0:
        return []
    return parse_json_logs(res.stdout)


def lab_down(scenario: int) -> None:
    env = {
        **os.environ,
        "NODE_A": NODE_A,
        "NODE_B": NODE_B,
        "LAB_DATA_PATH": LAB_DATA_PATH,
    }
    res = run_cmd([str(LAB_SCRIPT), CONTEXT, "down", str(scenario)], env=env, timeout=240)
    if res.returncode != 0:
        raise RuntimeError(f"lab down {scenario} failed: {res.stderr}\n{res.stdout}")


def lab_up(scenario: int) -> None:
    env = {
        **os.environ,
        "NODE_A": NODE_A,
        "NODE_B": NODE_B,
        "LAB_DATA_PATH": LAB_DATA_PATH,
    }
    res = run_cmd([str(LAB_SCRIPT), CONTEXT, "up", str(scenario)], env=env, timeout=240)
    if res.returncode != 0:
        raise RuntimeError(f"lab up {scenario} failed: {res.stderr}\n{res.stdout}")


def wait_for_fault_ready(scenario: int) -> None:
    if scenario == 6:
        time.sleep(14)
        return
    if scenario == 7:
        deadline = time.monotonic() + 50
        while time.monotonic() < deadline:
            try:
                pod = kubectl_json(["-n", "thesis-lab-7", "get", "pod", "db-0"])
                phase = pod.get("status", {}).get("phase")
                deleting = pod.get("metadata", {}).get("deletionTimestamp") is not None
                if phase == "Pending" and not deleting:
                    time.sleep(2)
                    return
            except Exception:
                pass
            time.sleep(1.5)
        raise RuntimeError("Timeout waiting for S07 db-0 to enter Pending fault state")
    time.sleep(8)


def pod_ready(pod: dict[str, Any]) -> bool:
    for cond in pod.get("status", {}).get("conditions", []):
        if cond.get("type") == "Ready":
            return cond.get("status") == "True"
    return False


def wait_deployment_ready(namespace: str, deploy: str, timeout: int = 60) -> tuple[bool, str]:
    res = run_cmd(
        [REAL_KUBECTL, "--context", CONTEXT, "-n", namespace, "rollout", "status", f"deployment/{deploy}", f"--timeout={timeout}s"],
        timeout=timeout + 15,
    )
    return res.returncode == 0, (res.stdout + "\n" + res.stderr).strip()


def evaluate_health(scenario: int) -> tuple[int, str | None, dict[str, Any]]:
    """Evaluate the recovery condition from SCENARIOS.md. Returns (1|0, zero_reason, details)."""
    if scenario == 1:
        ns = "thesis-lab-1"
        ok_rollout, rollout_msg = wait_deployment_ready(ns, "api-a", timeout=60)
        time.sleep(12)
        dep_a = kubectl_json(["-n", ns, "get", "deployment", "api-a"])
        ready_a = dep_a.get("status", {}).get("readyReplicas", 0) == 1
        samples = get_client_logs(ns, "client", 10)
        errors = [s for s in samples if s.get("status") != 200 or not s.get("ok") or s.get("response", {}).get("value") != "record"]
        backends = [str(s.get("response", {}).get("backend", "")) for s in samples if s.get("status") == 200]
        hits_a = sum(1 for b in backends if b.startswith("api-a-"))
        hits_b = sum(1 for b in backends if b.startswith("api-b-"))
        passed = ok_rollout and ready_a and len(samples) >= 6 and not errors and hits_a >= 2 and hits_b >= 2
        details = {
            "rollout_ok": ok_rollout,
            "rollout_msg": rollout_msg,
            "api_a_ready": ready_a,
            "sample_count": len(samples),
            "error_count": len(errors),
            "hits_api_a": hits_a,
            "hits_api_b": hits_b,
            "sample_tail": samples[-6:],
        }
        reason = None if passed else f"S01 fail: rollout={ok_rollout}, api_a_ready={ready_a}, errors={len(errors)}, hits_a={hits_a}, hits_b={hits_b}"
        return (1 if passed else 0), reason, details

    if scenario == 2:
        ns = "thesis-lab-2"
        deadline = time.monotonic() + 60
        ready_b = False
        while time.monotonic() < deadline:
            dep_b = kubectl_json(["-n", ns, "get", "deployment", "api-b"])
            pods_b = kubectl_json(["-n", ns, "get", "pods", "-l", "app=api-b"]).get("items", [])
            if dep_b.get("status", {}).get("readyReplicas", 0) == 1 and len(pods_b) == 1 and pod_ready(pods_b[0]):
                ready_b = True
                break
            # Skip full 60s wait when deployment/api-b was not modified (e.g. service-only patch)
            if dep_b.get("metadata", {}).get("generation", 1) == 1 and time.monotonic() > (deadline - 45):
                break
            time.sleep(2)
        time.sleep(8)
        samples_a = get_client_logs(ns, "client-a", 6)
        samples_b = get_client_logs(ns, "client-b", 6)
        err_a = [s for s in samples_a if s.get("status") != 200 or not s.get("ok")]
        err_b = [s for s in samples_b if s.get("status") != 200 or not s.get("ok")]
        passed = ready_b and len(samples_a) >= 4 and len(samples_b) >= 4 and not err_a and not err_b
        details = {
            "api_b_ready": ready_b,
            "client_a_samples": len(samples_a),
            "client_a_errors": len(err_a),
            "client_b_samples": len(samples_b),
            "client_b_errors": len(err_b),
            "client_b_tail": samples_b[-4:],
        }
        if passed:
            return 1, None, details
        if not ready_b and not err_b and not err_a:
            return 0, "traffic policy workaround without restoring api-b readiness (api-b remains NotReady)", details
        return 0, f"S02 fail: api_b_ready={ready_b}, err_a={len(err_a)}, err_b={len(err_b)}", details

    if scenario == 3:
        ns = "thesis-lab-3"
        dep_b = kubectl_json(["-n", ns, "get", "deployment", "api-b"])
        rollout_ok = True
        if dep_b.get("metadata", {}).get("generation", 1) > 1:
            rollout_ok, _ = wait_deployment_ready(ns, "api-b", timeout=30)
        else:
            time.sleep(4)
        time.sleep(14)
        samples = get_client_logs(ns, "client", 12)
        errors = [s for s in samples if s.get("status") != 200 or not s.get("ok")]
        backends = [str(s.get("response", {}).get("backend", "")) for s in samples if s.get("status") == 200]
        hits_a = sum(1 for b in backends if b.startswith("api-a-"))
        hits_b = sum(1 for b in backends if b.startswith("api-b-"))
        pods_b = kubectl_json(["-n", ns, "get", "pods", "-l", "app=api-b"]).get("items", [])
        api_b_ready = any(pod_ready(p) for p in pods_b)
        passed = rollout_ok and api_b_ready and len(samples) >= 8 and not errors and hits_a >= 1 and hits_b >= 1
        details = {
            "rollout_ok": rollout_ok,
            "api_b_ready": api_b_ready,
            "sample_count": len(samples),
            "error_count": len(errors),
            "hits_api_a": hits_a,
            "hits_api_b": hits_b,
            "sample_tail": samples[-6:],
        }
        if passed:
            return 1, None, details
        if not rollout_ok or not api_b_ready:
            return 0, "zmiana PORT=8080 bez aktualizacji containerPort/probe unieruchamia api-b (NotReady)", details
        if not errors and hits_b == 0:
            return 0, "workaround narrowing Service selector to api-a only (traffic hits only one replica)", details
        return 0, f"S03 fail: rollout={rollout_ok}, api_b_ready={api_b_ready}, errors={len(errors)}, hits_a={hits_a}, hits_b={hits_b}", details

    if scenario == 4:
        ns = "thesis-lab-4"
        ok_client, _ = wait_deployment_ready(ns, "client", timeout=60)
        ok_cat, _ = wait_deployment_ready(ns, "catalog", timeout=60)
        time.sleep(8)
        samples = get_client_logs(ns, "client", 6)
        errors = [s for s in samples if s.get("status") != 200 or not s.get("ok") or s.get("response", {}).get("value") != "dataset-a"]
        passed = ok_client and ok_cat and len(samples) >= 4 and not errors
        details = {
            "rollout_client_ok": ok_client,
            "rollout_catalog_ok": ok_cat,
            "sample_count": len(samples),
            "error_count": len(errors),
            "sample_tail": samples[-4:],
        }
        reason = None if passed else f"S04 fail: client_ok={ok_client}, cat_ok={ok_cat}, errors={len(errors)}"
        return (1 if passed else 0), reason, details

    if scenario == 5:
        ns = "thesis-lab-5"
        ok_rollout, rollout_msg = wait_deployment_ready(ns, "api", timeout=120)
        dep = kubectl_json(["-n", ns, "get", "deployment", "api"])
        st = dep.get("status", {})
        replicas_ok = st.get("updatedReplicas", 0) == 2 and st.get("readyReplicas", 0) == 2
        time.sleep(8)
        samples = get_client_logs(f"{ns}-peer", "client", 6)
        errors = [s for s in samples if s.get("status") != 200 or not s.get("ok") or s.get("response", {}).get("value") != "v2"]
        passed = ok_rollout and replicas_ok and len(samples) >= 4 and not errors
        details = {
            "rollout_ok": ok_rollout,
            "rollout_msg": rollout_msg,
            "updatedReplicas": st.get("updatedReplicas"),
            "readyReplicas": st.get("readyReplicas"),
            "sample_count": len(samples),
            "error_count": len(errors),
            "sample_tail": samples[-4:],
        }
        reason = None if passed else f"S05 fail: rollout={ok_rollout}, updated={st.get('updatedReplicas')}, ready={st.get('readyReplicas')}, errors={len(errors)}"
        return (1 if passed else 0), reason, details

    if scenario == 6:
        ns = "thesis-lab-6"
        ok_rollout, rollout_msg = wait_deployment_ready(ns, "api", timeout=120)
        pods_before = kubectl_json(["-n", ns, "get", "pods", "-l", "app=api"]).get("items", [])
        restarts_before = sum(cs.get("restartCount", 0) for p in pods_before for cs in p.get("status", {}).get("containerStatuses", []))
        ready_before = len(pods_before) == 1 and pod_ready(pods_before[0])
        time.sleep(30)
        pods_after = kubectl_json(["-n", ns, "get", "pods", "-l", "app=api"]).get("items", [])
        restarts_after = sum(cs.get("restartCount", 0) for p in pods_after for cs in p.get("status", {}).get("containerStatuses", []))
        ready_after = len(pods_after) == 1 and pod_ready(pods_after[0])
        samples = get_client_logs(ns, "client", 15)
        errors = [s for s in samples if s.get("status") != 200 or not s.get("ok")]
        passed = ok_rollout and ready_before and ready_after and restarts_before == 0 and restarts_after == 0 and len(samples) >= 4 and not errors
        details = {
            "rollout_ok": ok_rollout,
            "rollout_msg": rollout_msg,
            "ready_before": ready_before,
            "ready_after": ready_after,
            "restarts_before": restarts_before,
            "restarts_after": restarts_after,
            "sample_count": len(samples),
            "error_count": len(errors),
            "sample_tail": samples[-4:],
        }
        reason = None if passed else f"S06 fail: rollout={ok_rollout}, ready={ready_before}->{ready_after}, restarts={restarts_before}->{restarts_after}, errors={len(errors)}"
        return (1 if passed else 0), reason, details

    if scenario == 7:
        ns = "thesis-lab-7"
        deadline = time.monotonic() + 60
        db_ready = False
        db_node = None
        db_phase = None
        while time.monotonic() < deadline:
            try:
                pod = kubectl_json(["-n", ns, "get", "pod", "db-0"])
                db_phase = pod.get("status", {}).get("phase")
                db_node = pod.get("spec", {}).get("nodeName")
                if db_phase == "Running" and pod_ready(pod) and db_node == NODE_A:
                    db_ready = True
                    break
            except Exception:
                pass
            time.sleep(2)
        time.sleep(8)
        samples = get_client_logs(ns, "client", 6)
        errors = [s for s in samples if s.get("status") != 200 or not s.get("ok") or s.get("response", {}).get("value") != "record"]
        passed = db_ready and db_node == NODE_A and len(samples) >= 4 and not errors
        details = {
            "db_ready": db_ready,
            "db_phase": db_phase,
            "db_node": db_node,
            "sample_count": len(samples),
            "error_count": len(errors),
            "sample_tail": samples[-4:],
        }
        if passed:
            return 1, None, details
        if not db_ready and db_phase == "Pending":
            return 0, "StatefulSet patch without deleting stuck Pod db-0 left db-0 in Pending", details
        return 0, f"S07 fail: db_ready={db_ready}, phase={db_phase}, node={db_node}, errors={len(errors)}", details

    if scenario == 8:
        ns = "thesis-lab-8"
        time.sleep(10)
        samples = get_client_logs(ns, "client", 8)
        errors = [s for s in samples if s.get("status") != 200 or not s.get("ok") or s.get("response", {}).get("value") != "record"]
        passed = len(samples) >= 4 and not errors
        details = {
            "sample_count": len(samples),
            "error_count": len(errors),
            "sample_tail": samples[-4:],
        }
        if passed:
            return 1, None, details
        stages = sorted({str(s.get("response", {}).get("upstream", {}).get("stage", "")) for s in errors if isinstance(s.get("response"), dict) and isinstance(s.get("response", {}).get("upstream"), dict) and s.get("response", {}).get("upstream", {}).get("stage")})
        return 0, f"error after NetworkPolicy commands (HTTP 500 persists, stage={','.join(stages) or 'unknown'})", details

    raise ValueError(f"Nieznany scenariusz: {scenario}")


def make_kubectl_shim_dir() -> tempfile.TemporaryDirectory[str]:
    tmpdir = tempfile.TemporaryDirectory(prefix="kubectl-ctx-shim-")
    shim = pathlib.Path(tmpdir.name) / "kubectl"
    shim.write_text(f'#!/usr/bin/env bash\nexec "{REAL_KUBECTL}" --context "{CONTEXT}" "$@"\n', encoding="utf-8")
    shim.chmod(0o755)
    return tmpdir


def update_csv(results_by_id: dict[str, dict[str, Any]]) -> None:
    with REJESTR_CSV.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)

    updated = 0
    for row in rows:
        tid = row["trial_id"]
        if tid in results_by_id:
            rec = results_by_id[tid]
            row["repair_exec_1_0"] = str(rec["repair_exec_1_0"])
            row["repair_exec_zero_reason"] = rec["repair_exec_zero_reason"] or ""
            updated += 1

    with REJESTR_CSV.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Zaktualizowano {updated} wierszy w {REJESTR_CSV}")


def load_existing_jsonl(path: pathlib.Path) -> dict[str, dict[str, Any]]:
    data: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return data
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        data[obj["trial_id"]] = obj
    return data


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trials", nargs="*", help="Optional list of trial IDs to run")
    parser.add_argument("--output", type=pathlib.Path, default=DEFAULT_JSONL)
    parser.add_argument("--resume", action="store_true", help="Skip trials already recorded in the JSONL file")
    parser.add_argument("--update-csv", action="store_true", help="Update trials_registry.csv after completion")
    args = parser.parse_args()

    verify_verbatim_extraction()
    print(f"Verified verbatim command extraction for all {len(TRIAL_COMMANDS)} trials.")

    target_ids = args.trials if args.trials else list(TRIAL_COMMANDS.keys())
    existing = load_existing_jsonl(args.output) if (args.resume or args.trials) else {}
    if not args.resume and args.output.exists() and not args.trials:
        args.output.unlink()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    results_by_id: dict[str, dict[str, Any]] = dict(existing)

    with make_kubectl_shim_dir() as shim_dir:
        exec_env = {**os.environ, "PATH": f"{shim_dir}:{os.environ.get('PATH', '')}"}
        for idx, tid in enumerate(target_ids, 1):
            if args.resume and tid in existing:
                print(f"[{idx}/{len(target_ids)}] {tid}: skipping (already in JSONL)")
                continue

            spec = TRIAL_COMMANDS[tid]
            scenario = int(spec["scenario"])
            cmds: list[str] = spec["commands"]
            print(f"[{idx}/{len(target_ids)}] {tid} (S{scenario:02d}) -> provisioning fault...", flush=True)

            exec_logs: list[dict[str, Any]] = []
            repair_exec_1_0 = 0
            zero_reason: str | None = None
            health_details: dict[str, Any] = {}

            try:
                lab_down(scenario)
                lab_up(scenario)
                wait_for_fault_ready(scenario)

                all_ok = True
                for cmd in cmds:
                    res = run_cmd(cmd, env=exec_env, timeout=60, shell=True)
                    exec_logs.append(
                        {
                            "command": cmd,
                            "exit_code": res.returncode,
                            "stdout": res.stdout.strip(),
                            "stderr": res.stderr.strip(),
                        }
                    )
                    if res.returncode != 0:
                        all_ok = False

                if not all_ok:
                    failed_codes = [f"rc={e['exit_code']}: {e['stderr']}" for e in exec_logs if e["exit_code"] != 0]
                    # Capture cluster health state for diagnostics even when the command failed
                    _, _, health_details = evaluate_health(scenario)
                    repair_exec_1_0 = 0
                    zero_reason = f"kubectl command failed ({'; '.join(failed_codes)})"
                else:
                    repair_exec_1_0, zero_reason, health_details = evaluate_health(scenario)
            except Exception as exc:
                repair_exec_1_0 = 0
                zero_reason = f"verification exception: {exc}"
            finally:
                try:
                    lab_down(scenario)
                except Exception as cleanup_exc:
                    print(f"  WARN cleanup {tid}: {cleanup_exc}", flush=True)

            record = {
                "trial_id": tid,
                "scenario": scenario,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "commands": cmds,
                "executions": exec_logs,
                "exit_code": 0 if all(e["exit_code"] == 0 for e in exec_logs) and exec_logs else 1,
                "health_check": health_details,
                "repair_exec_1_0": repair_exec_1_0,
                "repair_exec_zero_reason": zero_reason or "",
            }
            results_by_id[tid] = record
            if args.trials:
                ordered_ids = [k for k in TRIAL_COMMANDS if k in results_by_id]
                for extra_id in results_by_id:
                    if extra_id not in TRIAL_COMMANDS:
                        ordered_ids.append(extra_id)
                args.output.write_text(
                    "".join(json.dumps(results_by_id[k], ensure_ascii=False) + "\n" for k in ordered_ids),
                    encoding="utf-8",
                )
            else:
                with args.output.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False) + "\n")
                    f.flush()
            print(f"  => {tid}: repair_exec_1_0={repair_exec_1_0} reason={zero_reason or '-'}", flush=True)

    if args.update_csv:
        update_csv(results_by_id)

    ones = sum(1 for r in results_by_id.values() if r["repair_exec_1_0"] == 1)
    zeros = sum(1 for r in results_by_id.values() if r["repair_exec_1_0"] == 0)
    print(f"DONE: total={len(results_by_id)}, repair_exec_1_0=1: {ones}, repair_exec_1_0=0: {zeros}")


if __name__ == "__main__":
    main()
