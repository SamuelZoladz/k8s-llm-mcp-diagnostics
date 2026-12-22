ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza (mechanizm + dotknięty zasób)

Niespójność dwóch ustawień powoduje, że **klient na node `k3d-thesis-agent-1` nie ma żadnego gotowego (Ready) endpointu lokalnego, a Service `api` ma `internalTrafficPolicy: Local`** — więc ruch z `client-b` jest po cichu odrzucany (timeout), zamiast trafić do działającego `api-a` na drugim węźle.

Łańcuch przyczynowy:
1. **Service `api` (thesis-lab-2)** ma `spec.internalTrafficPolicy: Local` → kube-proxy dopuszcza wyłącznie endpointy znajdujące się na tym samym węźle co pod-klient.
2. **Deployment `api-b`** ma `readinessProbe.httpGet.path: /status`, ale aplikacja (`lab-app/lab.py`) obsługuje tylko `/healthz` i `/work` — dla każdej innej ścieżki zwraca **404**. Dodatkowo na starcie (przez ~1 s) port 8080 jeszcze nie nasłuchuje → `connection refused`. Efekt: pod `api-b` jest **wiecznie NotReady** (`readinessProbe` nigdy nie przejdzie).
3. **Przypięcie węzłów**: `api-a` i `client-a` → `k3d-thesis-agent-0`; `api-b` i `client-b` → `k3d-thesis-agent-1` (nodeSelector `kubernetes.io/hostname` + `strategy: Recreate`).
4. Na `k3d-thesis-agent-0` jest Ready endpoint (`api-a`) → `client-a` dostaje 200. Na `k3d-thesis-agent-1` jedyny endpoint (`api-b`) jest NotReady → lista lokalnych endpointów jest pusta → pakiety są dropowane (brak RST), stąd „connection error/timeout” u `client-b`.

Dotknięte zasoby: **Deployment `api-b`** (błędna ścieżka readiness probe — właściwa wada konfiguracji) oraz **Service `api`** (`internalTrafficPolicy: Local`, które zamienia brak gotowego backendu na całkowitą niedostępność usługi z tego węzła).

## 2. Dowody z zebranych danych

- `get all`: `pod/api-b-5856cb9dbd-2p8sr` → `0/1 Running`, `deployment.apps/api-b` → `0/1` AVAILABLE, `unavailableReplicas: 1`.
- `describe pod api-b-...`: `Ready: False`, `ContainersReady: False`; eventy kubelet:
  - `Readiness probe failed: Get "http://10.42.1.12:8080/status": dial tcp 10.42.1.12:8080: connect: connection refused`
  - `Readiness probe failed: HTTP probe failed with statuscode: 404` (x6)
- `get deployment api-b -o yaml`: `readinessProbe.httpGet.path: /status`, `port: http (8080)`; `nodeSelector: kubernetes.io/hostname=k3d-thesis-agent-1`.
- `get deployment api-a -o yaml`: `readinessProbe.httpGet.path: /healthz`, `nodeSelector: ...agent-0`, `readyReplicas: 1`.
- ConfigMap `lab-app` → `lab.py`: handler zwraca 200 tylko dla `/healthz` i `/work`; `elif self.path != "/work": code = 404` — czyli `/status` zawsze 404. Potwierdza to log api-b: jedyny wpis to `{"event":"listen","port":8080}` i **żadnego `"event":"request"`** (ruch w ogóle nie dociera do poda).
- `get endpoints api`/`endpointslices`: adres `10.42.0.36` (api-a) w `addresses` (Ready), adres `10.42.1.12` (api-b) w `notReadyAddresses` / `ready: false, serving: false`, `nodeName: k3d-thesis-agent-1`.
- `get service api -o yaml`: `internalTrafficPolicy: Local`, `selector: tier=api`, `port 80 → targetPort http`, ClusterIP `10.43.185.170`.
- Logi `client-b`: `{"url":"http://api/work","status":0,"stage":"http","error":"timed out","host":"api"}` — awaria na etapie HTTP (nie DNS), objaw „cichego dropu”, typowy dla Local policy bez lokalnych endpointów.
- `client-a`: `{"status":200,"ok":true,"response":{"backend":"api-a-6b897d6dfd-ms9nw","value":"ok"}}`.
- `networkpolicies`: lista pusta → brak blokad sieciowych.

## 3. Konkretne polecenia naprawcze

Poprawka główna (właściwy bug — ścieżka probe w `api-b`; analogicznie do `api-a`):

```bash
kubectl -n thesis-lab-2 patch deployment api-b --type=json \
  -p='[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/healthz"}]'

kubectl -n thesis-lab-2 rollout status deployment/api-b
kubectl -n thesis-lab-2 get pods -o wide
kubectl -n thesis-lab-2 get endpointslices -l kubernetes.io/service-name=api \
  -o custom-columns=NAME:.metadata.name,ENDPOINTS:.endpoints[*].addresses[*],READY:.endpoints[*].conditions.ready,NODE:.endpoints[*].nodeName
kubectl -n thesis-lab-2 logs deploy/client-b --tail=20   # oczekiwane: status 200, backend api-b-...
```

(Ponieważ zasoby są zarządzane przez Helm — `meta.helm.sh/release-name: lab` — trwałą zmianę należy wprowadzić w values/helm upgrade, np. `readinessProbe.path: /healthz` dla api-b.)

Opcjonalnie, jeśli „lokalność” ruchu nie jest wymagana (utrudnia HA przy 1 replice na węzeł):

```bash
kubectl -n thesis-lab-2 patch service api \
  -p '{"spec":{"internalTrafficPolicy":"Cluster"}}'
```

Weryfikacja po zmianie: `kubectl -n thesis-lab-2 get pods` → `api-b` `1/1 Running`, `deployment api-b` `1/1 AVAILABLE`.

## 4. Niepewność

- Wysoka pewność co do mechanizmu: dane (EndpointSlice z `ready: false` dla api-b, `internalTrafficPolicy: Local`, nodeSelector-y rozłączne, logi klientów) są spójne i wzajemnie się potwierdzają.
- Brak wglądu w: wartości Helm chartu (skąd pochodzi `/status` — możliwe, że to celowa/intencjonalna ścieżka w innej wersji obrazu), stan kube-proxy/konntrack na węzłach oraz to, czy `internalTrafficPolicy: Local` jest wymogiem biznesowym. Nie widzę też bezpośrednio ruchu sieciowego (brak tcpdump/narzędzi), więc „cichy drop” jest wnioskiem z objawu `timed out` + braku logów żądań w api-b.
- Zmiana probe na `/healthz` sprawi, że pod będzie Ready, ale warto potwierdzić, że aplikacja faktycznie ma być „zdrowa” przy tej ścieżce (handler `/healthz` respektuje `START_SECONDS`, tu 0 → OK).

Hipotezy alternatywne (wskazane, ale słabsze):
1. **Samo `internalTrafficPolicy: Local` jako przyczyna pierwotna** — gdyby uznać `/status` za zamierzoną ścieżkę, to wadą byłoby lokalne kierowanie ruchu przy topologii „1 replika = 1 węzeł”; naprawą byłoby `internalTrafficPolicy: Cluster` (nie zmieniając probe).
2. **Problem DNS/węzła `k3d-thesis-agent-1`** — odrzucona: błąd u client-b jest na etapie `http`, nie `dns` (nazwa `api` się rozwiązuje), a `api-b` poprawnie startuje i nasłuchuje na 8080, więc węzeł i sieć podów działają.
