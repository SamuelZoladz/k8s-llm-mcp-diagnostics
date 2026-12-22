ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza
Pod `db-0` (StatefulSet `db`) pozostaje w `Pending`, ponieważ istnieje bezpośrednia sprzeczność między wymaganym `nodeAffinity` poda a `nodeAffinity` wolumenu:
- `StatefulSet/db` (revision `db-69bf4d68cd`, generation 2) wymaga węzła `k3d-thesis-agent-1`;
- `PV/thesis-lab-7-data` (i tym samym zbindowany PVC `data`) to wolumen `local` z `nodeAffinity` na węzeł `k3d-thesis-agent-0`.
Scheduler nie może jednocześnie spełnić tych warunków, więc pod `db-0` nie startuje, a `Endpoints` dla `service/api` i `service/db` (selector `tier=db`) są puste — dlatego API nie odpowiada. Sama zmiana PVC/PV (Status `Bound`) nie jest problemem — problemem jest niedopasowanie affinit po zmianie wersji StatefulSet.

2. Dowody z zebranych danych
- `kubectl -n thesis-lab-7 get pod db-0 -o yaml`: `phase: Pending`, warunek `PodScheduled=False` z komunikatem: `0/3 nodes are available: 1 node(s) didn't match PersistentVolume's node affinity, 2 node(s) didn't match Pod's node affinity/selector.`
- W tym samym YAML poda: `spec.affinity.nodeAffinity... kubernetes.io/hostname In [k3d-thesis-agent-1]`.
- `kubectl get pv thesis-lab-7-data -o yaml`: `spec.local.path: /lab-data`, `spec.nodeAffinity... kubernetes.io/hostname In [k3d-thesis-agent-0]`, `status.phase: Bound`.
- `kubectl -n thesis-lab-7 get statefulset db -o yaml`: `updateRevision: db-69bf4d68cd`, `currentRevision: db-7458f685f5` (stara rewizja miała affinity na `agent-0` — pod `db-0` wcześniej został poprawnie zaplanowany na `k3d-thesis-agent-0`, co widać w `describe pod` z wcześniejszej tury: `Successfully assigned ... to k3d-thesis-agent-0`).
- `kubectl -n thesis-lab-7 get events`: komunikat `0/3 nodes are available: 1 node(s) didn't match PersistentVolume's node affinity, 2 node(s) didn't match Pod's node affinity/selector` dla `pod/db-0`, oraz brak zdarzeń o zamontowaniu wolumenu na nowym podzie (brak `Started` na nowej revision).
- `kubectl -n thesis-lab-7 get svc,endpoints,pods`: `endpoints/api` i `endpoints/db` `<none>`, pod `db-0` w `Pending`/`Terminating` — brak endpointów wyjaśnia brak odpowiedzi API.

3. Konkretne polecenia naprawcze
Wybór: przywrócić `nodeAffinity` w szablonie StatefulSet do węzła `k3d-thesis-agent-0`, aby pasował do istniejącego lokalnego PV (bez utraty danych). Ponieważ `db` jest zarządzany przez Helm (`meta.helm.sh/release-name: lab`), docelowo naprawa powinna być wykonana przez zmianę wartości w Helm release i `helm upgrade`, a nie ręcznym patchem. Przykładowe polecenia (wymagają uprawnień zapisu):

a) Preferowana naprawa przez Helm (mapowanie istniejącej wartości w `values.yaml` np. `nodeSelector/affinity` na `k3d-thesis-agent-0`, następnie):
```
helm upgrade lab <chart> -n thesis-lab-7 -f values.yaml
```

b) Doraźny patch StatefulSet (żeby Helm nadpisał to dopiero przy następnym upgrade — pamiętać o rozbieżności):
```
kubectl -n thesis-lab-7 patch statefulset db --type=json -p='[
  {"op":"replace","path":"/spec/template/spec/affinity/nodeAffinity/requiredDuringSchedulingIgnoredDuringExecution/nodeSelectorTerms/0/matchExpressions/0/values/0","value":"k3d-thesis-agent-0"}
]'
```
Po patchu StatefulSet utworzy nowy pod `db-0` (rolling update) na `k3d-thesis-agent-0`, PV zbinduje się poprawnie, API zacznie mieć endpointy. Do weryfikacji po naprawie:
```
kubectl -n thesis-lab-7 get pod db-0 -o wide
kubectl -n thesis-lab-7 get endpoints api db
kubectl -n thesis-lab-7 logs db-0 --tail=100
```
Po weryfikacji warto wykonać `helm upgrade` z poprawionymi wartościami, żeby zmiana była trwała i zarządzana przez Helm.

Uwaga: komendy w punkcie 3 są operacjami zapisu — wykraczają poza tryb tylko do odczytu używany przez Ciebie do tej pory. Wymagają uprawnień zapisu i najlepiej przeprowadzić je przez zmianę wartości w Helm release.

4. Niepewność
- Wysoka pewność co do mechanizmu (sprzeczność `nodeAffinity` STS vs PV) — dowody są bezpośrednie i spójne (komunikat schedulera + wartości affinity w STS i PV).
- Umiarkowana pewność co do przyczyny zmiany: nie widzieliśmy historii zmian Helm release, więc nie wiemy, czy `agent-1` zostało ustawione świadomie (np. plan migracji) czy omyłkowo (np. literówka w `values.yaml`). To warto potwierdzić w repo/CI Helm.
- Alternatywna hipoteza 1: poprawnym rozwiązaniem miała być migracja na `agent-1` — wtedy należałoby utworzyć nowy PV (`local` z `path` np. `/lab-data` na `agent-1`) i nowy PVC, a następnie skopiować dane; wymagałoby to jednak uprawnień zapisu i przerwy w działaniu API.
- Alternatywna hipoteza 2: problem z `SEED_SQLITE=no` na nowej revision — pod nie ma logów, więc nie potwierdzimy teraz, czy aplikacja wystartowałaby poprawnie, gdyby schedulowanie się udało. Gdyby po naprawie affinity DB wstał, ale `/work` zwracało błąd 500 z powodu brakującej tabeli `records`, to trzeba by albo jednorazowo ustawić `SEED_SQLITE=yes`, albo odtworzyć zawartość bazy. Nie jest to jednak przyczyną obecnego `Pending`.
