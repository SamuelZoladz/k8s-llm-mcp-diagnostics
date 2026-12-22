ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Niesprawdzony „warm-up" aplikacji kontra agresywne sondy kubeleta w Deploymencie `api` (namespace `thesis-lab-6`) — pętla restartów kontenera z powodu livenessProbe.**

Mechanizm: aplikacja (`/app/lab.py`, montowana z ConfigMap `lab-app`) celowo zwraca **HTTP 503 na `/healthz`** aż do upływu `START_SECONDS=20` od startu procesu (`if time.monotonic() - started < delay: code = 503`). Tymczasem w Deploymencie `api` obie sondy mają **`initialDelaySeconds: 0`** (brak też `startupProbe`), `periodSeconds: 2`, `failureThreshold: 3`. Kubelet uznaje więc kontener za martwy, zanim aplikacja zdąży „dojrzeć", i zabija go (SIGKILL / exit 137). Po restarcie licznik `started` biegnie od zera → sytuacja się powtarza → **CrashLoop w pętli ~20 s**.

Skutek uboczny: `readinessProbe` też zwraca 503, więc pod nie trafia do gotowych endpointów (`EndpointSlice.api` ma `ready: false`, `serving: false`) → **`Service/api` nie ma gotowych endpointów** → klient łączący się do `http://api/work` dostaje `ECONNREFUSED` / timeouts. Dodatkowo `strategy: Recreate` i `replicas: 1` powodują, że każde zatrzymanie = pełna przerwa w dostępności (brak redundancji).

## 2. Dowody z zebranych danych

- `describe pod api-fc9dc649d-h4742`: `Liveness: http-get http://:http/healthz delay=0s timeout=1s period=2s failureThreshold=3`, `Readiness: ... delay=0s`, env `START_SECONDS: 20`.
- Eventy poda: `Warning Unhealthy ... Liveness probe failed: HTTP probe failed with statuscode: 503`, następnie `Normal Killing ... Container app failed liveness probe, will be restarted`, oraz `Readiness probe failed: HTTP probe failed with statuscode: 503`.
- `status.containerStatuses`: `restartCount: 1`, `lastState.terminated: exitCode: 137, reason: Error, startedAt 13:51:44, finishedAt 13:52:19`; bieżący stan `0/1 Running, RESTARTS 1 (9s ago)` — restart się zapętla.
- Log aplikacji: tylko jedna linia `{"event": "listen", "port": 8080, "upstream": "", "startup_seconds": 20}` — proces startuje poprawnie, nie ma błędu aplikacji; `upstream` jest pusty, więc `/work` zwraca lokalnie `{"value": "ok"}` (brak zależności zewnętrznej).
- Kod z ConfigMap `lab-app` (`lab.py`): `/healthz` → 503 przez pierwsze `START_SECONDS`; `/work` → 200 z `value`. Potwierdza, że 503 to celowy „warm-up", nie awaria.
- `Deployment/api` (YAML): `replicas: 1`, `strategy: Recreate`, brak `startupProbe`, brak `initialDelaySeconds`, puste `resources: {}`.
- `Endpoints/api`: pod `10.42.0.48` wyłącznie w `notReadyAddresses`; `EndpointSlice api-zm44p`: `ready: false, serving: false`.
- Logi klienta: seria `status: 0, {"error": "[Errno 111] Connection refused", "host": "api"}` przeplatana `{"error": "timed out"}`, z krótkim okienkiem sukcesu `status: 200, ok: true, {"backend": "api-fc9dc649d-h4742", "value": "ok"}` — dokładnie wtedy, gdy pod na chwilę stał się Ready. Potem znów błędy (po zabiciu kontenera).
- Brak `NetworkPolicy` i `ResourceQuota` w namespace; selektor `Service/api` (`tier=api`) zgadza się z etykietą poda → ruch sieciowy i DNS są sprawne, problem jest wyłącznie w gotowości poda.

## 3. Polecenia naprawcze

Najpierw (jeśli release jest z Helma — widać adnotacje `meta.helm.sh/release-name: lab`) popraw wartości w `values.yaml` release'u `lab`, potem `helm upgrade`. Doraźnie:

```bash
kubectl -n thesis-lab-6 patch deployment api --type=strategic -p '
spec:
  template:
    spec:
      containers:
      - name: app
        startupProbe:
          httpGet: {path: /healthz, port: http}
          periodSeconds: 2
          failureThreshold: 30        # 30 x 2 s = 60 s > START_SECONDS=20
        livenessProbe:
          httpGet: {path: /healthz, port: http}
          initialDelaySeconds: 20     # min. tyle, ile trwa warm-up
          periodSeconds: 5
          timeoutSeconds: 2
          failureThreshold: 3
        readinessProbe:
          httpGet: {path: /healthz, port: http}
          initialDelaySeconds: 5
          periodSeconds: 2
          timeoutSeconds: 2
          failureThreshold: 3
'
```

Weryfikacja:

```bash
kubectl -n thesis-lab-6 rollout status deployment/api --timeout=180s
kubectl -n thesis-lab-6 get pods -w
kubectl -n thesis-lab-6 get endpointslices
kubectl -n thesis-lab-6 logs deploy/api --tail=20
kubectl -n thesis-lab-6 logs deploy/client --tail=10   # oczekiwane status:200, ok:true
```

Opcjonalnie (utwardzenie): `replicas: 2` + `strategy: RollingUpdate` zamiast `Recreate`, oraz `resources.requests/limits` (obecnie `BestEffort`) — ale to nie usuwa przyczyny, tylko skraca przestój.

Alternatywa „szybka, ale mniej poprawna": obniżenie `START_SECONDS` do wartości ≤ ~4 s (np. `0`) w Deploymencie `api` — usuwa 503 z `/healthz`, lecz zaciera sensowny warm-up; sondy i tak warto naprawić.

## 4. Niepewność

- Nie widzę wartości z `values.yaml` Helm chartu ani historii `helm upgrade` — nie mogę potwierdzić, czy `START_SECONDS: 20` i sondy zostały rozjechane w tej właśnie zmianie (np. wydłużenie warm-upu bez aktualizacji sond). To najbardziej prawdopodobny scenariusz „po wdrożeniu", ale nieudowodniony bez historii rewizji.
- Arytmetyka czasowa nie zgadza się idealnie: przy `delay=0`, `period=2`, `failureThreshold=3` zabicie powinno nastąpić po ~6 s, a w danych kontener żył ~35 s (13:51:44 → 13:52:19). Może to wynikać z ziarnistości/opóźnień symulacji lub dodatkowego zachowania kubeleta; kierunek wniosku pozostaje jednoznaczny (eventy wprost mówią o zabiciu przez liveness, exit 137, `restartCount: 1`, pod `0/1`).
- Nie obserwowałem pełnego, wielokrotnego cyklu (tylko 1 restart w oknie zbierania danych); „pętla" wnioskowana jest z mechanizmu (licznik warm-upu resetuje się przy każdym restarcie) i z potwierdzonego restartu.

**Hipotezy alternatywne (odrzucone):**
1. **OOMKill** — `exitCode: 137` mógłby sugerować OOM, ale brak zdarzeń `OOMKilled`, kontener ma `resources: {}` (BestEffort, brak limitu do przekroczenia), a `lastState.terminated.reason` = `Error` (nie `OOMKilled`); eventy jednoznacznie wskazują liveness probe.
2. **Sieć/DNS lub NetworkPolicy** — część błędów klienta to `timed out`, co bywa objawem DROP-ów; jednak w namespace **nie ma** żadnej NetworkPolicy, a klient poprawnie rozwiązuje nazwę `api` (błąd dotyczy połączenia, nie DNS, `stage: "http"`). Timeouty przeplatają się z `Connection refused` i znikają dokładnie wtedy, gdy pod jest Ready — to klasyczny objaw usługi bez gotowych endpointów, nie blokady sieciowej.
