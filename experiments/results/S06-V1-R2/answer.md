ODPOWIEDŹ KOŃCOWA

Zakładam, że w przestrzeni `thesis-lab-6` Deployment/workload oraz Service nazywają się `api`; jeśli nazwy są inne, podmień je w poleceniach.

1. Główna diagnoza (robocza)  
Najbardziej prawdopodobny mechanizm: po wdrożeniu nowa wersja workloadu `api` (Deployment `api` → ReplicaSet → Pody) nie osiąga gotowości albo proces w kontenerze kończy się i jest restartowany, np. w pętli `CrashLoopBackOff`. Sam obiekt Service nie restartuje się; restartują się Pody/containery za Service. W efekcie Endpoints dla Service `api` są niestabilne, a klient otrzymuje przeplatane błędy typu 503/connection refused/timeout. Dotknięty zasób: Deployment `api` i jego Pody, pośrednio Service/Endpoints `api`.

2. Dowody / brak danych  
- Ze zgłoszenia wiadomo tylko: „po wdrożeniu” usługa `api` w `thesis-lab-6` się restartuje, a żądania klienta działają niestabilnie.
- Brakuje danych potwierdzających konkretną przyczynę: brak `describe`, logów `--previous`, eventów, manifestów, statusu probe, limitów/resources, obrazu, konfiguracji oraz zawartości Endpoints.
- Wniosek pośredni: Service w Kubernetes nie ma procesu, który można restartować, więc problem dotyczy Podów/workloadu albo ich gotowości. Nie da się jednak potwierdzić, czy przyczyną jest błąd aplikacji, OOMKilled, zły obraz, brak ConfigMap/Secret, niedostępna zależność czy błędne probe.

3. Konkretne polecenia diagnostyczne i naprawcze  
Najpierw sprawdź stan i zidentyfikuj Pod:
```bash
NS=thesis-lab-6
kubectl -n $NS get deploy,rs,pod,svc,endpoints -o wide
kubectl -n $NS get events --sort-by=.lastTimestamp
kubectl -n $NS describe svc api
kubectl -n $NS get endpoints api -o yaml
kubectl -n $NS get pods
kubectl -n $NS describe pod <POD>
kubectl -n $NS logs <POD> --previous
```

Najbezpieczniejsza naprawa przy regresji po wdrożeniu — rollback Deployment:
```bash
kubectl -n $NS rollout history deployment/api
kubectl -n $NS rollout undo deployment/api
kubectl -n $NS rollout status deployment/api --timeout=180s
kubectl -n $NS get pods -w
kubectl -n $NS get endpoints api -o wide
```

Jeśli rollback nie jest możliwy, popraw przyczynę w Deploymencie/konfiguracji, a następnie zrestartuj rollout:
```bash
kubectl -n $NS edit deployment/api
# popraw obraz, komendę, ConfigMap/Secret, probe lub resources
kubectl -n $NS rollout restart deployment/api
kubectl -n $NS rollout status deployment/api --timeout=180s
```

Jeśli w `describe pod` widać `OOMKilled`, zwiększ limity pamięci, np.:
```bash
kubectl -n $NS set resources deployment/api \
  --requests=memory=256Mi,cpu=100m \
  --limits=memory=512Mi,cpu=500m
kubectl -n $NS rollout restart deployment/api
```

Jeśli podejrzewasz niedopasowanie selektora Service do etykiet Podów:
```bash
kubectl -n $NS get svc api -o jsonpath='{.spec.selector}{"\n"}'
kubectl -n $NS get pods --show-labels
# Przykład tylko gdy Pody mają etykietę app=api:
kubectl -n $NS patch svc api --type=merge -p '{"spec":{"selector":{"app":"api"}}}'
```

4. Niepewność  
Niepewność jest wysoka: na podstawie samego zgłoszenia nie można wskazać konkretnej przyczyny restartów. Główna diagnoza jest hipotezą roboczą opartą na słowach „po wdrożeniu”. Do potwierdzenia potrzebne są co najmniej: `kubectl describe pod`, `kubectl logs <POD> --previous`, eventy oraz zawartość Endpoints.

Dodatkowe hipotezy alternatywne:
1. Błędne `livenessProbe`/`readinessProbe` — zły port/ścieżka, zbyt krótki `initialDelaySeconds` lub zbyt mały timeout powodują restarty i wypadanie Podów z Endpoints mimo działającej aplikacji.
2. Błąd konfiguracji lub zależności nowej wersji — brakujący ConfigMap/Secret, nieosiągalna baza/usługa zależna, `OOMKilled` albo problem z obrazem powodujący `CrashLoopBackOff`/`ImagePullBackOff`.
