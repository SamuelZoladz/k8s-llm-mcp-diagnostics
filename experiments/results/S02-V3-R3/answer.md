ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm:** Service `api` (ns `thesis-lab-2`, ClusterIP `10.43.93.71`) ma ustawione `spec.internalTrafficPolicy: Local`. Oznacza to, że kube-proxy na węźle danego klienta kieruje ruch tylko do endpointów znajdujących się **na tym samym węźle** — bez fallbacku na inne węzły.

**Dotknięty zasób:** `deployment.apps/api-b` (a dokładniej jego `readinessProbe`) + wynikowa „martwa strefa” na węźle `k3d-thesis-agent-1`.

Łańcuch przyczynowy:
1. `client-b` działa na węźle `k3d-thesis-agent-1`, `client-a` na `k3d-thesis-agent-0` (wymuszone przez `nodeSelector`).
2. Jedyny endpoint Service'u `api` na węźle `agent-1` to pod `api-b-5856cb9dbd-vttvs` (10.42.1.14).
3. `api-b` **nigdy nie osiąga stanu Ready**, bo readiness probe wskazuje `/status`, a aplikacja z ConfigMapy `lab-app` (`lab.py`) obsługuje tylko `/healthz` i `/work` — `/status` zwraca **404**.
4. EndpointSlice `api-52v9b` ma dla tego poda `ready: false / serving: false`, więc na `agent-1` nie ma **żadnego gotowego** lokalnego endpointu.
5. Przy `internalTrafficPolicy: Local` kube-proxy na `agent-1` nie ma dokąd przekazać ruchu do `10.43.93.71:80` → SYN jest odrzucany/blackholowany → u klienta `[Errno 111] Connection refused`, potem `timed out`.
6. Na `agent-0` jest lokalny, gotowy endpoint `api-a` → `client-a` dostaje HTTP 200.

To wyjaśnia dokładnie asymetrię „client-a OK / client-b błąd połączenia”, mimo że oba wołają ten sam URL `http://api/work`.

## 2. Dowody z zebranych danych

- Service `api`: `internalTrafficPolicy: Local`, `selector: tier=api`, `port 80 → targetPort http(8080)`; brak NetworkPolicy w namespace (`items: []` — więc to nie firewall/CNI).
- Topologia:
  - `client-a` → `k3d-thesis-agent-0`; `api-a` → `k3d-thesis-agent-0` (READY 1/1)
  - `client-b` → `k3d-thesis-agent-1`; `api-b` → `k3d-thesis-agent-1` (**READY 0/1**)
- EndpointSlice `api-52v9b`:
  - `10.42.1.14` (api-b, node `k3d-thesis-agent-1`) → `ready: false`, `serving: false`
  - `10.42.0.38` (api-a, node `k3d-thesis-agent-0`) → `ready: true`
  - `kubectl get endpoints api` → tylko `10.42.0.38:8080` (pod gotowy)
- Eventy / describe `api-b`: `Readiness probe failed: HTTP probe failed with statuscode: 404` (11×), wcześniej `dial tcp ... connection refused`; `Ready: False`, `unavailableReplicas: 1` w Deployment `api-b`.
- Różnica konfiguracji probe:
  - `api-a`: `readinessProbe.httpGet.path: /healthz` → działa
  - `api-b`: `readinessProbe.httpGet.path: /status` → 404 (aplikacja: `if self.path == "/healthz": ... elif self.path != "/work": code = 404`)
- Logi `client-b`: `{"url": "http://api/work", "status": 0, "error": "[Errno 111] Connection refused" ...}` kolejno przechodzące w `"timed out"` — charakterystyczne dla braku lokalnego backendu (REJECT/no-endpoint), a nie dla błędów DNS (byłby `stage: dns`) ani 5xx.
- Logi `api-a`: ciągły strumień `{"event":"request","status":200,"backend":"api-a-..."}` — ruch od `client-a`.
- Logi `api-b`: tylko `{"event":"listen","port":8080}` — **zero** wpisów `request`, potwierdza, że żaden ruch tam nie docierał.

## 3. Konkretne polecenia naprawcze

Naprawa właściwa (usuwa przyczynę — pod `api-b` staje się Ready):

```bash
kubectl -n thesis-lab-2 patch deployment api-b --type=json \
  -p '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/healthz"}]'

kubectl -n thesis-lab-2 rollout status deployment/api-b
kubectl -n thesis-lab-2 get pods -o wide --show-labels
kubectl -n thesis-lab-2 get endpointslice -o wide
kubectl -n thesis-lab-2 logs deploy/client-b --tail=20
```

Poprawka trwała: w `values.yaml` Helm chartu `lab` (release `lab`, ns `thesis-lab-2`) zmienić dla api-b `readinessProbe.httpGet.path` z `/status` na `/healthz` (lub dodać w `lab.py` handler `/status`) i wykonać `helm upgrade`.

Opcjonalnie / doraźnie (jeśli wymagana jest odporność na awarię jednego węzła — sam ten patch *nie* naprawi gotowości api-b):

```bash
kubectl -n thesis-lab-2 patch svc api -p '{"spec":{"internalTrafficPolicy":"Cluster"}}'
```

Weryfikacja końcowa: `kubectl -n thesis-lab-2 logs deploy/client-b --tail=10` powinno pokazywać `"status": 200, "ok": true`.

## 4. Niepewność

- Pewność co do mechanizmu: **wysoka** (spójne dowody: `internalTrafficPolicy: Local` + jedyny lokalny endpoint w stanie `ready:false` + `connection refused/timed out` bez wpisów `stage: dns` + brak NetworkPolicy).
- Nieco niższa pewność co do tego, czy po naprawie probe wystarczy *tylko* patch Deploymenta: jeśli chart jest zarządzany przez Helm, kolejny `helm upgrade` przywróci zły path `/status` — stąd zalecenie poprawki w values.
- Nie można wykluczyć, że intencją autora było `internalTrafficPolicy: Local` (topologia „local-first”); wtedy poprawne rozwiązanie to naprawa probe (i ewentualnie dodanie drugiej repliki api na każdym węźle), a nie zmiana polityki na `Cluster`.

Hipotezy alternatywne (mniej prawdopodobne, odrzucone lub drugorzędne):
1. **Błędny `targetPort`/port** — odrzucona: `targetPort: http` → 8080, kontener nasłuchuje na 8080 (`{"event":"listen","port":8080}`), a `api-a` przez ten sam Service zwraca 200.
2. **NetworkPolicy lub problem CNI/DNS na `agent-1`** — odrzucona: `get networkpolicies` zwraca pustą listę, a `client-b` poprawnie rozwiązuje `api` (błąd jest na etapie `http`, nie `dns`), czyli łączność do ClusterIP istnieje, brakuje jedynie lokalnego backendu.
