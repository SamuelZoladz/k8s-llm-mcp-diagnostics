# Diagnostyka aplikacji w środowisku Kubernetes z wykorzystaniem LLM i protokołu MCP

> [English version](README.md)

Repozytorium towarzyszące pracy magisterskiej:
**„Ocena możliwości wykorzystania modeli LLM oraz protokołu MCP do diagnozowania problemów związanych z aplikacjami w środowisku Kubernetes”** (Samuel Żołądz, Politechnika Warszawska).

Zawiera środowisko testowe ośmiu kontrolowanych scenariuszy awarii w Kubernetes, serwer MCP w trybie tylko do odczytu, wspólny moduł walidacji poleceń `kubectl`, klienta diagnostycznego, skrypt weryfikacji napraw na żywym klastrze oraz kompletny pakiet danych replikacyjnych z 72 prób eksperymentalnych.

---

## Struktura repozytorium

```text
.
├── lab                          # Skrypt operatora klastra (odtwarzanie i sprzątanie scenariuszy 1–8)
├── chart/                       # Chart Helm + aplikacja testowa Python (app/lab.py)
├── SCENARIOS.md                 # Szczegółowy opis 8 scenariuszy awarii i kryteriów naprawy
├── mcp/
│   ├── server.py                # Serwer MCP (FastMCP, stdio) udostępniający narzędzie kubernetes_read
│   ├── kube_read.py             # Wspólny walidator i wykonawca poleceń kubectl (read-only, limity)
│   ├── provision.py             # Generator jednorazowych ról RBAC i pliku kubeconfig (token 1 h)
│   ├── verify.py                # Testy transportu MCP i izolacji RBAC
│   └── README.md                # Dokumentacja warstwy dostępu tylko do odczytu
├── experiments/
│   ├── README.md                # Przegląd skryptów, zamrożonych wejść i pakietu 72 prób
│   ├── diagnostic_client.py     # Klient API (V1: sam opis, V2: ręczny, V3: MCP) + rejestr metryk
│   ├── operator_shell.py        # Konsola operatora (Terminal 2) dla wariantu ręcznego V2
│   ├── verify_repairs.py        # Automatyczna weryfikacja poleceń naprawczych na klastrze (1/0)
│   ├── generate_charts.py       # Generator wektorowych wykresów PDF z trials_registry.csv
│   ├── run_trial.sh             # Uruchomienie pojedynczej próby end-to-end
│   ├── run_batch_auto.sh        # Uruchomienie serii automatycznej (V1 + V3)
│   ├── EXPERIMENT_PROTOCOL.md   # Instrukcja prowadzenia eksperymentu
│   ├── prompts/                 # Zamrożone instrukcje wariantów V1–V3 i komunikat limitu 300 s
│   ├── incidents/               # Zamrożone zgłoszenia incydentów S01–S08
│   ├── trials_registry.csv      # Zbiorczy rejestr wyników 72 prób badawczych
│   ├── repair_verification.jsonl# Szczegółowy zapis weryfikacji napraw w klastrze
│   └── results/                 # Surowe transkrypcje JSON i odpowiedzi końcowe z 72 prób
├── .env.example                 # Szablon zmiennych środowiskowych
├── requirements.txt             # Zależności Python (klient, serwer MCP, wykresy)
├── README.md                    # Dokumentacja w języku angielskim
└── LICENSE                      # Licencja MIT
```

---

## Wymagania i szybki start

Wymagane narzędzia systemowe: `docker`, `k3d`, `kubectl`, `helm`, `python3` (3.11+).

### 1. Instalacja zależności Python

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env  # uzupełnij DEEPSEEK_API_KEY oraz opcjonalne ścieżki/parametry
```

### 2. Utworzenie lokalnego klastra testowego (`k3d`)

```bash
lab_data=$(mktemp -d)
k3d cluster create thesis --agents 2 --wait \
  --kubeconfig-switch-context=false \
  --volume "$lab_data:/lab-data@agent:0"

export KUBE_CONTEXT=k3d-thesis
export NODE_A=k3d-thesis-agent-0
export NODE_B=k3d-thesis-agent-1
```

### 3. Odtworzenie scenariusza i uruchomienie próby

```bash
# Testowe postawienie i sprawdzenie scenariusza nr 1
./lab "$KUBE_CONTEXT" up 1
./lab "$KUBE_CONTEXT" status 1
./lab "$KUBE_CONTEXT" down 1

# Uruchomienie pełnej próby (wymaga klucza API)
export DEEPSEEK_API_KEY="sk-..."
./experiments/run_trial.sh 1 mcp 1
```

Wszystkie ścieżki i parametry uruchomieniowe (`KUBE_CONTEXT`, `KUBECTL_BIN`, `NODE_A`, `NODE_B`, `LAB_DATA_PATH`, `LAB_ROOT`, `RESULTS_DIR`, `CSV_PATH`, `CHARTS_OUT_DIR`, `DEEPSEEK_BASE_URL`, `DEEPSEEK_MODEL`, `PYTHON_BIN`) można nadpisać zmiennymi środowiskowymi (patrz [.env.example](.env.example)). Szczegółowy przebieg wszystkich trzech wariantów opisano w [experiments/EXPERIMENT_PROTOCOL.md](experiments/EXPERIMENT_PROTOCOL.md), a zawartość katalogu z danymi w [experiments/README.md](experiments/README.md).

---

## Osiem scenariuszy awarii (`S01`–`S08`)

| Kod | Obszar problemu | Główna przyczyna źródłowa |
|---|---|---|
| `S01` | Konfiguracja | Nieodświeżona zmienna `UPSTREAM` w starszej replice `api-a` po zmianie `ConfigMap/settings` |
| `S02` | Sieć / sondy | `internalTrafficPolicy: Local` w `Service/api` + błędna ścieżka `readinessProbe` (`/status`) w `api-b` |
| `S03` | Usługi / porty | Liczbowy `targetPort: 8080` w `Service/api` przy nasłuchu `api-b` na porcie `9090` (port nazwany `http`) |
| `S04` | DNS / namespace | Krótka nazwa `http://catalog/work` rozwiązana lokalnie zamiast do przestrzeni nazw `thesis-lab-4-peer` |
| `S05` | Zasoby / rollout | Konflikt `ResourceQuota` (`pods: 2`) ze strategią `RollingUpdate` (`maxSurge: 1`, `maxUnavailable: 0`) |
| `S06` | Cykl życia Poda | Zbyt krótkie okno `livenessProbe` i brak `startupProbe` przy inicjalizacji aplikacji trwającej 20 s |
| `S07` | Wolumeny / planista | Sprzeczne `nodeAffinity` między lokalnym `PersistentVolume` (`nodeA`) a `StatefulSet/db` (`nodeB`) |
| `S08` | Polityki sieciowe | Dwie niezależne blokady `NetworkPolicy`: brak ruchu DNS w `api-egress` i błędna etykieta w `backend-access` |

---

## Weryfikacja lokalna i replikacja wykresów

```bash
# Testy składni skryptów i lint chartu Helm
bash -n lab experiments/run_trial.sh experiments/run_batch_auto.sh
for id in {1..8}; do
  helm lint chart --set "scenario=$id,phase=fault,nodeA=a,nodeB=b"
done

# Sprawdzenie składni Python
python3 -m py_compile mcp/*.py experiments/*.py chart/app/lab.py

# Regeneracja wykresów PDF z experiments/trials_registry.csv
.venv/bin/python experiments/generate_charts.py --out-dir experiments/charts
```

---

## Podsumowanie wyników serii 72 prób (`deepseek-flash`, tryb *thinking*)

| Wskaźnik | V1: sam opis | V2: ręczny | V3: MCP |
|---|---:|---:|---:|
| Liczba prób | 24 | 24 | 24 |
| Średnia ocena diagnozy (0–2) | 0,88 | 1,92 | **2,00** |
| Średnia ocena propozycji naprawy (0–2) | 0,13 | 1,88 | **2,00** |
| Skuteczne naprawy na klastrze (`repair_exec=1`) | 0/24 (0,0%) | 18/24 (75,0%) | **21/24 (87,5%)** |
| Średni czas całkowity [s] | 47,3 | 155,3 | **43,2** |
| Odrzucone operacje (`denied`) | — | 97 (24,1%) | **9 (2,2%)** |
| Trafienia w *cache* kontekstu | 22,3% | 30,2% | **79,4%** |
| Szacowany koszt API (*Off-Peak*) [USD] | 0,109 | 0,194 | **0,131** |
