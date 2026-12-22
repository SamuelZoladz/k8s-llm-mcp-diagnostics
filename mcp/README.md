# Serwer MCP dla laboratorium Kubernetes

Serwer udostępnia przez stdio jedno narzędzie, `kubernetes_read`. Narzędzie przyjmuje listę argumentów i wykonuje dozwolony odczyt przez kubectl. Tryb `--manual` korzysta z tego samego walidatora, konta i ograniczeń. Zmiany stanu klastra, uruchamianie procesów w Podach oraz odczyt Secretów pozostają poza zakresem narzędzia.

## Uruchomienie

Przykład dla scenariusza 1 i klastra z instrukcji laboratorium. Uruchom z katalogu głównego repozytorium. Wymagane są kubectl, Python 3.11 lub nowszy i dostęp operatora do klastra testowego.

```bash
./lab k3d-thesis up 1

trial_dir=$(mktemp -d)
python3 mcp/provision.py --context k3d-thesis --scenario 1 \
  --output "$trial_dir/kubeconfig"

python3 -m venv "$trial_dir/venv"
"$trial_dir/venv/bin/python" -m pip install -r mcp/requirements.txt
```

Dla scenariusza 7 do `provision.py` dodaj `--nodes NODE_A NODE_B` z dwiema nazwami zasobów `Node` widocznymi w `kubectl get nodes`. Konto dostanie też dostęp do imiennego PV tego scenariusza. Dla scenariuszy 4, 5 i 8 skrypt udziela odczytu również w przestrzeni nazw z końcówką `-peer`. Kubeconfig zawiera token konta diagnostycznego, standardowo żądany na godzinę. Zachowaj go w prywatnym katalogu. Po odtworzeniu scenariusza przez `down` i `up` wygeneruj nowy plik.

W kliencie MCP ustaw transport **stdio**. Jako komendę podaj pełną ścieżkę do interpretera z utworzonego środowiska, a jako argumenty kolejno pełną ścieżkę do `mcp/server.py`, `--kubeconfig`, pełną ścieżkę do pliku z tokenem, `--scenario` i numer scenariusza. Klient powinien wykryć narzędzie `kubernetes_read`. Przykładowe argumenty narzędzia:

```json
{"args":["get","pods","-n","thesis-lab-1","-o","wide"]}
```

Tryb ręczny dla tego samego odczytu:

```bash
python3 mcp/server.py --kubeconfig "$trial_dir/kubeconfig" \
  --scenario 1 --manual get pods -n thesis-lab-1 -o wide
```

## Test połączenia i uprawnień

```bash
"$trial_dir/venv/bin/python" mcp/verify.py \
  --kubeconfig "$trial_dir/kubeconfig" --scenario 1
```

Test uruchamia serwer jako proces stdio, inicjalizuje sesję MCP, pobiera listę narzędzi, wykonuje odczyt i sprawdza odmowy. Porównuje odpowiedź z trybem ręcznym i sprawdza uprawnienia bezpośrednio w API Kubernetes. Podaj dodatkowo `--pod NAZWA`, aby sprawdzić odczyt logów uruchomionego Poda.

## Zakres i sprawdzenie przed próbą

- Dozwolone są `get`, imienne `describe` oraz `logs` dla jednego Poda, także z `--previous`. Dopuszczone typy zasobów i dokładny układ argumentów opisuje narzędzie.
- Limity wywołań to 10 sekund na wywołanie, 24 000 bajtów na każdy strumień i 100 ostatnich wierszy logu. Wynik zawiera status, kod wyjścia i osobne znaczniki obcięcia obu strumieni. Odmowy są rejestrowane na stderr procesu serwera.
- Surowe logi i jawna konfiguracja są danymi diagnostycznymi. Używaj wyłącznie przygotowanego laboratorium bez rzeczywistych danych uwierzytelniających w tych źródłach.
- Przed badaniem sprawdź jako konto diagnostyczne odczyt logów oraz zdarzeń, odmowę zapisu i brak odczytu Secretów. Powtórz odczyt przez MCP i tryb ręczny. Zapisz użyte wersje oraz limity po pilotażu.

```bash
kubectl --kubeconfig "$trial_dir/kubeconfig" auth can-i get pods --subresource=log -n thesis-lab-1
kubectl --kubeconfig "$trial_dir/kubeconfig" auth can-i get secrets -n thesis-lab-1
kubectl --kubeconfig "$trial_dir/kubeconfig" auth can-i delete pods -n thesis-lab-1
```

Oczekiwane odpowiedzi to kolejno `yes`, `no`, `no`. Uprawnienia konta znikają razem z przestrzenią nazw scenariusza. W scenariuszu 7 obiekty RBAC o zasięgu klastra są powiązane z przestrzenią nazw przez `ownerReferences`.

SDK: [MCP Python SDK v1](https://py.sdk.modelcontextprotocol.io/v1/).
