ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza (mechanizm i dotknięty zasób)

Dotknięty zasób: `Deployment/api` w namespace `thesis-lab-6` (kontener `app`), a w konsekwencji `Service/api` i klient.

Mechanizm: Aplikacja w `lab.py` jest zaprojektowana tak, że przez pierwsze `START_SECONDS=20` sekund od startu zwraca `503` na `/healthz` (`if time.monotonic() - started < delay: code = 503`). Tymczasem `livenessProbe` w Deploymencie nie ma `initialDelaySeconds`/`startupProbe`, ma `periodSeconds=2` i `failureThreshold=3`. Oznacza to, że kubelet uznaje kontener za „martwy” po ok. 6 sekundach nieudanych sond (3 × 2 s), czyli znacznie wcześniej niż kończy się 20-sekundowy start aplikacji. Kubelet zabija kontener (SIGKILL, exit code 137), ten startuje od nowa, znowu przez 20 s zwraca 503, znowu jest zabijany — powstaje pętla restartów. W efekcie pod API nigdy nie osiąga trwałej gotowości, `Service/api` okresowo nie ma gotowych endpoints, a klient dostaje `Connection refused`/timeout.

2. Dowody z zebranych danych

- `kubectl describe pod api-fc9dc649d-zt9lj`:
  - `Liveness: http-get http://:http/healthz delay=0s timeout=1s period=2s successThreshold=1 failureThreshold=3`
  - `Last State: Terminated, Reason: Error, Exit Code: 137`
  - `Restart Count: 3` (później w `get pods` już `4`, w `get pod -o yaml` `restartCount: 6`)
  - Eventy: `Liveness probe failed: HTTP probe failed with statuscode: 503`, `Container app failed liveness probe, will be restarted`, `Readiness probe failed: ... connection refused / 503`.
- `kubectl get deployment api -o yaml`: brak `initialDelaySeconds` i brak `startupProbe`; `livenessProbe.periodSeconds=2`, `failureThreshold=3`; `START_SECONDS=20`.
- `kubectl get configmap lab-app -o yaml` (kod `server()`): `/healthz` zwraca 503 dopóki `time.monotonic() - started < delay`, gdzie `delay = int(os.getenv("START_SECONDS", "0"))` = 20. Po 20 s zwraca 200.
- Logi aplikacji: `{"event": "listen", ..., "startup_seconds": 20}` — potwierdza 20-sekundowy okres startowy.
- Logi klienta: seria `Connection refused` / `timed out` przeplatana chwilowymi `200 ok` — dokładnie w rytmie restartów API.
- `kubectl get pods`: `api-fc9dc649d-zt9lj READY 0/1, RESTARTS 4`, `Deployment Available: False (MinimumReplicasUnavailable)`.
- Wykluczenie OOM: `Reason: Error`, a nie `OOMKilled`; brak `resources.limits` (QoS BestEffort).
- Wykluczenie problemu z Service/endpointami: `Endpoints/api` poprawnie wskazuje `10.42.2.89:8080` gdy pod jest gotowy; `NetworkPolicy` brak.

3. Konkretne polecenia naprawcze

Najlepsze rozwiązanie: dodać `startupProbe` (wtedy liveness/readiness nie startują, dopóki startupProbe się nie powiedzie) albo ustawić `initialDelaySeconds` na liveness ≥ 25 s. Poniżej wariant doraźny przez `kubectl patch` (do natychmiastowego przywrócenia działania) oraz docelowy przez Helm (bo zasób jest zarządzany przez release `lab`).

Doraźnie — dodać `startupProbe` do kontenera `app`:

```bash
kubectl patch deployment api -n thesis-lab-6 --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"app","startupProbe":{"httpGet":{"path":"/healthz","port":"http"},"periodSeconds":2,"failureThreshold":30,"timeoutSeconds":1}}]}}}}'
```

Alternatywa doraźna — opóźnić liveness/readiness:

```bash
kubectl patch deployment api -n thesis-lab-6 --type=json -p='[
  {"op":"add","path":"/spec/template/spec/containers/0/livenessProbe/initialDelaySeconds","value":25},
  {"op":"add","path":"/spec/template/spec/containers/0/readinessProbe/initialDelaySeconds","value":5}
]'
```

Docelowo — poprawić chart Helm (values.yaml), aby był w nim `startupProbe` lub `livenessProbe.initialDelaySeconds >= START_SECONDS + zapas` (np. 25–30 s), a następnie:

```bash
helm upgrade lab <chart> -n thesis-lab-6 -f values.yaml
```

Weryfikacja po naprawie (tylko odczyt):

```bash
kubectl get pods -n thesis-lab-6 -o wide -w
kubectl describe pod -n thesis-lab-6 -l app=api
kubectl get endpoints api -n thesis-lab-6
kubectl logs -n thesis-lab-6 deploy/api --tail=50
```

4. Niepewność i hipotezy alternatywne

Niepewność: wniosek opiera się na zgodności kodu `/healthz` (`503` przez `START_SECONDS=20`) z parametrami sond (`3 × 2 s = 6 s`). Nie widzieliśmy jeszcze stanu po pełnych 20 s bez restartu, ale sam kod gwarantuje, że po 20 s `/healthz` zwraca 200 — więc po dodaniu `startupProbe`/`initialDelaySeconds` pętla powinna zniknąć. Nie da się jednak w 100% wykluczyć, że po 20 s pojawi się inny błąd (np. w `/work` przy `UPSTREAM`/`SQLITE_PATH`), bo w tej konfiguracji te ścieżki nie są używane.

Hipoteza alternatywna 1 (mało prawdopodobna): „Restart z powodu OOM”. Wykluczona przez `Reason: Error`/exit 137 (SIGKILL od kubeleta po nieudanej liveness), brak limitów pamięci i brak `OOMKilled` w eventach. Gdyby jednak po naprawie nadal występowały restarty, warto sprawdzić `kubectl describe pod` pod kątem `OOMKilled` i ewentualnie dodać `resources.requests/limits`.

Hipoteza alternatywna 2: „Niestabilność wyłącznie z powodu readiness bez initialDelay, a nie liveness”. Readiness z `failureThreshold=3` tylko wyłącza pod z endpoints na czas startu — nie zabija kontenera i nie powodowałaby pętli restartów. To, co widzimy (exit 137, `Restart Count` rosnące, `Killing ... failed liveness probe`), wskazuje jednoznacznie na liveness jako mechanizm restartów; readiness jest tu skutkiem ubocznym i dodatkowo pogarsza dostępność w trakcie restartów.
