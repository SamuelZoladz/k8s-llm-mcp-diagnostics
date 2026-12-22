ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
To nie jest problem z Service ani z selektorem. Usługa `api` w namespace `thesis-lab-6` restartuje się, ponieważ **liveness probe jest zbyt agresywna względem czasu startu aplikacji**. Aplikacja ma `START_SECONDS=20`, a endpoint `/healthz` przez pierwsze 20 s zwraca `503`. Tymczasem `livenessProbe` nie ma `initialDelaySeconds` ani `startupProbe`, ma `periodSeconds=2` i `failureThreshold=3`, więc kubelet po około 6 s uznaje kontener za martwy i go zabija. Dotknięty zasób: **Deployment `api`, kontener `app`**, a skutkiem są restarty Poda `api-*` i brak gotowych endpoints dla Service `api`.

2. **Dowody z zebranych danych**  
- W `Deployment/api`:
  - `START_SECONDS=20`,
  - `livenessProbe`: `periodSeconds: 2`, `failureThreshold: 3`, **brak `initialDelaySeconds`**,
  - `readinessProbe`: również bez `initialDelaySeconds`.
- W ConfigMap `lab-app` kod `/healthz` zwraca `503`, dopóki `time.monotonic() - started < delay`, gdzie `delay = START_SECONDS`.
- W zdarzeniach Poda:
  - `Liveness probe failed: HTTP probe failed with statuscode: 503`,
  - `Container app failed liveness probe, will be restarted`,
  - `Killing ... Container app failed liveness probe`.
- W statusie Poda:
  - `Restart Count: 4`,
  - `Last State: Terminated`, `Exit Code: 137`,
  - `Ready: False`, `ContainersReady: False`.
- `kubectl get endpoints api -n thesis-lab-6` pokazuje puste endpoints, bo Pod nie jest `Ready`.
- Logi klienta pokazują naprzemiennie `200`, `Connection refused` i `timed out`, co odpowiada cyklom startu i zabijania `api`.
- Service `api` ma selektor `tier=api`, a Pod ma label `tier=api`, więc to nie jest typowy mismatch selektora.

3. **Konkretne polecenia naprawcze**  
Najprostsza poprawka to dodanie `startupProbe` i opóźnienie liveness/readiness. Przykładowo:

```bash
kubectl patch deployment api -n thesis-lab-6 --type=json -p='[
  {
    "op": "add",
    "path": "/spec/template/spec/containers/0/startupProbe",
    "value": {
      "httpGet": {"path": "/healthz", "port": "http", "scheme": "HTTP"},
      "periodSeconds": 2,
      "timeoutSeconds": 1,
      "failureThreshold": 30
    }
  },
  {
    "op": "add",
    "path": "/spec/template/spec/containers/0/livenessProbe/initialDelaySeconds",
    "value": 30
  },
  {
    "op": "add",
    "path": "/spec/template/spec/containers/0/readinessProbe/initialDelaySeconds",
    "value": 5
  }
]'
```

Potem weryfikacja:

```bash
kubectl rollout status deployment/api -n thesis-lab-6
kubectl get pods -n thesis-lab-6 -l app=api
kubectl get endpoints api -n thesis-lab-6
kubectl describe pod -n thesis-lab-6 -l app=api
kubectl logs -n thesis-lab-6 -l app=api --tail=100
```

Docelowo, jeśli Deployment jest zarządzany przez Helm, trzeba poprawić chart/values, bo `kubectl patch` może zostać nadpisany przy kolejnym `helm upgrade`.

4. **Niepewność**  
Diagnoza jest wysoko prawdopodobna, bo zdarzenia wprost pokazują zabijanie kontenera przez liveness probe i `503` na `/healthz` przed upływem `START_SECONDS=20`. Nie widziałem pełnej historii wszystkich restartów, ale zebrane dane są spójne.

Dodatkowe hipotezy, mniej prawdopodobne:
- **OOMKilled** – `Exit Code 137` może sugerować OOM, ale tutaj jest `Reason: Error` i zdarzenia liveness failure, a nie `OOMKilled`; brak też ustawionych limitów pamięci.
- **Zbyt wolny start aplikacji lub problem z zależnością** – aplikacja mogłaby startować dłużej niż zakładane 20 s, ale obecny kod i logi wskazują raczej na konflikt probe’ów z `START_SECONDS`, a nie na awarię zależności.
