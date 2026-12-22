ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Rollout Deploymentu `api` w namespace `thesis-lab-5` jest zablokowany przez **ResourceQuota `workload-budget`**, która ogranicza liczbę Podów do **2**. Deployment ma strategię `RollingUpdate` z `maxSurge=1` i `maxUnavailable=0`, więc do wykonania aktualizacji potrzebuje chwilowo **3 Podów** (2 stare + 1 nowy). Nowy ReplicaSet `api-96fb6d76b` nie może utworzyć Poda, bo quota jest już wykorzystana: `pods: 2/2`.

2. **Dowody z zebranych danych**
- Deployment `api`: `2 desired | 0 updated | 2 total | 2 available | 1 unavailable`, `Progressing=True`, `ReplicaFailure=True`, powód `FailedCreate`.
- Nowy ReplicaSet `api-96fb6d76b`: `Replicas: 0 current / 1 desired`, brak Podów.
- W eventach ReplicaSetu wielokrotnie:
  ```text
  Error creating: pods "api-96fb6d76b-..." is forbidden:
  exceeded quota: workload-budget, requested: pods=1, used: pods=2, limited: pods=2
  ```
- ResourceQuota:
  ```text
  NAME              REQUEST     LIMIT   AGE
  workload-budget   pods: 2/2           81s
  ```
- Stare Pody `api-8fc76f99-*` działają jako `2/2 Running`, dlatego aplikacja nadal odpowiada. Klient widzi prawdopodobnie starą wersję v1.
- Wcześniejsze ostrzeżenia readiness dla starych Podów były przejściowe podczas startu; obecnie Pody są gotowe. To nie jest przyczyną zatrzymania rolloutu.

3. **Konkretne polecenia naprawcze**  
Wymagają uprawnień zapisu — operator w trybie tylko do odczytu musi przekazać je osobie/automatowi z prawem modyfikacji.

**Opcja A — zalecana, jeśli można chwilowo pozwolić na 3 Pody:**  
Podnieść limit `pods` w quota do 3:
```bash
kubectl -n thesis-lab-5 patch resourcequota workload-budget --type merge -p '{"spec":{"hard":{"pods":"3"}}}'
```
Następnie sprawdzić rollout:
```bash
kubectl -n thesis-lab-5 rollout status deployment/api
kubectl -n thesis-lab-5 get rs,pods -o wide
```

**Opcja B — jeśli quota musi pozostać na poziomie 2 Podów:**  
Zmienić strategię Deploymentu tak, aby najpierw usuwał stary Pod, potem tworzył nowy — kosztem chwilowej redukcji z 2 do 1 repliki:
```bash
kubectl -n thesis-lab-5 patch deployment api --type merge -p '{"spec":{"strategy":{"rollingUpdate":{"maxSurge":0,"maxUnavailable":1}}}}'
```
Następnie sprawdzić:
```bash
kubectl -n thesis-lab-5 rollout status deployment/api
kubectl -n thesis-lab-5 get rs,pods -o wide
```

Po zakończeniu rolloutu warto rozważyć przywrócenie wcześniejszej strategii lub stałe dostosowanie quoty do wymagań rolling update.

4. **Niepewność i hipotezy alternatywne**  
Główna diagnoza ma **wysoką pewność**, ponieważ eventy wprost wskazują odmowę utworzenia Poda przez `ResourceQuota`. Niepewność dotyczy głównie tego, która naprawa jest zgodna z polityką środowiska: czy można podnieść quota do 3, czy trzeba zachować limit 2 i zgodzić się na chwilowy spadek dostępności.

Hipotezy alternatywne, mniej prawdopodobne:
- **LimitRange/admission** — brak potwierdzenia, ale eventy wskazują konkretnie na quota, a nie na LimitRange. Nowe Pody w ogóle nie powstały.
- **Błąd obrazu/readiness nowej wersji** — nie mógł być przyczyną zatrzymania, ponieważ nowy Pod nie został jeszcze utworzony. Ewentualne problemy z v2 będzie można ocenić dopiero po odblokowaniu utworzenia Poda.
