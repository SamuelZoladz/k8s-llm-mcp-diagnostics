# Kubernetes Application Diagnostics with LLMs and MCP

> [Polska wersja / Polish version](README.pl.md)

Companion repository for the M.Sc. thesis:
**"Evaluation of the possibility of using LLM models and MCP protocol to diagnose application problems in a Kubernetes environment"** (Samuel Żołądz, Warsaw University of Technology).

It provides a reproducible two-node Kubernetes fault-injection testbed (8 failure scenarios), a read-only Model Context Protocol (MCP) server, a shared `kubectl` command validation layer, a unified diagnostic client, live cluster repair verification scripts, and the complete replication dataset from 72 experimental trials.

---

## Repository Structure

```text
.
├── lab                          # Cluster operator script (provision/status/repair/teardown for scenarios 1–8)
├── chart/                       # Helm chart + lightweight Python test application (app/lab.py)
├── SCENARIOS.md                 # Detailed specification of the 8 fault scenarios and repair criteria (PL)
├── mcp/
│   ├── server.py                # Read-only MCP server (FastMCP, stdio) exposing kubernetes_read
│   ├── kube_read.py             # Shared kubectl validator & bounded subprocess executor (10 s, 24 KB/stream)
│   ├── provision.py             # Short-lived RBAC & kubeconfig generator (1 h token, no Secret access)
│   ├── verify.py                # MCP transport and RBAC isolation verification script
│   └── README.md                # Read-only access layer documentation
├── experiments/
│   ├── README.md                # Overview of scripts, frozen inputs, and the 72-trial dataset
│   ├── diagnostic_client.py     # Unified API client (V1: incident-only, V2: manual, V3: MCP) + metrics logger
│   ├── operator_shell.py        # Interactive operator shell (Terminal 2) for manual variant V2
│   ├── verify_repairs.py        # Live cluster verification of model-proposed repair commands (1/0)
│   ├── generate_charts.py       # Vector PDF chart generator from trials_registry.csv
│   ├── run_trial.sh             # End-to-end single-trial runner
│   ├── run_batch_auto.sh        # Automated batch runner (V1 + V3)
│   ├── EXPERIMENT_PROTOCOL.md   # Experimental protocol instructions
│   ├── prompts/                 # Frozen variant instructions (V1–V3) and timeout prompt
│   ├── incidents/               # Frozen incident reports (S01–S08)
│   ├── trials_registry.csv      # Complete results registry for all 72 trials
│   ├── repair_verification.jsonl# Detailed live repair verification logs
│   └── results/                 # Raw JSON transcripts and final answers from all 72 trials
├── .env.example                 # Environment variable configuration template
├── requirements.txt             # Python dependencies (client, MCP server, chart generation)
├── README.pl.md                 # Polish documentation
└── LICENSE                      # MIT License
```

---

## Prerequisites & Quick Start

Required CLI tools: `docker`, `k3d`, `kubectl`, `helm`, `python3` (3.11+).

### 1. Install Python dependencies

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env  # edit DEEPSEEK_API_KEY and optional path/cluster overrides
```

### 2. Create the local two-node test cluster (`k3d`)

```bash
lab_data=$(mktemp -d)
k3d cluster create thesis --agents 2 --wait \
  --kubeconfig-switch-context=false \
  --volume "$lab_data:/lab-data@agent:0"

export KUBE_CONTEXT=k3d-thesis
export NODE_A=k3d-thesis-agent-0
export NODE_B=k3d-thesis-agent-1
```

### 3. Provision a scenario and run a trial

```bash
# Deploy, inspect, and clean up scenario 1
./lab "$KUBE_CONTEXT" up 1
./lab "$KUBE_CONTEXT" status 1
./lab "$KUBE_CONTEXT" down 1

# Run a single diagnostic trial (requires DEEPSEEK_API_KEY)
export DEEPSEEK_API_KEY="sk-..."
./experiments/run_trial.sh 1 mcp 1
```

All paths and runtime parameters (`KUBE_CONTEXT`, `KUBECTL_BIN`, `NODE_A`, `NODE_B`, `LAB_DATA_PATH`, `LAB_ROOT`, `RESULTS_DIR`, `CSV_PATH`, `CHARTS_OUT_DIR`, `DEEPSEEK_BASE_URL`, `DEEPSEEK_MODEL`, `PYTHON_BIN`) can be configured via environment variables (see [.env.example](.env.example)).

---

## Eight Controlled Failure Scenarios (`S01`–`S08`)

| ID | Category | Root Cause |
|---|---|---|
| `S01` | Configuration | Stale `UPSTREAM` env var in older `api-a` replica after `ConfigMap/settings` update |
| `S02` | Networking / Probes | `internalTrafficPolicy: Local` on `Service/api` + wrong `readinessProbe` path (`/status`) on `api-b` |
| `S03` | Service / Ports | Numeric `targetPort: 8080` in `Service/api` while `api-b` listens on port `9090` (named port `http`) |
| `S04` | DNS / Namespaces | Short DNS name `http://catalog/work` resolved locally instead of `thesis-lab-4-peer` |
| `S05` | Quotas / Rollout | `ResourceQuota` (`pods: 2`) blocking `RollingUpdate` (`maxSurge: 1`, `maxUnavailable: 0`) |
| `S06` | Pod Lifecycle | `livenessProbe` window shorter than 20 s startup time (`START_SECONDS=20`), missing `startupProbe` |
| `S07` | Storage / Scheduling | Conflicting `nodeAffinity` between local `PersistentVolume` (`nodeA`) and `StatefulSet/db` (`nodeB`) |
| `S08` | NetworkPolicy | Two independent blocks: missing DNS egress in `api-egress` and wrong pod label in `backend-access` |

---

## Local Verification & Chart Replication

```bash
# Shell syntax and Helm chart linting
bash -n lab experiments/run_trial.sh experiments/run_batch_auto.sh
for id in {1..8}; do
  helm lint chart --set "scenario=$id,phase=fault,nodeA=a,nodeB=b"
done

# Python syntax check
python3 -m py_compile mcp/*.py experiments/*.py chart/app/lab.py

# Regenerate all 4 vector PDF charts from experiments/trials_registry.csv
.venv/bin/python experiments/generate_charts.py --out-dir experiments/charts
```

---

## Summary of Results (72 Trials, `deepseek-flash` with Thinking Enabled)

| Metric | V1: Incident Only | V2: Manual Operator | V3: Read-Only MCP |
|---|---:|---:|---:|
| Trials | 24 | 24 | 24 |
| Mean diagnosis score (0–2) | 0.88 | 1.92 | **2.00** |
| Mean repair proposal score (0–2) | 0.13 | 1.88 | **2.00** |
| Live cluster repair success (`repair_exec=1`) | 0/24 (0.0%) | 18/24 (75.0%) | **21/24 (87.5%)** |
| Mean total time [s] | 47.3 | 155.3 | **43.2** |
| Rejected commands (`denied`) | — | 97 (24.1%) | **9 (2.2%)** |
| Context cache hit rate | 22.3% | 30.2% | **79.4%** |
| Estimated API cost (*Off-Peak*) [USD] | 0.109 | 0.194 | **0.131** |
