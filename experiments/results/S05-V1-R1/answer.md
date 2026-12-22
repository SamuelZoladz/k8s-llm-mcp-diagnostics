ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobnie **Deployment `api` w przestrzeni `thesis-lab-5` nie może zakończyć RollingUpdate, ponieważ nowe repliki v2 nie osiągają stanu `Ready` i nie trafiają do Endpoints**. Ruch nadal obsługuje stary ReplicaSet v1, dlatego klient w `thesis-lab-5-peer` widzi HTTP 200. Konkretny mechanizm do potwierdzenia: **nieudana `readinessProbe` dla v2** (zły port/ścieżka, zbyt krótki `initialDelaySeconds`, aplikacja v2 niegotowa) albo kontener v2 nie startuje. Dotknięte zasoby: `deployment/api`, nowy `ReplicaSet`/Pody v2; `Service api`/Endpoints nadal wskazują na v1.

2. **Dowody / brak danych**  
- HTTP 200 z przestrzeni `thesis-lab-5-peer` dowodzi tylko, że istnieje działający endpoint — najpewniej stara wersja v1.  
- „Wdrożenie utknęło” wskazuje, że Kubernetes nie uzyskał gotowych nowych replik, więc nie usuwa starych podów.  
- **Brakuje bezpośrednich danych**: nie znamy statusów Podów, eventów, logów, wyników probe’ów, obrazu, limitów zasobów ani stanu `spec.paused`. Nie da się jednoznacznie wskazać dokładnej przyczyny bez sprawdzenia klastra.

3. **Polecenia naprawcze / weryfikacyjne**  
Najpierw potwierdź, co blokuje rollout:

```bash
kubectl -n thesis-lab-5 get deploy/api -o jsonpath='{.spec.paused}{"\n"}'
kubectl -n thesis-lab-5 rollout status deployment/api --timeout=30s
kubectl -n thesis-lab-5 get rs,pods -l app=api -o wide
kubectl -n thesis-lab-5 describe deployment/api
kubectl -n thesis-lab-5 describe pods -l app=api
kubectl -n thesis-lab-5 logs -l app=api --all-containers --tail=100
kubectl -n thesis-lab-5 get events --sort-by=.lastTimestamp
kubectl -n thesis-lab-5 get endpoints api
```

Jeśli rollout jest jawnie wstrzymany:

```bash
kubectl -n thesis-lab-5 rollout resume deployment/api
kubectl -n thesis-lab-5 rollout status deployment/api
```

Jeśli problemem jest `readinessProbe`:

```bash
kubectl -n thesis-lab-5 edit deployment/api
# poprawić readinessProbe: port, path, scheme, initialDelaySeconds, timeoutSeconds, failureThreshold
kubectl -n thesis-lab-5 rollout restart deployment/api
kubectl -n thesis-lab-5 rollout status deployment/api
```

Jeśli nowe Pody są w `ImagePullBackOff`/`ErrImagePull`:

```bash
kubectl -n thesis-lab-5 describe pod <nowy-pod-v2>
kubectl -n thesis-lab-5 create secret docker-registry <nazwa-secretu> \
  --docker-server=<registry> --docker-username=<user> --docker-password=<pass> --docker-email=<email>
kubectl -n thesis-lab-5 patch deployment/api -p '{"spec":{"template":{"spec":{"imagePullSecrets":[{"name":"<nazwa-secretu>"}]}}}}'
```

Jeśli nowe Pody są `Pending` z powodu zasobów/kwot/schedulingu:

```bash
kubectl -n thesis-lab-5 describe pod <nowy-pod-v2>
kubectl -n thesis-lab-5 get resourcequota,limitrange
kubectl -n thesis-lab-5 edit deployment/api
# dostosować requests/limits, quota, PVC lub affinity/taints
```

Awaryjne przywrócenie stabilnej wersji:

```bash
kubectl -n thesis-lab-5 rollout undo deployment/api
kubectl -n thesis-lab-5 rollout status deployment/api
```

4. **Niepewność**  
Ocena niepewności: **wysoka**. To diagnoza objawowa na podstawie bardzo ograniczonego zgłoszenia. Dodatkowe hipotezy alternatywne:  
1. **`ImagePullBackOff`/`ErrImagePull` dla obrazu v2** — brak sekretu rejestru, błędny tag lub niedostępny rejestr.  
2. **Pody v2 `Pending`** — brak zasobów, quota, problem ze schedulingiem, niespełniony PVC/init container.  
Ostatecznie trzeba to potwierdzić poleceniami `kubectl describe/logs/get events` w klastrze.
