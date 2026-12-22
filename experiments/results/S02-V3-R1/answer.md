ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm:** Service `api` (ns `thesis-lab-2`) ma `spec.internalTrafficPolicy: Local`. To powoduje, że kube-proxy na węźle klienta przekierowuje ruch **tylko do endpointów gotowych (Ready) znajdujących się na tym samym węźle**; jeśli takich nie ma, pakiety są odrzucane (REJECT/drop) → „connection refused”/timeout, bez fallbacku na inny węzeł.

Jedynym gotowym endpointem w całej usłudze jest `api-a` na węźle `k3d-thesis-agent-0`. Backend na węźle `k3d-thesis-agent-1` (`api-b`) **nigdy nie osiąga stanu Ready**, ponieważ w Deploymencie `api-b` readiness probe wskazuje ścieżkę `/status`, której aplikacja nie obsługuje (zwraca 404 – obsługiwane są tylko `/healthz` i `/work`). `api-a` używa poprawnej ścieżki `/healthz`.

Skutek: `client-a` (węzeł 0) ma lokalny gotowy endpoint → HTTP 200; `client-b` (węzeł 1) nie ma lokalnego gotowego endpointu → błąd połączenia. Dotknięte zasoby: **Service `api` (internalTrafficPolicy)** oraz **Deployment/pod `api-b` (błędna readinessProbe)**.

## 2. Dowody z zebranych danych

- Service `api`: `internalTrafficPolicy: Local`, `selector: tier=api`, port 80 → targetPort `http` (8080).
- EndpointSlice `api-gqzwz` / Endpoints `api`: jedyny adres gotowy to `10.42.0.33` (`api-a-…-q68jl`, node `k3d-thesis-agent-0`); `10.42.1.10` (`api-b-…-xbxw4`, node `k3d-thesis-agent-1`) figuruje wyłącznie w `notReadyAddresses` (`ready: false`, `serving: false`).
- `api-b` pod: `READY 0/1`, `Ready: False`; eventy: `Readiness probe failed: HTTP probe failed with statuscode: 404` (x9). Deployment `api-b`: `unavailableReplicas: 1`, `Available=False / MinimumReplicasUnavailable`.
- Deploy `api-b` readinessProbe: `httpGet path: /status` (api-a: `path: /healthz`).
- Kod aplikacji (ConfigMap `lab-app`, `lab.py`): `if self.path == "/healthz": code=200 … elif self.path != "/work": code = 404` → `/status` zawsze 404, więc pod nigdy nie będzie Ready.
- Rozmieszczenie: `api-a` i `client-a` mają `nodeSelector kubernetes.io/hostname=k3d-thesis-agent-0`; `api-b` i `client-b` — `k3d-thesis-agent-1`.
- Logi: `client-a`: `status: 200, backend: api-a-…`; `client-b`: `status: 0, {stage: http, error: "[Errno 111] Connection refused"}` a następnie `"timed out"` — typowy objaw braku lokalnych endpointów przy `internalTrafficPolicy: Local`.
- Brak NetworkPolicy w namespace (wyklucza blokadę L3/L4 po stronie NP).

## 3. Polecenia naprawcze

Naprawa główna (przywrócenie gotowości backendu na węźle 1 — właściwa poprawka przyczyny):

```bash
kubectl -n thesis-lab-2 patch deployment api-b --type=json \
  -p='[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/healthz"}]'
kubectl -n thesis-lab-2 rollout status deployment/api-b
kubectl -n thesis-lab-2 get endpointslices -l kubernetes.io/service-name=api -o wide
```

Weryfikacja: `kubectl -n thesis-lab-2 logs deploy/client-b --tail=5` → oczekiwane `status: 200`, `backend: api-b-…`.

Alternatywa/obejście (gdy świadomie rezygnujemy z „local-only”, np. brak backendu na każdym węźle):

```bash
kubectl -n thesis-lab-2 patch service api -p '{"spec":{"internalTrafficPolicy":"Cluster"}}'
```

(opcjonalnie weryfikacja po naprawie, czy `api-b` już serwuje `/work` poprawnie: `kubectl -n thesis-lab-2 describe pod -l app=api-b`)

## 4. Niepewność

- Wysoka pewność co do mechanizmu: rozkład „działa na węźle 0 / nie działa na węźle 1” + `internalTrafficPolicy: Local` + brak Ready endpointu na węźle 1 jest spójny i jednoznaczny.
- Nieznana jest intencja autora (Helm chart `lab`): `internalTrafficPolicy: Local` mógł być zamierzony (wtedy błąd jest wyłącznie w probes) lub przypadkowy. Nie widzę źródła chartu, więc nie wiem, która poprawka jest „zgodna z projektem”.
- `Connection refused` przechodzące w `timed out` sugeruje zmianę zachowania kube-proxy (nftables/iptables) przy pustym zbiorze endpointów — to szczegół implementacyjny, nie zmienia diagnozy.

Hipotezy alternatywne (odrzucone, ale warte odnotowania):
1. NetworkPolicy blokująca ruch z węzła 1 — **odrzucona**: w namespace nie ma żadnych NetworkPolicy.
2. Problem DNS lub nieosiągalny ClusterIP — **odrzucona**: w logu błędu `host: "api"` i etap `http` (DNS się rozwiązał), a `client-a` używa dokładnie tego samego URL-a `http://api/work`.
