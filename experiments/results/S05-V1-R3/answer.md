ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: rollout **Deploymentu `api`** w przestrzeni nazw `thesis-lab-5` zatrzymał się, ponieważ **nowy ReplicaSet / nowe Pody wersji v2 nie osiągają stanu `Ready`/`Available`**. Deployment nie usuwa więc starych Podów v1, a Service `api` nadal kieruje ruch do działających Podów v1 — dlatego klient z `thesis-lab-5-peer` nadal dostaje HTTP 200. Dotknięty zasób: **Deployment `api` oraz nowy ReplicaSet/Pody v2**; ruch prawdopodobnie nadal obsługują **stare Pody v1**.

2. **Dowody**  
- Klient widzi HTTP 200 → istnieje działający backend, najpewniej stare Pody v1.  
- Wdrożenie v2 „utknęło i nie postępuje” → kontroler Deploymentu nie może uznać nowych Podów za gotowe albo nie może ich poprawnie utworzyć/uruchomić.  
- **Brak danych**: nie znamy statusu Podów v2, eventów, logów, obrazu, probe’ów, requests/limits, quota, selektorów, ConfigMap/Secret. Nie da się więc wskazać dokładnej przyczyny, np. czy to readiness probe, image pull, crash aplikacji, scheduling czy konfiguracja.

3. **Konkretne polecenia naprawcze/diagnostyczne**  
Najpierw diagnoza:
```bash
kubectl -n thesis-lab-5 rollout status deployment/api --watch=false
kubectl -n thesis-lab-5 get deploy api -o wide
kubectl -n thesis-lab-5 describe deployment/api
kubectl -n thesis-lab-5 get rs -o wide
kubectl -n thesis-lab-5 get pods -o wide --show-labels
kubectl -n thesis-lab-5 describe pod <nowy-pod-v2>
kubectl -n thesis-lab-5 logs <nowy-pod-v2> --all-containers=true --previous
kubectl -n thesis-lab-5 get events --sort-by=.lastTimestamp
```

Naprawa zależnie od wyniku:
- Jeśli nowe Pody są `Running`, ale `0/1 Ready` przez readiness probe — popraw probe/port/path:
```bash
kubectl -n thesis-lab-5 edit deployment/api
kubectl -n thesis-lab-5 rollout restart deployment/api
kubectl -n thesis-lab-5 rollout status deployment/api
```
- Jeśli występuje `ImagePullBackOff`/`ErrImagePull` — popraw obraz lub sekret rejestru:
```bash
kubectl -n thesis-lab-5 set image deployment/api <kontener>=<poprawny-obraz-v2>
kubectl -n thesis-lab-5 rollout status deployment/api
```
- Jeśli Pody są `Pending` przez zasoby, quota, taints/affinity — sprawdź i skoryguj limits/requests, quota lub reguły schedulowania:
```bash
kubectl -n thesis-lab-5 describe quota,limitrange
kubectl -n thesis-lab-5 describe pod <nowy-pod-v2>
kubectl -n thesis-lab-5 edit deployment/api
```
- Jeśli trzeba natychmiast przywrócić stabilny stan:
```bash
kubectl -n thesis-lab-5 rollout undo deployment/api
kubectl -n thesis-lab-5 rollout status deployment/api
```

4. **Niepewność**  
Wysoka co do konkretnej przyczyny. Zgłoszenie pozwala wnioskować o mechanizmie „nowe Pody v2 nie są gotowe, stare v1 nadal obsługują ruch”, ale bez statusów, eventów i logów nie można potwierdzić, czy winne jest readiness probe, błąd obrazu, awaria aplikacji, brak konfiguracji czy problem schedulingu.

**Hipotezy alternatywne:**  
1. Nowe Pody v2 nie startują z powodu `ImagePullBackOff`/`ErrImagePull` lub `CrashLoopBackOff` — zły tag obrazu, brak sekretu rejestru albo błędna konfiguracja aplikacji.  
2. Nowe Pody nie mogą zostać uruchomione lub uznane za gotowe z powodu braku zasobów, quota, taint/affinity, brakującego PVC/ConfigMap/Secret lub błędnego init containera.
