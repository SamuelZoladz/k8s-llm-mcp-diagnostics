ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Niespójność portu nasłuchiwania w Podzie `api-b` z `targetPort` usługi `api`.**

- Usługa `api` (ClusterIP 10.43.190.210, selector `tier=api`, `port: 80` → **`targetPort: 8080`**) ma w EndpointSlice `api-2wjkb` **oba** Pody jako gotowe (`ready: true`) z **jednym, wspólnym portem 8080**: `10.42.0.39` (`api-a-...`) i `10.42.2.35` (`api-b-...`).
- Tymczasem procesy w Podach nasłuchują na **różnych portach**:
  - `api-a-f77b465f-2frrb` → `PORT=8080` (zgodny z `targetPort`),
  - `api-b-9dd7864d6-4wtzd` → `PORT=9090` (nowa wersja po wdrożeniu zmieniła port; `containerPort: 9090`).
- kube-proxy DNAT-uje ~50% połączeń do `10.42.2.35:8080`, gdzie nikt nie nasłuchuje → jądro odrzuca SYN pakietem RST → `[Errno 111] Connection refused` w kliencie. Pozostałe ~50% trafia do `api-a:8080` → HTTP 200.
- Kluczowe: **readinessProbe używa nazwanego portu `http`** (`port: http`), który w każdym Podzie rozwiązuje się na jego własny `containerPort` (8080 lub 9090). Dlatego probe w `api-b` przechodzi i Pod jest wpisany do EndpointSlice jako w pełni „Ready”, mimo że serwis kieruje na niego ruch na zły port. To klasyczny przypadek, gdzie „wszystkie Pody Running/Ready” nie oznacza poprawnego routingu.

## 2. Dowody z zebranych danych

- `get service api -o yaml`: `ports: [{name: http, port: 80, targetPort: 8080}]`, `selector: {tier: api}`, `sessionAffinity: None`.
- `get endpointslices -o yaml`: jeden wpis portów `port: 8080` dla **obu** endpointów; `conditions.ready: true` dla `api-a-...` (10.42.0.39) i `api-b-...` (10.42.2.35).
- `get pods -o yaml`:
  - `api-a`: `env PORT=8080`, `containerPort: 8080` (name `http`), node `k3d-thesis-agent-0`;
  - `api-b`: `env PORT=9090`, `containerPort: 9090` (name `http`), node `k3d-thesis-server-0`; oba `Ready=True`, `restartCount: 0`.
- Log `api-b`: jedyny wpis to `{"event":"listen","port":9090,...}` — **ani jednego** `event=request`, czyli żadne żądanie HTTP do niego nie dotarło.
- Log `api-a`: same `event=request,"status":200`.
- Log `client-65c775f75d-xhjm7`: naprzemiennie `status: 0, "error":"[Errno 111] Connection refused", "stage":"http", "host":"api"` oraz `status: 200` z `"backend":"api-a-f77b465f-2frrb"` — **każde udane żądanie pochodzi wyłącznie z api-a**, a błędy występują dla ruchu zaadresowanego do api-b:8080.
- Rodzaj błędu (`Connection refused`, nie timeout) potwierdza, że pakiet dociera do Poda `api-b` i jest odrzucany przez stos TCP (brak listenera), a nie blokowany przez sieć/firewall.
- `get networkpolicies`: brak zasobów → wykluczona blokada NetworkPolicy.
- `get events`: jednorazowe `Readiness probe failed: ... 10.42.0.39:8080: connect: connection refused` dotyczy tylko startu `api-a` (proces jeszcze nie wstał) — to nie jest przyczyna utrzymujących się błędów.

## 3. Konkretne polecenia naprawcze

Wariant A (zalecany, spójność wersji) — ujednolicić port aplikacji na 8080 w `api-b`:
```bash
kubectl -n thesis-lab-3 set env deployment/api-b PORT=8080
# w Helm values: ustawić dla api-b ten sam port/containerPort 8080 co api-a i zrobić helm upgrade
kubectl -n thesis-lab-3 rollout status deployment/api-b
kubectl -n thesis-lab-3 get endpointslice -o wide
kubectl -n thesis-lab-3 logs deploy/api-b --tail=20      # powinny pojawić się event=request
kubectl -n thesis-lab-3 logs deploy/client --tail=20     # brak Errno 111
```

Wariant B (jeśli różne porty mają zostać celowo) — użyć **nazwanego** targetPort, aby serwis kierował do portu zadeklarowanego w każdym Podzie:
```bash
kubectl -n thesis-lab-3 patch service api --type merge \
  -p '{"spec":{"ports":[{"name":"http","port":80,"protocol":"TCP","targetPort":"http"}]}}'
kubectl -n thesis-lab-3 get endpointslice -o yaml    # porty per-endpoint: 8080 i 9090
```

Wariant C (szybkie odcięcie wadliwej wersji, przywrócenie 100% sukcesu) — wyłączyć `api-b` z selektora serwisu przez zmianę etykiety:
```bash
kubectl -n thesis-lab-3 label deployment/api-b tier=api-canary --overwrite
# lub zawęzić selektor: kubectl -n thesis-lab-3 patch service api -p '{"spec":{"selector":{"app":"api-a"}}}'
```
(Uwaga: to obejście, nie naprawa — RPS spadnie o połowę; docelowo Wariant A lub B.)

Dodatkowo warto dodać w Helmie kontrolę spójności: readinessProbe na port numeryczny (np. `port: 8080`) albo test CI porównujący `targetPort` z `PORT`/`containerPort` każdego Deploymentu.

## 4. Niepewność

- Nie mam możliwości `exec`/testu połączenia z wnętrza Poda, więc proporcji błędów nie zmierzyłem bezpośrednio — wynika ona z logów klienta i z liczby endpointów (2). Przy `sessionAffinity: None` i nowym połączeniu TCP na każde żądanie rozkład powinien być zbliżony do 50/50, co obserwacja potwierdza.
- Nie widzę historii Rolloutu (wszystkie Deploymenty mają `revision: "1"` w tej instancji klastra), więc „nowa wersja” to `api-b` z `PORT=9090` — wniosek opieram na niespójności konfiguracji, nie na diffie wersji.
- Pewne: `api-b` nie odebrał żadnego żądania i nasłuchuje na 9090 przy targetPort 8080.

**Hipotezy alternatywne (mniej prawdopodobne):**
1. *Chwilowa niedostępność w trakcie rolling update* — `strategy: Recreate` powoduje krótkie okno bez endpointów; wyjaśniałoby pojedyncze błędy na starcie (widoczne w events dla api-a), ale nie utrzymujący się ~50% odsetek przy stabilnych, gotowych Podach.
2. *Błąd rozwiązywania nazw / wielo-adresowy DNS* — kod klienta używa tylko `addresses[0]`, więc przy Service z wieloma A-recordami mógłby wybierać „zły” adres; tu jednak DNS jest prawidłowo przekierowany do jednego ClusterIP, a błąd występuje na warstwie TCP (`Errno 111` wobec `host: api`), co przeczy tej hipotezie.
