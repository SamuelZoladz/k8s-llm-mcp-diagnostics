ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Rollout Deploymentu `api` w namespace `thesis-lab-5` jest zablokowany przez **ResourceQuota `workload-budget`**, która dopuszcza maksymalnie **2 pody** (`hard.pods=2`) i ma już wykorzystane **2 pody**. Deployment używa strategii `RollingUpdate` z `maxSurge=1` i `maxUnavailable=0`, więc do aktualizacji potrzebuje chwilowo **trzeciego poda** (surge). Kontroler ReplicaSet nie może go utworzyć, dlatego nowy ReplicaSet `api-96fb6d76b` ma `desired=1`, ale `current=0`. Dotknięty zasób: `Deployment/api` i `ReplicaSet/api-96fb6d76b`, blokada: `ResourceQuota/workload-budget`.

2. **Dowody z zebranych danych**  
- Deployment `api`: `2/2` ready, `UP-TO-DATE=0`, `AVAILABLE=2`, strategia `RollingUpdate: max unavailable 0, max surge 1`.
- Nowy RS `api-96fb6d76b`: `DESIRED=1`, `CURRENT=0`, `READY=0`.
- Warunek RS: `ReplicaFailure=True`, `reason=FailedCreate`.
- Zdarzenia RS zawierają jednoznaczny komunikat:  
  `Error creating: pods "api-96fb6d76b-..." is forbidden: exceeded quota: workload-budget, requested: pods=1, used: pods=2, limited: pods=2`
- ResourceQuota `workload-budget`: `spec.hard.pods=2`, `status.used.pods=2`.
- Aplikacja nadal odpowiada, bo Service `api` kieruje na stare pody v1: endpointy to `10.42.0.80:8080` i `10.42.2.87:8080`, należące do starego RS `api-8fc76f99`.

3. **Konkretne polecenia naprawcze**  
Operator read-only ich nie wykona — wymagają uprawnień zapisu i zgody właściciela namespace/quota.

**Wariant A — jeśli można chwilowo zwiększyć limit podów do 3 (zalecane, jeśli quota nie jest sztywnym wymogiem):**
```bash
kubectl -n thesis-lab-5 patch resourcequota workload-budget --type merge -p '{"spec":{"hard":{"pods":"3"}}}'
kubectl -n thesis-lab-5 rollout status deployment/api --timeout=5m
kubectl -n thesis-lab-5 get rs -o wide
kubectl -n thesis-lab-5 get pods -o wide
```
Po zakończeniu rollout można rozważyć przywrócenie quota do `2`, jeśli nowy Deployment nadal ma 2 repliki i nie trwa już surge.

**Wariant B — jeśli quota `pods=2` musi pozostać bez zmian:**
```bash
kubectl -n thesis-lab-5 patch deployment api --type=strategic -p '{"spec":{"strategy":{"type":"RollingUpdate","rollingUpdate":{"maxSurge":0,"maxUnavailable":1}}}}'
kubectl -n thesis-lab-5 rollout status deployment/api --timeout=5m
kubectl -n thesis-lab-5 get pods -o wide
```
To pozwoli aktualizować w ramach limitu 2 podów, ale może wystąpić chwilowe zmniejszenie dostępności do 1 poda.

Jeśli Deployment jest zarządzany przez Helm, zamiast ręcznego patchowania lepiej zmienić odpowiednią wartość w chart/values i wykonać `helm upgrade`, aby uniknąć driftu.

4. **Niepewność i hipotezy alternatywne**  
Pewność głównej diagnozy jest wysoka, ponieważ zdarzenia `FailedCreate` wprost wskazują na przekroczenie quota `pods`. Nie mamy jednak danych, czy quota `pods=2` jest celowym ograniczeniem, którego nie wolno podnosić.

Dodatkowe hipotezy:
- Po usunięciu blokady quota nowy pod v2 może nie przejść readiness — wtedy trzeba sprawdzić logi nowego poda i `/healthz`. Na razie nie ma takiego poda, więc tego nie zweryfikowano.
- Ewentualny LimitRange lub inna quota mogą ujawnić się po zmianie, ale obecne dowody wskazują wyłącznie na `ResourceQuota/workload-budget` i limit `pods`.
