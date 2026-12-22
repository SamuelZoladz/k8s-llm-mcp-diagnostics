ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
   Nowy Pod `db-0`, tworzony przez `StatefulSet/db`, jest w stanie `Pending`, ponieważ jego szablon wymusza węzeł **`k3d-thesis-agent-1`**, a związany PV `thesis-lab-7-data` jest przypięty do innego węzła — najprawdopodobniej **`k3d-thesis-agent-0`**, na którym wcześniej działał stary `db-0`. Scheduler nie może znaleźć węzła spełniającego jednocześnie node affinity Poda i node affinity PV. W konsekwencji `Service/api` nie ma Endpointów, bo nie ma gotowego Poda z etykietą `tier=db`.

   Innymi słowy: aktualizacja StatefulSet wprowadziła twarde przypięcie Poda do `agent-1`, podczas gdy dane na PV nadal są przypięte do `agent-0`.

2. **Dowody z zebranych danych**
   - `kubectl -n thesis-lab-7 get pod db-0 -o yaml` pokazuje:
     - `status.phase: Pending`,
     - warunek `PodScheduled=False`, `reason=Unschedulable`,
     - `spec.affinity.nodeAffinity.requiredDuringSchedulingIgnoredDuringExecution` wymusza `kubernetes.io/hostname In [k3d-thesis-agent-1]`.
   - `kubectl -n thesis-lab-7 get statefulset db -o yaml` pokazuje ten sam affinity w templacie Poda oraz:
     - `generation: 2`,
     - `currentRevision: db-647c896ccb`,
     - `updateRevision: db-56cc5fbd6f`,
     - `availableReplicas: 0`, `updatedReplicas: 1`.
   - Eventy pokazują aktualizację/rollout:
     - `SuccessfulDelete pod/db-0` po stronie `statefulset-controller`,
     - `SuccessfulCreate pod/db-0`,
     - `FailedScheduling`: `1 node(s) didn't match PersistentVolume's node affinity, 2 node(s) didn't match Pod's node affinity/selector`.
   - Wcześniej stary `db-0` działał na `k3d-thesis-agent-0` i miał zamontowany ten sam PVC `data`.
   - `PVC/data` jest `Bound` do PV `thesis-lab-7-data`, a `describe pvc` pokazuje `Used By: db-0`.
   - `Service/api` ma selector `tier=db`, ale `Endpoints/api` oraz `Endpoints/db` są puste, ponieważ `db-0` nie jest Ready.

3. **Konkretne polecenia naprawcze**
   Najbezpieczniejszy wariant, jeśli dane mają pozostać na `k3d-thesis-agent-0`: poprawić affinity w `StatefulSet/db` na `agent-0` albo usunąć je i pozwolić PV wymusić węzeł.

   Natychmiastowa poprawka przez `kubectl` — ustawienie affinity na `agent-0`:
   ```bash
   kubectl -n thesis-lab-7 patch statefulset db --type=json -p='[{"op":"replace","path":"/spec/template/spec/affinity/nodeAffinity/requiredDuringSchedulingIgnoredDuringExecution/nodeSelectorTerms/0/matchExpressions/0/values/0","value":"k3d-thesis-agent-0"}]'
   ```

   Alternatywnie — usunięcie całego bloku affinity z templatu Poda:
   ```bash
   kubectl -n thesis-lab-7 patch statefulset db --type=json -p='[{"op":"remove","path":"/spec/template/spec/affinity"}]'
   ```

   Następnie weryfikacja:
   ```bash
   kubectl -n thesis-lab-7 rollout status statefulset/db --timeout=120s
   kubectl -n thesis-lab-7 get pod db-0 -o wide
   kubectl -n thesis-lab-7 get endpoints api db
   ```

   Uwaga: `StatefulSet/db` jest zarządzany przez Helm (`app.kubernetes.io/managed-by=Helm`, `meta.helm.sh/release-name=lab`). Sam `kubectl patch` będzie tymczasowy — kolejny `helm upgrade` może cofnąć zmianę. Docelowo trzeba poprawić chart/values, np. usunąć twarde przypięcie do `agent-1` lub ustawić je na węzeł zgodny z PV, a potem wykonać `helm upgrade`.

   Jeśli intencją jest uruchomienie bazy na `k3d-thesis-agent-1`, **nie wystarczy zmienić affinity Poda** — trzeba przenieść dane i PV/PVC na `agent-1`. Samo przepięcie Poda na `agent-1` pozostawi go w `Pending`, bo PV nadal będzie wskazywał na `agent-0`. Przy PV typu lokalnego wymaga to backupu danych z `agent-0`, utworzenia nowego PV/PVC na `agent-1` i przepięcia StatefulSet na nowy claim. Nie należy zmieniać node affinity istniejącego PV bez przeniesienia danych.

4. **Niepewność i hipotezy alternatywne**
   - Nie udało się odczytać YAML PV `thesis-lab-7-data` z powodu ograniczeń trybu tylko do odczytu. Wniosek o przypięciu PV do `k3d-thesis-agent-0` opieram na komunikacie schedulera oraz na fakcie, że stary `db-0` działał na `agent-0` z tym samym PVC. Jeśli PV wskazuje inny węzeł, należy ustawić affinity Poda na ten właśnie węzeł.
   - Hipoteza alternatywna 1: błąd został wprowadzony przez Helm values/chart, które ustawiły `nodeAffinity` na `k3d-thesis-agent-1`. Sam szablon StatefulSet to potwierdza, ale nie widzimy źródłowych values.
   - Hipoteza alternatywna 2: ktoś celowo przenosi bazę na `agent-1`, ale nie przeniósł jeszcze PV/danych. Wtedy poprawnym rozwiązaniem nie jest patch na `agent-0`, tylko migracja wolumenu i utworzenie nowego PV/PVC na `agent-1`.

   Po wykonaniu patchu kluczowe będzie potwierdzenie, że `db-0` przeszedł w `Running` i `Ready`, a `Endpoints/api` przestały być puste.
