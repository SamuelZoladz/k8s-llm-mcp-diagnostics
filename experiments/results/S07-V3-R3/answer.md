ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Martwy konflikt (sprzeczne ograniczenia węzła) między szablonem Poda w StatefulSet `db` a lokalnym PersistentVolume `thesis-lab-7-data` w przestrzeni `thesis-lab-7`.**

Mechanizm:
- PV `thesis-lab-7-data` jest wolumenem **`local`** (`path: /lab-data`) z `nodeAffinity` wskazującą **wyłącznie `k3d-thesis-agent-0`**.
- Nowa wersja szablonu Poda w StatefulSet `db` (rewizja `db-c4d844c67`, `generation: 2`) została wyposażona w `requiredDuringSchedulingIgnoredDuringExecution` `nodeAffinity` na **`k3d-thesis-agent-1`**.
- Po aktualizacji (RollingUpdate) stary Pod `db-0` (rewizja `db-c7d4bc98`, działający na `k3d-thesis-agent-0`) został usunięty, a nowy Pod nie ma węzła spełniającego **oba** warunki jednocześnie → stan `Pending` na zawsze (bez końca, bo preemption nie pomaga).
- PVC jest `Bound` — i to jest prawdziwe, ale **mylące**: powiązanie PVC nie oznacza, że Pod da się zaplanować. To nie jest problem z wolumenem, lecz z affinity.
- Skutek wtórny: `Service/api` ma selektor `tier: db` → bez gotowego Poda `db-0` Endpoints/EndpointSlice są puste, więc `http://api/work` nie ma do kogo kierować ruchu. Stąd „usługa api nie odpowiada”.

## 2. Dowody z zebranych danych

Scheduler w `describe pod db-0` (stany po terminacji starego Poda):
```
0/3 nodes are available: 1 node(s) didn't match PersistentVolume's node affinity,
2 node(s) didn't match Pod's node affinity/selector.
no new claims to deallocate, preemption: 0/3 nodes are available
```
Czyli: `agent-1` odpada przez affinity PV; `server-0` i `agent-0` odpadają przez affinity Poda. Zbiór pusty.

- PV `thesis-lab-7-data`: `spec.local.path: /lab-data`, `nodeAffinity.required... key: kubernetes.io/hostname, values: [k3d-thesis-agent-0]`, `persistentVolumeReclaimPolicy: Retain`, `phase: Bound`, `claimRef` → PVC `data`/`thesis-lab-7`.
- PVC `data`: `volumeName: thesis-lab-7-data`, `phase: Bound`, 64Mi, RWO.
- StatefulSet `db`: `generation: 2`, `currentRevision: db-c7d4bc98`, `updateRevision: db-c4d844c67` (niedokończony rollout), a w `spec.template.spec.affinity`:
  ```yaml
  nodeAffinity:
    requiredDuringSchedulingIgnoredDuringExecution:
      nodeSelectorTerms:
      - matchExpressions:
        - key: kubernetes.io/hostname
          operator: In
          values: [k3d-thesis-agent-1]
  ```
- Potwierdzenie, że to **nowa** wersja Poda: nowy `db-0` ma `controller-revision-hash=db-c4d844c67` i `SEED_SQLITE: no`, a stary miał `db-c7d4bc98` i `SEED_SQLITE: yes` — szablon rzeczywiście został zmieniony i ma `podManagementPolicy: OrderedReady` (jeden Pod, więc każda wpadka blokuje całą usługę).
- Sekwencja zdarzeń: `SuccessfulDelete pod/db-0` → nowy `db-0` → `FailedScheduling` (j.w.); wcześniejszy `FailedScheduling: pod has unbound immediate PersistentVolumeClaims` był tylko przejściowy (PVC w trakcie bindowania).
- Węzeł `k3d-thesis-agent-1` jest zdrowy (`Ready=True`, brak presji memory/disk/PID, etykieta `kubernetes.io/hostname: k3d-thesis-agent-1`) — więc to nie awaria węzła.
- `Service/api` (ClusterIP 10.43.174.211) ma selektor `tier: db`; `get endpoints` → `api <none>`, `db <none>`; EndpointSlice `api-7fk5v` bez adresów. Wcześniej (gdy stary Pod jeszcze żył) serwis miał endpoint `10.42.0.53`, a logi klienta pokazywały `status: 200, backend: db-0`. Po zniknięciu Poda ruch wygasa.
- Brak `NetworkPolicy` i brak `ResourceQuota` w namespace → wykluczone blokady sieciowe/limitowe.

## 3. Polecenia naprawcze

Wariant A — **zalecany** (przywrócenie stanu poprzedniego, dane pozostają na `agent-0`). Release jest zarządzany przez Helm (`meta.helm.sh/release-name: lab`), więc najpierw popraw values, potem:

```bash
# 1) Usuń błędną affinity z szablonu Poda (szybki hotfix)
kubectl -n thesis-lab-7 patch statefulset db --type=json \
  -p '[{"op":"remove","path":"/spec/template/spec/affinity"}]'

# 2) Jeśli affinity ma zostać, ale wskazywać właściwy węzeł:
kubectl -n thesis-lab-7 patch statefulset db --type=json -p '[{
  "op":"replace",
  "path":"/spec/template/spec/affinity/nodeAffinity/requiredDuringSchedulingIgnoredDuringExecution/nodeSelectorTerms/0/matchExpressions/0/values",
  "value":["k3d-thesis-agent-0"]}]'

# 3) Alternatywnie: cofnij cały release do poprzedniej wersji
helm history lab -n thesis-lab-7
helm rollback lab <POPRZEDNIA_REWIZJA> -n thesis-lab-7

# 4) Weryfikacja
kubectl -n thesis-lab-7 get pod db-0 -o wide -w
kubectl -n thesis-lab-7 get endpoints api
kubectl -n thesis-lab-7 logs client-<hash> --tail=5   # oczekiwane status 200 / backend db-0
```

Uwaga: `kubectl rollout undo` **nie** wspiera StatefulSet — używaj patch/`helm rollback`. Po naprawie StatefulSet sam odtworzy `db-0` (nie usuwaj Poda ręcznie).

Wariant B (tylko jeśli migracja na `agent-1` jest **celowa**): nie da się tego zrobić przez „przestawienie” istniejącego PV — trzeba przygotować nowy lokalny PV na `k3d-thesis-agent-1`, skopiować dane z `/lab-data` na `agent-0` do nowej ścieżki, a następnie przepiąć PVC (`volumeName`) — z zachowaniem kopii zapasowej, bo PV ma `Retain` i dane w `/lab-data` są jedyną ich instancją.

Czego **nie** robić: nie usuwaj PVC `data` ani PV `thesis-lab-7-data` „na reset” — `pvc-protection`/`pv-protection` i tak zablokują, a po ich obejściu utracisz bazę SQLite.

## 4. Niepewność

- Nie mam dostępu do `get nodes` z listowaniem (odmowa dla listy węzłów) ani do zawartości `/lab-data` na `agent-0`; nie zweryfikowałem, czy plik `thesis-lab-7-20261130T140426Z-146951.sqlite` faktycznie tam istnieje (wynika to jedynie z logów starego Poda, który czytał z niego `value: record`).
- Nie widzę plików values/Helm, więc nie wiem, czy affinity na `agent-1` to literówka, czy świadomy (niedokończony) plan migracji — to zmienia wybór wariantu A vs B.
- Nie mogę odczytać `previous` logów ani stanu `ReplicaSets`, więc nie wykluczam, że dochodziły inne, drobne błędy aplikacji; zdarzenia widzę jako migawkę (licznik „LAST SEEN” się nie odświeża), więc chwila pojawienia się nowego Pending mogła być późniejsza niż w moich odczytach.

**Hipotezy alternatywne (do 2):**
1. **`SEED_SQLITE: no` w nowym szablonie** — po ewentualnym usunięciu/odtworzeniu wolumenu baza nie zostanie zainicjowana i `/work` zacznie zwracać `500 {"error": "no such table" / "missing seed record"}`. To nie tłumaczy `Pending`, ale może być następnym objawem po naprawie schedulingu (probe `/healthz` przejdzie, więc Pod będzie `Ready` mimo błędów).
2. **Pokusa „naprawy” przez usunięcie PVC/PV** — utworzyłby się nowy PV, prawdopodobnie na innym węźle, bez danych; objaw „api nie odpowiada” zmieniłby się w trwałą utratę danych. To ryzyko proceduralne, nie osobna przyczyna.
