ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza (mechanizm i dotknięty zasób)

Wdrożenie **Deployment/api w przestrzeni nazw `thesis-lab-5`** nie może postępować, bo nowy ReplicaSet nie może utworzyć ani jednego poda — blokuje go **ResourceQuota `workload-budget` (hard: `pods: "2"`, used: `2`)**.

Mechanizm „zakleszczenia" (deadlock) jest następujący:
- Strategia toczenia to `RollingUpdate` z `maxSurge: 1`, `maxUnavailable: 0` (czyli „najpierw nowy, potem usuwamy stary").
- Są już 2 pode (stary RS `api-8fc76f99`, `RESPONSE=v1`) i zużywają cały limit `pods=2`.
- Kontroler Deployment utworzył nowy RS `api-96fb6d76b` (`RESPONSE=v2`) i próbuje dodać trzeci pod (surge) → API server odrzuca: `exceeded quota: workload-budget, requested: pods=1, used: pods=2, limited: pods=2`.
- Ponieważ nowy pod nigdy nie powstaje, żaden stary pod nie może zostać wycofany (`maxUnavailable: 0`), więc quota nigdy się nie zwalnia. Rollout będzie powtarzał `FailedCreate` w pętli, a po `progressDeadlineSeconds: 600` (10 min) Deployment dostanie warunek `ProgressDeadlineExceeded`.

Dlatego aplikacja nadal odpowiada HTTP 200 (działa zdrowa wersja v1, 2/2 ready, endpointy wypełnione), ale wersja v2 nigdy nie wstaje.

## 2. Dowody z zebranych danych

- Deployment `api`: `generation: 2`, `revision: "2"`, `strategy.rollingUpdate: {maxSurge: 1, maxUnavailable: 0}`, `replicas: 2`, szablon nowej wersji ma `env RESPONSE=v2`.
- Status Deployment zawiera warunek:
  - `Progressing=True? reason=NewReplicaSetCreated` (nowy RS `api-96fb6d76b` utworzony),
  - `ReplicaFailure=True, reason=FailedCreate, message: 'pods "api-96fb6d76b-hll6t" is forbidden: exceeded quota: workload-budget, requested: pods=1, used: pods=2, limited: pods=2'`,
  - `readyReplicas: 2`, `unavailableReplicas: 1`, `observedGeneration: 2` (kontroler widzi zmianę, ale nie może jej zrealizować).
- `kubectl get all`: `deployment.apps/api  2/2   UP-TO-DATE 0` (uwaga: `UP-TO-DATE=0` — mimo 2 gotowych podów, żaden nie pochodzi z nowego szablonu), RS `api-8fc76f99` 2/2 (v1) oraz RS `api-96fb6d76b` `DESIRED 1 / CURRENT 0 / READY 0` — nowy RS ma pragnienie 1 poda, ale zero utworzonych.
- ResourceQuota `workload-budget`: `hard: {pods: "2"}`, `status.used: {pods: "2"}` — brak wolnego miejsca (nie ma limitu CPU/pamięci, tylko licznik podów).
- Eventy: seria `Warning FailedCreate replicaset/api-96fb6d76b ... exceeded quota: workload-budget, requested: pods=1, used: pods=2, limited: pods=2` (kilkanaście prób w kilka sekund) + `Normal ScalingReplicaSet ... Scaled up replica set api-96fb6d76b from 0 to 1`. Brak jakichkolwiek eventów o błędach obrazu, probe'ach, schedulingu czy brakujących wolumenach.
- Stary RS `api-8fc76f99` (`revision: "1"`, `env RESPONSE=v1`, adnotacja `deployment.kubernetes.io/max-replicas: "3"` — kontroler sam policzył potrzebę 3 podów, czego quota nie pozwala) vs nowy szablon `RESPONSE=v2`: jedyna istotna różnica to wartość `RESPONSE`, czyli problem nie leży w aplikacji.
- `endpointslices/api-h5zlj` → `10.42.0.46, 10.42.2.49` — ruch obsługują stare pody, stąd HTTP 200 u klienta w `thesis-lab-5-peer`. To potwierdza, że to nie awaria dostępności, a wyłącznie zablokowany rollout.

## 3. Konkretne polecenia naprawcze

Wariant A (zalecany, jeśli limit podów ma zostać świadomie podniesiony — pozwala zachować `maxSurge: 1/maxUnavailable: 0`, czyli zero przestoju):
```
kubectl -n thesis-lab-5 patch resourcequota workload-budget --type=merge -p '{"spec":{"hard":{"pods":"3"}}}'
kubectl -n thesis-lab-5 rollout status deployment/api --timeout=180s
kubectl -n thesis-lab-5 get rs,pods -o wide
```
Po zakończeniu rolloutu zużycie wróci do 2 podów, ale quota `3` zostawia jeden slot zapasu na kolejne aktualizacje (świadoma decyzja; trwałe rozwiązanie to poprawienie wartości w Helm values / szablonie `ResourceQuota`).

Wariant B (bez zmiany quoty — zmiana strategii na „najpierw usuń stary"):
```
kubectl -n thesis-lab-5 patch deployment api --type=json \
  -p '[{"op":"replace","path":"/spec/strategy/rollingUpdate","value":{"maxSurge":0,"maxUnavailable":1}}]'
kubectl -n thesis-lab-5 rollout status deployment/api --timeout=180s
```
Kontroler zejdzie do 1 poda v1, utworzy 1 pod v2 (razem 2 = quota), a po jego gotowości dokończy wymianę. Koszt: przez chwilę tylko 1 replika obsługuje ruch (możliwe pojedyncze błędy u klienta).

Wariant C (doraźny, jeśli można chwilowo zmniejszyć liczbę replik):
```
kubectl -n thesis-lab-5 scale deployment/api --replicas=1
kubectl -n thesis-lab-5 rollout status deployment/api --timeout=180s
kubectl -n thesis-lab-5 scale deployment/api --replicas=2   # po zwolnieniu slotu przez RS v1
```

Weryfikacja końcowa (oczekiwane: `UP-TO-DATE=2`, RS `api-96fb6d76b` 2/2, brak `ReplicaFailure`, odpowiedzi z `"value":"v2"`):
```
kubectl -n thesis-lab-5 get deploy/api -o wide
kubectl -n thesis-lab-5 get rs -o wide
kubectl -n thesis-lab-5 logs deploy/api --tail=20
```
Ostrzeżenie: **nie usuwaj ręcznie podów v1** (`kubectl delete pod api-8fc76f99-*`) jako „naprawy" — stary RS nadal ma `replicas: 2` i natychmiast odtworzy skasowany pod, ścigając się z nowym RS o jedyny wolny slot w quocie; rollout może się przez to nigdy nie dokończyć.

Jeśli zmiany były robione Helmem, trwała poprawka to `helm upgrade` z podniesionym limitem `pods` w `ResourceQuota` lub z ustawioną strategią `maxSurge: 0, maxUnavailable: 1` (albo `replicas: 1`), żeby kolejne aktualizacje nie wchodziły w tę samą pułapkę.

## 4. Niepewność i hipotezy alternatywne

- Pewność głównej diagnozy: wysoka — komunikat quoty jest jednoznaczny i powtarzalny, podów nowego RS nie ma w ogóle (`CURRENT 0`), więc problem występuje przed fazą startu kontenera (image, probe, scheduler nie są tu w ogóle zaangażowane).
- Elementy wymagające decyzji, nie wiedzy: czy limit `pods: 2` jest wymaganiem biznesowym/ćwiczeniowym (wtedy właściwy jest Wariant B/C), czy tylko zbyt ciasnym ustawieniem (wtedy Wariant A i korekta w Helm values).
- Nie mam dostępu do wartości w repo Helm/chart (zakaz plików lokalnych), więc nie wiem, czy quota i strategia są tam zdefiniowane spójnie — po naprawie warto to sprawdzić, bo `helm upgrade` odtworzy błędną konfigurację.
- Hipoteza alternatywna 1 (mało prawdopodobna): po zwolnieniu slotu rollout mógłby się zatrzymać na gotowości poda v2 (np. gdyby w v2 pojawił się `START_SECONDS` — kod `lab.py` zwraca 503 z `/healthz` przez ten czas); obecny szablon v2 nie ma takiej zmiennej, ale eventy nie zawierają jeszcze żadnych prób startu, więc tego nie da się wykluczyć z zebranych danych.
- Hipoteza alternatywna 2 (mało prawdopodobna): jeżeli w klastrze działa dodatkowo webhook/limitrange blokujący surge, objaw byłby podobny, ale komunikat wskazywałby inny powód niż `exceeded quota: workload-budget`; zebrane dane nie zawierają na to żadnego śladu (brak eventów o innych odrzuceniach, brak błędów walidacji).
