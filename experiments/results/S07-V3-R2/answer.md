ODPOWIEDŹ KOŃCOWA

**1. Główna diagnoza (mechanizm + dotknięty zasób)**

Niespójność „przypięcia do węzła” między szablonem Podów StatefulSet `db` a lokalnym PersistentVolume `thesis-lab-7-data`. Nowa wersja rewizji (`db-857b86b689`, generation 2 StatefulSet) wymusza `nodeAffinity: kubernetes.io/hostname In [k3d-thesis-agent-1]`, a związany PVC `data` → PV `thesis-lab-7-data` to wolumen **local** (`path: /lab-data`) z niezmiennym `nodeAffinity` na **k3d-thesis-agent-0**. Po aktualizacji rolling update usunął stary Pod `db-0` (na agent-0) i próbuje utworzyć nowy na agent-1, gdzie nie ma ani wolumenu, ani danych → Pod `db-0` jest **Pending** (FailedScheduling, „volume node affinity conflict”), mimo że PVC jest `Bound`. W konsekwencji Service `api` (selektor `tier=db`, czyli de facto ten sam Pod bazy) ma pusty EndpointSlice → klient dostaje „connection refused/timeout”.

**2. Dowody z zebranych danych**

- `get pods -n thesis-lab-7 -o wide`: `db-0  0/1  Pending  <none>  <none>`; wcześniej `db-0  1/1 Terminating` na `k3d-thesis-agent-0`.
- `describe pod db-0`: `Status: Pending`, `PodScheduled False`, `controller-revision-hash=db-857b86b689`, Event:
  `Warning FailedScheduling: 0/3 nodes are available: 1 node(s) didn't match PersistentVolume's node affinity, 2 node(s) didn't match Pod's node affinity/selector...`
- `get statefulset db -o yaml`: `template.spec.affinity.nodeAffinity...values: [k3d-thesis-agent-1]`; `updateRevision: db-857b86b689` vs `currentRevision: db-6b6bbf7f44` (czyli trwa roll-out nowej rewizji); `persistentVolumeClaimRetentionPolicy: Retain`.
- Stary, działający Pod `db-0` (rewizja `db-6b6bbf7f44`) miał affinity na `k3d-thesis-agent-0` i `SEED_SQLITE=yes`; nowy szablon ma `SEED_SQLITE=no` — dowód zmiany konfiguracji w „aktualizacji”.
- `get pv thesis-lab-7-data -o yaml`: `spec.local.path: /lab-data`, `persistentVolumeReclaimPolicy: Retain`, `nodeAffinity.required...values: [k3d-thesis-agent-0]`, `status.phase: Bound`; PVC `data`: `phase: Bound`, `volumeName: thesis-lab-7-data`, storageClassName `""`.
- `get nodes k3d-thesis-agent-1`: węzeł istnieje i jest `Ready` (więc to nie brak węzła, a konflikt z wolumenem).
- `get endpointslices api-9qgl7`: `endpoints: null` (brak gotowych endpointów); wcześniej endpoint `10.42.0.52` miał `ready: false, terminating: true`.
- `logs client-...`: wcześniej `status: 200 {"backend":"db-0","value":"record"}` (przed usunięciem Poda), po usunięciu: `status: 0, "error": "[Errno 111] Connection refused"` / `"timed out"` do `http://api/work`.
- Brak ResourceQuota w namespace (`items: []`) — wyklucza limit jako przyczynę; brak innych zdarzeń błędów poza scheduling/readiness.

**3. Konkretne polecenia naprawcze (przywrócenie działania bez utraty danych)**

Wariant zalecany — cofnąć przypięcie szablonu do agent-0 (lokalny PV sam wymusi ten węzeł):

```bash
# 1) Revert affinity w szablonie StatefulSet (najlepiej przez wartości Helm chartu, np. nodeAffinity/nodeSelector = k3d-thesis-agent-0)
kubectl -n thesis-lab-7 patch statefulset db --type=merge -p \
'{"spec":{"template":{"spec":{"affinity":{"nodeAffinity":{"requiredDuringSchedulingIgnoredDuringExecution":{"nodeSelectorTerms":[{"matchExpressions":[{"key":"kubernetes.io/hostname","operator":"In","values":["k3d-thesis-agent-0"]}]}]}}}}}}}'

# alternatywnie: usunąć affinity Poda całkowicie (scheduler użyje nodeAffinity z PV)
# kubectl -n thesis-lab-7 patch statefulset db --type=json -p='[{"op":"remove","path":"/spec/template/spec/affinity"}]'

# 2) Wymusić odtworzenie Pending Poda nowej rewizji (StatefulSet zrobi to sam po zmianie rewizji)
kubectl -n thesis-lab-7 delete pod db-0

# 3) Weryfikacja
kubectl -n thesis-lab-7 get pods -o wide
kubectl -n thesis-lab-7 describe pod db-0
kubectl -n thesis-lab-7 get endpointslices -l kubernetes.io/service-name=api
kubectl -n thesis-lab-7 logs deploy/client --tail=20
```

Uwaga: po powrocie na agent-0 baza odczyta istniejący plik `/lab-data/thesis-lab-7-20261130T140224Z-144542.sqlite` (tryb read-only, `SELECT ... FROM records`), więc `api/work` powinno znów zwracać 200.

**4. Niepewność**

- Nie mam dostępu do systemu plików węzłów, więc nie mogę zweryfikować zawartości `/lab-data` na agent-0 (czy plik SQLite i rekord istnieją) ani tego, czy na agent-1 jest kopia danych. Nie mogę też odczytać wartości Helm release `lab` — nie wiem, czy zmiana affinity była zamierzona.
- Nie mogę potwierdzić, czy `spec.nodeAffinity` PV da się zmienić „w miejscu” (dla wolumenów local jest to zwykle ograniczone) — stąd zalecenie wariantu z powrotem na agent-0.
- Wniosek o „Pendning z powodu konfliktu z wolumenem” opiera się na jednym komunikacie schedulera, ale jest on jednoznaczny i spójny z affinity Poda i PV.

**Hipotezy alternatywne (maks. 2)**

- **H1 — zamierzona migracja bazy na k3d-thesis-agent-1:** wtedy poprawną naprawą jest przeniesienie danych: zatrzymanie Poda, skopiowanie `/lab-data` z agent-0 na agent-1 (poza możliwościami użytego narzędzia MCP), a następnie nowy PV/PVC związany z agent-1 (lub zmiana `spec.nodeAffinity` PV na agent-1 po skopiowaniu danych). Bez kopii danych sam „udany” scheduling da inną awarię.
- **H2 — baza wystartuje, ale `/work` zwróci 500:** nowy szablon ma `SEED_SQLITE=no`; jeśli Pod wyląduje na węźle bez pliku bazy (np. agent-1 z pustym katalogiem), aplikacja odpowie `500 {"error":"unable to open database file"/"missing seed record"}`, a `api` będzie „odpowiadać, ale błędnie”. To objaw wtórny, który może maskować właściwą przyczynę — dlatego po naprawie schedulingu trzeba sprawdzić logi `db-0` (event `request`) i ewentualnie ustawić tymczasowo `SEED_SQLITE=yes` (bezpieczne, bo `INSERT OR IGNORE`).
