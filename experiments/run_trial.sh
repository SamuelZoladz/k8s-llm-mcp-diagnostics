#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 || $# -gt 4 ]]; then
    echo "Usage: $0 SCENARIO(1-8) VARIANT(sam_opis|reczny|mcp) REPEAT(1-3) [--pilot]" >&2
    exit 2
fi

scenario=$1
variant=$2
repeat=$3
pilot_flag=${4:-}

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON_BIN:-}"
if [[ -z "$PY" ]]; then
    if [[ -x "$ROOT/.venv/bin/python" ]]; then
        PY="$ROOT/.venv/bin/python"
    else
        PY="python3"
    fi
fi

: "${DEEPSEEK_API_KEY:?Set DEEPSEEK_API_KEY first, e.g.: export DEEPSEEK_API_KEY=\"sk-...\"}"
export KUBE_CONTEXT="${KUBE_CONTEXT:-k3d-thesis}"
export NODE_A="${NODE_A:-k3d-thesis-agent-0}"
export NODE_B="${NODE_B:-k3d-thesis-agent-1}"
export LAB_DATA_PATH="${LAB_DATA_PATH:-/lab-data}"

trial_dir=""
active_file="${ACTIVE_TRIAL_FILE:-/tmp/thesis-active-trial.json}"
cleanup() {
    rm -f "$active_file"
    if [[ -n "$trial_dir" && -d "$trial_dir" ]]; then
        rm -rf "$trial_dir"
    fi
    if [[ "$variant" != "sam_opis" ]]; then
        ./lab "$KUBE_CONTEXT" down "$scenario" >/dev/null 2>&1 || true
    fi
}
trap cleanup EXIT

case "$variant" in
    sam_opis) vcode="V1" ;;
    reczny)   vcode="V2" ;;
    mcp)      vcode="V3" ;;
    *) echo "Unknown variant: $variant" >&2; exit 2 ;;
esac

s_pad=$(printf "%02d" "$scenario")
trial_id="S${s_pad}-${vcode}-R${repeat}"
extra_args=()
if [[ "$pilot_flag" == "--pilot" ]]; then
    trial_id="PILOT-${trial_id}"
    extra_args=(--trial-id "$trial_id" --no-csv)
fi

kube_args=()
if [[ "$variant" != "sam_opis" ]]; then
    echo "==> [1/3] Provisioning clean scenario $scenario on $KUBE_CONTEXT..."
    ./lab "$KUBE_CONTEXT" down "$scenario" >/dev/null 2>&1 || true
    ./lab "$KUBE_CONTEXT" up "$scenario"
    if [[ "$scenario" == "6" ]]; then
        sleep 14
    else
        sleep 8
    fi

    echo "==> [2/3] Creating short-lived read-only kubeconfig..."
    trial_dir=$(mktemp -d)
    if [[ "$scenario" == "7" ]]; then
        "$PY" mcp/provision.py --context "$KUBE_CONTEXT" --scenario 7 \
            --nodes "$NODE_A" "$NODE_B" --output "$trial_dir/kubeconfig"
    else
        "$PY" mcp/provision.py --context "$KUBE_CONTEXT" --scenario "$scenario" \
            --output "$trial_dir/kubeconfig"
    fi
    kube_args=(--kubeconfig "$trial_dir/kubeconfig")

    if [[ "$variant" == "reczny" ]]; then
        printf '{"scenario": %s, "trial_id": "%s", "kubeconfig": "%s"}\n' \
            "$scenario" "$trial_id" "$trial_dir/kubeconfig" > "$active_file"
    fi
fi

echo "==> [3/3] Starting trial: scenario=$scenario, variant=$variant, repeat=$repeat ${pilot_flag}"
"$PY" experiments/diagnostic_client.py \
    --scenario "$scenario" \
    --variant "$variant" \
    --repeat "$repeat" \
    "${kube_args[@]}" \
    "${extra_args[@]}"
