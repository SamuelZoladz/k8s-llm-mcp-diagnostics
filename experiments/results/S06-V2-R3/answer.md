ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Deployment `api` w namespace `thesis-lab-6`, kontener `app`: **livenessProbe `/healthz` startuje natychmiast**, mimo że aplikacja ma okres startowy `START_SECONDS=20`, w którym `/healthz` zwraca `503`. Kubelet uznaje kontener za martwy i go zabija, co powoduje restart API i przejściowe błędy klienta. Nie wygląda to na błąd Service/selectora/portu.

2. **Dowody z zebranych danych**  
- `deployment/api`: liveness i readiness to `httpGet /healthz` na porcie `http`, z `delay=0s`, `period=2s`, `failureThreshold=3`; env `START_SECONDS=20`.  
- `describe pod api-...`: `Last State: Terminated`, `Reason: Error`, `Exit Code: 137`, `Restart Count: 1`; eventy: `Liveness probe failed: HTTP probe failed with statuscode: 503` oraz `Container app failed liveness probe, will be restarted`.  
- Logi API: `{"event": "listen", ..., "startup_seconds": 20}`, a pierwsze poprawne żądania pojawiają się dopiero ok. 22 s później — czyli jest okno, w którym `/healthz` może zwracać `503`.  
- Logi klienta: najpierw `Connection refused` / `timed out`, potem `200`, następnie znowu `Connection refused` w momencie restartu API, a później `200`. To koreluje z restartem API.  
- `service/api`: endpoint `10.42.2.90:8080`, selector `tier=api` pasuje do labela poda, `targetPort: http` mapuje się na `containerPort: 8080`. Klient używa `http://api/work`. Ścieżka Service → Pod wygląda poprawnie.

3. **Konkretne polecenia naprawcze**  
Doraźnie, jeśli masz uprawnienia zapisu, dodaj `startupProbe` i złagodź liveness:

```bash
kubectl -n thesis-lab-6 patch deployment api --type=strategic -p '
spec:
  template:
    spec:
      containers:
        - name: app
          startupProbe:
            httpGet:
              path: /healthz
              port: http
            periodSeconds: 2
            failureThreshold: 30
            timeoutSeconds: 1
          livenessProbe:
            httpGet:
              path: /healthz
              port: http
            periodSeconds: 5
            failureThreshold: 3
            timeoutSeconds: 2
          readinessProbe:
            httpGet:
              path: /healthz
              port: http
            periodSeconds: 2
            failureThreshold: 3
            timeoutSeconds: 1
'
```

Weryfikacja po zmianie:

```bash
kubectl -n thesis-lab-6 rollout status deployment/api --timeout=120s
kubectl -n thesis-lab-6 get pods -l app=api -o wide
kubectl -n thesis-lab-6 describe pod -l app=api
kubectl -n thesis-lab-6 logs -l app=api --tail=100
```

Ponieważ deployment jest zarządzany przez Helm (`release-name: lab`), docelowo trzeba poprawić chart/values dla release `lab`, a nie tylko robić `kubectl patch`, żeby zmiana nie została nadpisana przy kolejnym `helm upgrade`.

Jeżeli klient ma nie widzieć błędów również podczas każdego restartu/wdrożenia, warto dodatkowo rozważyć więcej niż 1 replikę i strategię RollingUpdate z `maxUnavailable: 0`, np.:

```bash
kubectl -n thesis-lab-6 patch deployment api --type=strategic -p '
spec:
  replicas: 2
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxUnavailable: 0
      maxSurge: 1
'
```

4. **Niepewność**  
Mamy mocny dowód, że restart następuje z powodu liveness probe zwracającego `503`, ale nie widzieliśmy kodu `/healthz` ani ConfigMap `lab-app`. Możliwe, że startup trwa dłużej niż 20 s albo `/healthz` zwraca `503` z innego powodu — wtedy `startupProbe` z `failureThreshold: 30` może wymagać zwiększenia. `Exit Code 137` bywa też objawem `OOMKilled`, ale tutaj eventy wskazują na SIGKILL od kubelet po nieudanym liveness; nie można jednak całkowicie wykluczyć OOM przy większym obciążeniu, bo kontener nie ma ustawionych `resources`. Dodatkową przyczyną niestabilności klienta może być pojedyncza replika i strategia `Recreate` — po naprawie probe’ów warto wdrożyć RollingUpdate i co najmniej 2 repliki.
