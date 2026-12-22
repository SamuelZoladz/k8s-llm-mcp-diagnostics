#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

: "${DEEPSEEK_API_KEY:?Set DEEPSEEK_API_KEY first}"
export KUBE_CONTEXT="${KUBE_CONTEXT:-k3d-thesis}"
export NODE_A="${NODE_A:-k3d-thesis-agent-0}"
export NODE_B="${NODE_B:-k3d-thesis-agent-1}"
export LAB_DATA_PATH="${LAB_DATA_PATH:-/lab-data}"

PY="${PYTHON_BIN:-}"
if [[ -z "$PY" ]]; then
    if [[ -x "$ROOT/.venv/bin/python" ]]; then
        PY="$ROOT/.venv/bin/python"
    else
        PY="python3"
    fi
fi
CLIENT="experiments/diagnostic_client.py"

done_count=0
total_count=48

for s in {1..8}; do
    s_pad=$(printf "%02d" "$s")

    # 1) V1: incident-only (3 repeats, no cluster required)
    for r in 1 2 3; do
        done_count=$((done_count + 1))
        tid="S${s_pad}-V1-R${r}"
        if [[ -s "experiments/results/${tid}/answer.md" ]]; then
            echo "[$done_count/$total_count] SKIP $tid (already exists)"
            continue
        fi
        echo "[$done_count/$total_count] START $tid"
        "$PY" "$CLIENT" --scenario "$s" --variant sam_opis --repeat "$r"
    done

    # 2) V3: MCP (3 repeats, fresh cluster state and kubeconfig per trial)
    for r in 1 2 3; do
        done_count=$((done_count + 1))
        tid="S${s_pad}-V3-R${r}"
        if [[ -s "experiments/results/${tid}/answer.md" ]]; then
            echo "[$done_count/$total_count] SKIP $tid (already exists)"
            continue
        fi
        echo "[$done_count/$total_count] START $tid (provisioning clean scenario $s)"
        ./lab "$KUBE_CONTEXT" down "$s" >/dev/null 2>&1 || true
        ./lab "$KUBE_CONTEXT" up "$s" >/dev/null
        if [[ "$s" == "6" ]]; then
            sleep 14
        else
            sleep 8
        fi

        trial_dir=$(mktemp -d)
        if [[ "$s" == "7" ]]; then
            "$PY" mcp/provision.py --context "$KUBE_CONTEXT" --scenario 7 \
                --nodes "$NODE_A" "$NODE_B" --output "$trial_dir/kubeconfig" >/dev/null
        else
            "$PY" mcp/provision.py --context "$KUBE_CONTEXT" --scenario "$s" \
                --output "$trial_dir/kubeconfig" >/dev/null
        fi

        if ! "$PY" "$CLIENT" --scenario "$s" --variant mcp --repeat "$r" --kubeconfig "$trial_dir/kubeconfig"; then
            echo "[$done_count/$total_count] ERROR in $tid!" >&2
            rm -rf "$trial_dir"
            ./lab "$KUBE_CONTEXT" down "$s" >/dev/null 2>&1 || true
            exit 1
        fi

        rm -rf "$trial_dir"
        ./lab "$KUBE_CONTEXT" down "$s" >/dev/null 2>&1 || true
    done
done

echo "=== ALL 48 AUTOMATED TRIALS COMPLETED SUCCESSFULLY ==="
