ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Konflikt powinowactwa węzłów: afinitet podu (nowy rewizja StatefulSet `db` → `db-5f857f5dc`) wymusza węzeł `k3d-thesis-agent-1`, a lokalny PV `thesis-lab-7-data`, do którego przywiązany jest PVC `data`, ma `nodeAffinity` wskazujące `k3d-thesis-agent-0`.** Żaden węzeł nie spełnia obu warunków → nowy pod `db-0` jest `Pending` (`FailedScheduling`), choć PVC jest poprawnie `Bound`. Ponieważ Service `api` ma selector `tier: db`, brak gotowego podu db oznacza pusty EndpointSlice `api-kvv42` → „usługa api nie odpowiada”.

## 2. Dowody z klastra

- `pods -o yaml`, pod `db-0` (uid `8cc7ba35…`, rev `db-5f857f5dc`, `phase: Pending`):
  - `affinity.nodeAffinity.required… values: ["k3d-thesis-agent-1"]`
  - warunek `PodScheduled=False, reason=Unschedulable`, komunikat:
    `0/3 nodes are available: 1 node(s) didn't match PersistentVolume's node affinity, 2 node(s) didn't match Pod's node affinity/selector. no new claims to deallocate…`
- PV `thesis-lab-7-data`: `local.path: /lab-data` + `nodeAffinity.required … kubernetes.io/hostname In [k3d-thesis-agent-0]`, `phase: Bound`, `reclaimPolicy: Retain`.
- PVC `data`: `phase: Bound`, `volumeName: thesis-lab-7-data`, `storageClassName: ""` — wolumen faktycznie jest zamontowalny wyłącznie na `k3d-thesis-agent-0`.
- StatefulSet `db`: `replicas: 1`, `podManagementPolicy: OrderedReady`, `currentRevision: db-84b8cc786b`, `updateRevision: db-5f857f5dc` (rollout nowej rewizji w toku). W templatecie nowej rewizji jest affinitet do `k3d-thesis-agent-1`; dodatkowo `SEED_SQLITE` zmienione z `yes` na `no`.
- Historia: stary pod `db-0` działał na `k3d-thesis-agent-0` (zgodnie z PV), po `Killing`/`SuccessfulDelete` został usunięty, a nowy nie da się już tam umieścić.
- Oba węzły `k3d-thesis-agent-0` i `k3d-thesis-agent-1` są `Ready` — problem nie leży w kondycji węzłów.
- `endpointslices`: `api-kvv42` i `db-ntptf` mają **puste** ENDPOINTS (wcześniej jedyny wpis 10.42.0.51 miał `ready: false, terminating: true`). To wyjaśnia brak odpowiedzi `api` (klient `client-…` odpytuje `http://api/work`).
- Brak zmian sieciowych: `networkpolicies` — brak zasobów; brak `resourcequotas`.

## 3. Polecenia naprawcze

Najbezpieczniejszy wariant — dopasować affinitet podu do węzła, na którym fizycznie leżą dane (agent-0):

```bash
# 1) Skoryguj affinitet StatefulSet na węzeł zgodny z PV (local volume!)
kubectl -n thesis-lab-7 patch statefulset db --type=merge -p '{"spec":{"template":{"spec":{"affinity":{"nodeAffinity":{"requiredDuringSchedulingIgnoredDuringExecution":{"nodeSelectorTerms":[{"matchExpressions":[{"key":"kubernetes.io/hostname","operator":"In","values":["k3d-thesis-agent-0"]}]}]}}}}}}}'
# alternatywnie: całkowicie usuń affinitet podu — wtedy o węźle i tak zdecyduje nodeAffinity PV
# kubectl -n thesis-lab-7 patch statefulset db --type=json -p '[{"op":"remove","path":"/spec/template/spec/affinity/nodeAffinity"}]'

# 2) Usuń zawieszony pod, aby powstał z nowej rewizji
kubectl -n thesis-lab-7 delete pod db-0

# 3) Weryfikacja
kubectl -n thesis-lab-7 get pod db-0 -o wide -w
kubectl -n thesis-lab-7 describe pod db-0            # brak FailedScheduling, Ready=True
kubectl -n thesis-lab-7 get endpointslices           # api-kvv42 ma endpoint 10.42.0.5x:8080
kubectl -n thesis-lab-7 exec client-65c775f75d-wkzpm -- python -c "import urllib.request;print(urllib.request.urlopen('http://api/work').read())"
```

Poprawka trwała (StatefulSet jest zarządzany przez Helm — `app.kubernetes.io/managed-by: Helm`, release `lab`, więc ręczny patch zostanie nadpisany przy kolejnym `helm upgrade`):

```bash
helm upgrade lab <chart> -n thesis-lab-7 --reuse-values \
  --set db.nodeSelector."kubernetes\.io/hostname"=k3d-thesis-agent-0
# lub usuń wpis nodeAffinity/agent-1 z values; docelowo: przenieś db na dynamiczny StorageClass
```

Czego **nie** robić: nie usuwaj PV/PVC „na ślepo” — PV ma `reclaimPolicy: Retain` i zawiera dane; usunięcie PVC przy zachowanym PV wymaga ręcznego odbindowania (usunięcie `claimRef`).

## 4. Niepewność

- Nie mam dostępu do logów nowego podu (nigdy nie wystartował) ani do zawartości `/lab-data` na `k3d-thesis-agent-0`, więc nie potwierdzę, czy plik `thesis-lab-7-20261130T140027Z-142099.sqlite` istnieje i czy `SEED_SQLITE=no` wystarczy do startu aplikacji.
- Nie znam intencji zmiany w Helm values — jeśli celem była migracja bazy na `k3d-thesis-agent-1` (np. wycofanie agent-0), to „poprawna” naprawa jest inna (patrz hipoteza A) i wymaga kopii danych.
- Readiness probe ma `delay=0s/timeout=1s` — po naprawie mogą wystąpić chwilowe `Unhealthy`/restarty (widoczne w historii: `connection refused` przy starcie), co nie oznacza trwałej awarii.

**Hipotezy alternatywne (do 2):**
- **A) Świadoma migracja na `k3d-thesis-agent-1`.** Wtedy poprawnym rozwiązaniem jest przeniesienie danych: skopiowanie zawartości `/lab-data` na `k3d-thesis-agent-1`, utworzenie nowego PV (lub StorageClass) z `nodeAffinity` na agent-1, usunięcie PVC `data` (PV Retain) i ponowne zbindowanie. Ryzyko: downtime i ryzyko utraty danych — wymaga świadomej decyzji, nie jest to domyślna naprawa.
- **B) Niezależna wadliwość Service `api`.** Selector `tier: db` powoduje, że „api” jest tylko aliasem do podu bazy — w tej konfiguracji każda awaria db automatycznie kładzie `api`. Jeśli architektura zakłada osobny backend API, to `selector: tier: db` jest błędem konfiguracji (w przestrzeni nie ma jednak żadnego obciążenia z etykietą `tier=api`, więc bardziej prawdopodobne, że to zamierzone proxy).
