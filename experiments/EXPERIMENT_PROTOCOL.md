# Experimental Protocol (DeepSeek API + `k3d-thesis`)

## 1. Python Environment Setup

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
export DEEPSEEK_API_KEY="sk-..."
export KUBE_CONTEXT=k3d-thesis
export NODE_A=k3d-thesis-agent-0
export NODE_B=k3d-thesis-agent-1
```

## 2. Running a Single Trial (scenario `N` in `1..8`, repeat `R` in `1..3`)

Use the helper runner script:

```bash
./experiments/run_trial.sh N sam_opis|reczny|mcp R
```

For the manual variant (`reczny`), start the operator shell in Terminal 2:

```bash
./experiments/operator_shell.py
```

### Step-by-Step Execution

1. **Provision a clean fault state:**
   ```bash
   ./lab "$KUBE_CONTEXT" down N
   ./lab "$KUBE_CONTEXT" up N
   ./lab "$KUBE_CONTEXT" status N
   ```
2. **Generate a short-lived read-only kubeconfig (variants `reczny` and `mcp`):**
   ```bash
   trial_dir=$(mktemp -d)
   # For N != 7:
   python3 mcp/provision.py --context "$KUBE_CONTEXT" --scenario N --output "$trial_dir/kubeconfig"
   # For N == 7 add: --nodes "$NODE_A" "$NODE_B"
   ```
3. **Run the diagnostic client (`deepseek-flash`, `thinking=enabled`):**
   ```bash
   # Variant V1 (incident-only):
   .venv/bin/python experiments/diagnostic_client.py --scenario N --variant sam_opis --repeat R

   # Variant V2 (manual operator):
   .venv/bin/python experiments/diagnostic_client.py --scenario N --variant reczny --repeat R --kubeconfig "$trial_dir/kubeconfig"

   # Variant V3 (read-only MCP):
   .venv/bin/python experiments/diagnostic_client.py --scenario N --variant mcp --repeat R --kubeconfig "$trial_dir/kubeconfig"
   ```
   *(For pilot runs, add `--trial-id PILOT-S0N-V2 --no-csv`.)*
4. **Live repair verification on the cluster:**
   ```bash
   .venv/bin/python experiments/verify_repairs.py --trials S01-V3-R1
   ```
