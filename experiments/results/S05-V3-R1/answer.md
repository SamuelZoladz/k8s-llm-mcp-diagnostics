ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**ResourceQuota `workload-budget` w przestrzeni `thesis-lab-5` (hard `pods: "2"`) blokuje surge nowej ReplicaSet `api-96fb6d76b`.**

Mechanizm: Deployment `api` ma strategię `RollingUpdate` z `maxSurge: 1` i `maxUnavailable: 0`. Taka konfiguracja wymaga chwilowo 3 podów (2 × stara RS `api-8fc76f99` = v1 + 1 × nowa RS = v2), ale kwota `pods` dopuszcza maksymalnie 2 pody, a `used: 2` jest już w całości zajęte przez pody v1. Kontroler ReplicaSet dostaje `Forbidden` przy każdym `CREATE` poda, więc nowa wersja nigdy nie wstaje, a stara nie jest usuwana (bo `maxUnavailable: 0` i nie ma zdrowej nowej repliki) → rollout stoi w miejscu, ruch nadal obsługuje v1 (dlatego klient widzi HTTP 200).

## 2. Dowody z zebranych danych

- Deployment `api`: `replicas: 2`, `strategy.rollingUpdate: {maxSurge: 1, maxUnavailable: 0}`, `generation: 2` / `revision: "2"`; status: `readyReplicas: 2`, `unavailableReplicas: 1`, warunek:
  - `ReplicaFailure=True` — `pods "api-96fb6d76b-427bs" is forbidden: exceeded quota: workload-budget, requested: pods=1, used: pods=2, limited: pods=2`
  - `Progressing=True` z powodem `NewReplicaSetCreated` (i brak dalszego postępu — po `progressDeadlineSeconds: 600` pojawi się `ProgressDeadlineExceeded`)
- ResourceQuota `workload-budget`: `spec.hard.pods: "2"`, `status.hard.pods: "2"`, `status.used.pods: "2"` (cały limit zajęty przez 2 pody v1).
- ReplicaSet `api-96fb6d76b` (rev 2, `RESPONSE=v2`): `spec.replicas: 1`, `status.replicas: 0`, warunek `ReplicaFailure=True` z tym samym komunikatem o kwocie. Adnotacje RS: `desired-replicas: "2"`, `max-replicas: "3"` — kontroler jawnie planuje 3 pody.
- ReplicaSet `api-8fc76f99` (rev 1, `RESPONSE=v1`): 2/2 Ready — dlatego usługa działa.
- Eventy: seria `Warning FailedCreate` z `replicaset/api-96fb6d76b` (10+ powtórzeń, ~co 1 s) oraz `ScalingReplicaSet` „Scaled up replica set api-96fb6d76b from 0 to 1”.
- `Service api` (ClusterIP, selector `tier=api`) i EndpointSlice `api-kjh76`: endpointy `10.42.0.45, 10.42.2.47` = tylko pody v1.
- Logi poda v1: `{"status": 200, "backend": "api-8fc76f99-sxccg", "value": "v1"}` — potwierdza, że klient dostaje 200 z v1 (zgłoszenie spójne).
- Brak NetworkPolicy w `thesis-lab-5`; brak innych podów w namespace → `used.pods=2` to wyłącznie pody `api`, więc problem jest czysto kwotowy, nie zasobowy/sieciowy.

## 3. Konkretne polecenia naprawcze

Wariant A (zalecany – odblokowanie surge, zachowanie zero-downtime):
```bash
# 1. Podnieś limit podów o 1 (pozwala na chwilowe 3 pody)
kubectl patch resourcequota workload-budget -n thesis-lab-5 --type=merge \
  -p '{"spec":{"hard":{"pods":"3"}}}'

# 2. Rollout wznowi się sam; sprawdź postęp
kubectl rollout status deployment/api -n thesis-lab-5 --timeout=180s
kubectl get rs,pods -n thesis-lab-5 -o wide
kubectl get resourcequota workload-budget -n thesis-lab-5 -o yaml | grep -A3 used
```

Wariant B (gdy kwota 2 podów jest polityką niezmienną – rollout „w miejscu”, z krótkim oknem 1 repliki):
```bash
kubectl patch deployment api -n thesis-lab-5 --type=merge \
  -p '{"spec":{"strategy":{"rollingUpdate":{"maxSurge":0,"maxUnavailable":1}}}}'
kubectl rollout status deployment/api -n thesis-lab-5 --timeout=180s
```

Weryfikacja wersji po naprawie:
```bash
kubectl get endpointslices -n thesis-lab-5
kubectl logs -n thesis-lab-5-peer deploy/client --tail=20   # powinno pojawić się "value": "v2"
kubectl logs -n thesis-lab-5 -l app=api --tail=5            # JSON z "value": "v2"
```

Uwaga: zasoby są zarządzane przez Helm (`meta.helm.sh/release-name: lab`) — trwałe rozwiązanie należy wprowadzić w `values.yaml` / szablonie (limit `pods` w ResourceQuota lub `maxSurge/maxUnavailable`), inaczej `helm upgrade` nadpisze `kubectl patch`. Jeśli rollout utknął już dłużej niż 10 min, po zmianie może być potrzebne `kubectl rollout restart deployment/api -n thesis-lab-5` (zwykle niepotrzebne — kontroler ponawia `CREATE` co ~1 s).

## 4. Niepewność

- Nie wiem, czy limit `pods: 2` jest celowym ograniczeniem środowiska (wtedy właściwy jest wariant B, a nie podnoszenie kwoty) — to decyzja właściciela namespace, nie wniosek z danych.
- Nie widzę plików źródłowych Helm chartu, więc nie potwierdzę, która wartość (`quota` vs `strategy`) jest „kanoniczna” w repo.
- W eventach są `Readiness probe failed: connection refused` dla podów v1 z pierwszych sekund życia — to normalny transient startu (pody są 2/2 Ready), ale nie mogę wykluczyć, że przy dłuższym `START_SECONDS`/progu gotowości rollout byłby wolniejszy; nie jest to jednak przyczyna zatrzymania (przyczyna jest jednoznacznie kwotowa).

**Hipotezy alternatywne (odrzucone/mało prawdopodobne):**
1. *Niedostępny obraz / `ImagePullBackOff`* — odrzucone: image `python:3.12.12-alpine3.22` jest już na węzłach, brak eventów pull, nowa RS nie tworzy podów w ogóle.
2. *Niesprawna aplikacja v2 (probe/`/healthz`)* — niemożliwe do wystąpienia, bo pody v2 nie powstały (`status.replicas: 0`); dodatkowo ten sam ConfigMap `lab-app` i ten sam kod obsługują udanie v1, więc różnica to tylko `RESPONSE=v1|v2`.
