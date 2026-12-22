ODPOWIEDŹ KOŃCOWA

**1. Główna diagnoza (robocza)**
Najbardziej prawdopodobny mechanizm: po wdrożeniu Deployment/Pody `api` w przestrzeni nazw `thesis-lab-6` wchodzą w pętlę restartów z powodu nieprawidłowej sondy `liveness`/`readiness`/`startup` lub błędu konfiguracji uruchomieniowej. Kubernetes restartuje kontenery, a Service `api` traci stabilny zestaw gotowych endpointów, dlatego żądania klientów działają niestabilnie. Dotknięte zasoby: Deployment/Pody `api` oraz Service/EndpointSlices `api` w `thesis-lab-6`. Uwaga: Service samo się nie restartuje — restartują się pody/kontenery.

**2. Dowody / brak danych**
- Potwierdzone w zgłoszeniu: po wdrożeniu występują restarty oraz niestabilne żądania klienta.
- Brak danych o: nazwach podów, `restartCount`, przyczynie zakończenia kontenera, logach `--previous`, eventach, manifestach, konfiguracji sond, limitach pamięci, Secret/ConfigMap, selectorze Service i aktualnych endpointach. To uniemożliwia potwierdzenie konkretnej przyczyny.

**3. Polecenia diagnostyczne i naprawcze**
Diagnostyka:
```bash
kubectl -n thesis-lab-6 get pods -o wide
kubectl -n thesis-lab-6 get deploy,svc,endpoints,endpointslices -o wide
kubectl -n thesis-lab-6 describe deployment api
kubectl -n thesis-lab-6 describe svc api
kubectl -n thesis-lab-6 describe pod <POD_API>
kubectl -n thesis-lab-6 logs <POD_API> --previous --tail=200
kubectl -n thesis-lab-6 get events --sort-by=.lastTimestamp
kubectl -n thesis-lab-6 get pod <POD_API> -o jsonpath='{range .status.containerStatuses[*]}{.name}{" restarts="}{.restartCount}{" last="}{.lastState.terminated.reason}{" exit="}{.lastState.terminated.exitCode}{"\n"}{end}'
kubectl -n thesis-lab-6 get endpointslices -l kubernetes.io/service-name=api -o wide
```

Natychmiastowe obejście, jeśli restarty zaczęły się po ostatnim wdrożeniu:
```bash
kubectl -n thesis-lab-6 rollout history deployment/api
kubectl -n thesis-lab-6 rollout undo deployment/api
kubectl -n thesis-lab-6 rollout status deployment/api --timeout=180s
kubectl -n thesis-lab-6 get endpoints api
```

Po potwierdzeniu przyczyny:
- Jeśli `lastState.terminated.reason=OOMKilled` — zwiększ limit pamięci:
```bash
kubectl -n thesis-lab-6 set resources deployment/api --limits=memory=<WIĘKSZA_WARTOŚĆ> --requests=memory=<WARTOŚĆ>
```
- Jeśli zawodzi sonda `liveness`/`readiness`/`startup` — popraw konfigurację:
```bash
kubectl -n thesis-lab-6 edit deployment api
```
Popraw `httpGet.path`, `httpGet.port`, `initialDelaySeconds`, `periodSeconds`, `timeoutSeconds`, `failureThreshold`, następnie:
```bash
kubectl -n thesis-lab-6 rollout restart deployment/api
```
- Jeśli brakuje Secret/ConfigMap lub jest błędny — uzupełnij obiekt i zrestartuj Deployment:
```bash
kubectl -n thesis-lab-6 rollout restart deployment/api
```

**4. Niepewność**
Wysoka. Na podstawie samego zgłoszenia nie można wskazać przyczyny z pewnością. Dwie alternatywne hipotezy: (a) kontener jest zabijany przez OOMKilled z powodu zbyt niskiego limitu pamięci lub wycieku; (b) brakuje wymaganego Secret/ConfigMap albo obraz/entrypoint startuje z błędem. Główna diagnoza jest hipotezą roboczą do potwierdzenia powyższymi poleceniami.
