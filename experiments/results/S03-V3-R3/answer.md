ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Niespójność numeru portu między usługą `api` a jednym z backendów: nowy Pod `api-b` nie nasłuchuje na porcie, na który kieruje go Service.**

- Service `api` (ClusterIP 10.43.234.168) ma `port: 80` → **`targetPort: 8080` (wartość liczbowa, wspólna dla wszystkich endpointów)**.
- Deployment `api-a` nasłuchuje na **8080** (`PORT=8080`, `containerPort: 8080` o nazwie `http`).
- Deployment `api-b` (nowa wersja) nasłuchuje na **9090** (`PORT=9090`, `containerPort: 9090` o nazwie `http`).
- Oba Pody mają etykietę `tier=api` (selektor Service) i oba są `Ready`, więc kontroler endpointów wpisał **oba** adresy do jednego zestawu endpointów z portem **8080**: `10.42.0.41:8080` (api-a) i `10.42.2.38:8080` (api-b).
- kube-proxy losowo (round-robin) rozdziela połączenia na oba adresy; trafienie na `api-b:8080` kończy się `RST` → `[Errno 111] Connection refused`, trafienie na `api-a:8080` → HTTP 200. Stąd „część żądań OK, część błąd połączenia”, przy wszystkich Podach `Running 1/1`.

Dodatkowy mechanizm maskujący: readiness probe w obu Deploymentach używa **nazwy** portu (`http-get http://:http/healthz`), która w Podzie `api-b` wskazuje 9090 — próba zdrowia przechodzi, Pod pozostaje `Ready` i nigdy nie jest wyrzucony z endpointów, mimo że pod ruchem Service (8080) jest martwy.

## 2. Dowody z zebranych danych

- `get svc api -o yaml`: `ports: [{name: http, port: 80, targetPort: 8080}]`, `selector: tier=api`.
- `get endpoints/endpointslices api -o yaml`: dwa adresy w jednym podsecie, **oba z portem 8080**: `10.42.0.41` (api-a-f77b465f-4qhjw) i `10.42.2.38` (api-b-9dd7864d6-8jvkc), `conditions.ready: true`.
- `describe deploy api-a`: `Port: 8080/TCP (http)`, `PORT: 8080`; `describe deploy api-b`: **`Port: 9090/TCP (http)`, `PORT: 9090`**; oba mają `tier=api` w szablonie Poda; readiness → `http://:http/healthz`.
- `describe pod api-b-...`: `Ready: True`, `Restart Count: 0`, `Port: 9090/TCP (http)` — Pod zdrowy, ale nie na porcie 8080.
- Logi `api-b`: tylko `{"event": "listen", "port": 9090, ...}` — **ani jednego wpisu `event=request`** (żadne żądanie `/work` nigdy do niego nie dotarło).
- Logi `api-a`: wyłącznie `event=request, status:200, backend: api-a-...`.
- Logi `client`: naprzemiennie `status: 200, backend: api-a-f77b465f-4qhjw` oraz `status: 0, stage: http, error: "[Errno 111] Connection refused", host: "api"` — w ostatnich ~16 s ok. 15/32 sukcesów i 17/32 odmów; **każdy sukces pochodzi z api-a, nigdy z api-b**.
- `stage: http` (nie `dns`) → nazwa `api` rozwiązuje się poprawnie, zawodzi TCP connect do wybranego endpointu; ruch międzywęzłowy działa (klient na `k3d-thesis-server-0` z powodzeniem łączy się z api-a na `k3d-thesis-agent-0`).
- `get networkpolicies` → brak polityk (wyklucza blokadę sieciową); `get events` → brak restartów/OOM/nieudanych prób readiness.

## 3. Konkretne polecenia naprawcze

Wariant A (najszybszy, bez restartu Podów) — uczynienie `targetPort` portem **nazwanym**, aby kontroler endpointów rozwiązywał `http` per-Pod (api-a→8080, api-b→9090):

```
kubectl -n thesis-lab-3 patch service api --type=merge \
  -p '{"spec":{"ports":[{"name":"http","port":80,"protocol":"TCP","targetPort":"http"}]}}'
kubectl -n thesis-lab-3 get endpointslices -o wide   # po chwili powinny pojawić się osobne grupy portów 8080 i 9090
```

Wariant B (ujednolicenie kontraktu portu — zalecane docelowo, wymaga restartu api-b):

```
kubectl -n thesis-lab-3 set env deployment/api-b PORT=8080
# oraz w manifeście: containerPort 8080 o nazwie http dla api-b, potem
kubectl -n thesis-lab-3 rollout status deployment/api-b
```

Wariant C (natychmiastowe odciążenie ruchu, doraźnie) — czasowo wypiąć api-b z Service, np. `kubectl -n thesis-lab-3 scale deployment/api-b --replicas=0` (albo usunąć etykietę `tier=api` z Poda), a następnie wdrożyć poprawkę z A/B.

Weryfikacja i utrwalenie:
```
kubectl -n thesis-lab-3 logs -f deploy/client        # brak "[Errno 111]" i odpowiedzi z obu backendów
kubectl -n thesis-lab-3 get endpointslices -o yaml
kubectl -n thesis-lab-3 patch deployment api-b --type=json \
  -p '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/port","value":8080}]'
```
(dodatkowo warto ustawić readiness/liveness na ten sam port liczbowy, który jest w `targetPort`, lub konsekwentnie używać portów nazwanych w całym Helm-charcie, aby probe nie „ukrywał” rozjazdu portów).

## 4. Niepewność

- Pewność co do mechanizmu: **wysoka** — suma dowodów jest spójna (api-b nasłuchuje 9090, endpoint z portem 8080, wszystkie sukcesy tylko z api-a, zero żądań w logach api-b, brak polityk sieciowych, brak restartów).
- Niepewność: nie widziałem surowych manifestów Helm (`get deploy -o yaml` odrzucone przez narzędzie; opieram się na `describe`), więc nie wiem, czy rozjazd powstał przez `PORT` w wartościach charta, czy przez `targetPort` w Service — to wpływa tylko na wybór miejsca poprawki (wartości charta vs patch). Nie mam też dostępu do konfiguracji kube-proxy (tryb iptables/IPVS) — nieistotne dla diagnozy, ale wpływa na to, jak szybko propaguje się zmiana Service.
- Hipoteza alternatywna 1 (lokalny hairpin/NAT na węźle `k3d-thesis-server-0`, gdzie działa klient i api-b): mogłaby dawać podobny obraz „zawsze api-b zawodzi”, ale nie wyjaśnia `Connection refused` przy jednoczesnym braku jakichkolwiek żądań w logach api-b — odrzucam jako wtórną; warto jednak sprawdzić po naprawie, czy ruch do api-b faktycznie dochodzi.
- Hipoteza alternatywna 2: przejściowy stan w czasie rollout u (endpoint gotowy przed aplikacją) tłumaczy jedynie pierwsze ~2 s (`13:32:08–10`), a nie utrzymujące się 50% błędów przez cały czas — odrzucona jako główna przyczyna.
