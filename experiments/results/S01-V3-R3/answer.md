ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Usługa `api` (ClusterIP, selektor `tier=api`) rozdziela ruch między dwa pody z różną, „zamrożoną” konfiguracją: `api-a-775fffc6b9-78wf9` (10.42.0.30) i `api-b-bb7469ff8-xtljw` (10.42.0.32).**

- Poprawka została wprowadzona do ConfigMap `settings` (`upstream: http://db/work`), ale **wartość `UPSTREAM` jest wstrzykiwana do kontenera tylko raz – przy starcie** (`configMapKeyRef` → zmienna środowiskowa, brak hot-reloadu).
- Pod `api-a` wystartował **przed** poprawką ConfigMap (13:15:40) i do dziś trzyma w pamięci `UPSTREAM=http://missing-db/work` — host, który nie istnieje w DNS (nie ma Service `missing-db`). Każde żądanie `/work` (operacja wymagająca odczytu danych z `db`) kończy się błędem DNS → **HTTP 500**.
- Pod `api-b` wystartował **po** poprawce (13:16:15) i ma `UPSTREAM=http://db/work` → **HTTP 200**.
- Ponieważ oba pody są `Ready` i oba są w EndpointSlice, ~50% żądań trafia na zepsutą replikę → objaw „część żądań 500, część działa”.
- Dodatkowy mechanizm „ukrywający” awarię: `readinessProbe` wskazuje tylko `/healthz`, który **nie sprawdza zależności (DB)**, więc zepsuta replika nigdy nie wypada z load-balancingu.

## 2. Dowody z zebranych danych

| Dowód | Treść |
|---|---|
| ConfigMap `settings` (stan aktualny) | `upstream: http://db/work`, `resourceVersion 6343` (zmieniona **po** utworzeniu podów: pod api-a ma rv 6323, utworzony 13:15:38) |
| Log `listen` poda api-a | `{"pod":"api-a-775fffc6b9-78wf9","event":"listen","upstream":"http://missing-db/work"}` (13:15:40) |
| Log `listen` nowego poda api-b | `{"pod":"api-b-bb7469ff8-xtljw","event":"listen","upstream":"http://db/work"}` (13:16:15) |
| Log poda api-a | stale `status: 500` + `"upstream":{"stage":"dns","error":"[Errno -2] Name does not resolve","host":"missing-db"}` |
| Log poda api-b | `status: 200, value: "record", upstream: {backend: db-5b4f5dfbc4-zb9n5}` |
| Log klienta | próbki naprzemienne: `500` z `backend: api-a-...` / `200` z `backend: api-b-...` (np. 13:16:29.382 → 500 api-a; 13:16:29.887 → 200 api-b) |
| Serwis/endpoints | `api` selektor `tier=api`; EndpointSlice `api-mjv7z` (generation 8) zawiera **oba** adresy: 10.42.0.30 (api-a, ready) i 10.42.0.32 (api-b, ready) |
| Brak hosta `missing-db` | `get services` → istnieją tylko `api` i `db`; brak jakiegokolwiek obiektu `missing-db` |
| Kod aplikacji (`lab-app/lab.py`) | `fetch()` robi `socket.getaddrinfo(host)`; błąd DNS → `status != 200` → `code = 500` |
| Readiness | `readinessProbe: /healthz` + w kodzie `/healthz` zwraca 200 niezależnie od `upstream` → brak sygnału o zepsutej replice |
| Deployments | `api-a` (annotation `lab-revision: initial`, 1/1 Ready – **nie przetoczył się z poprawką**) oraz `api-b` (`lab-revision: b`, 1/1 Ready, revision 2) – dwa niezależne Deploymenty pod jednym Service, strategia `Recreate` |

## 3. Polecenia naprawcze

```bash
# 1) Wymuś ponowne wstrzyknięcie poprawionego ConfigMap do api-a (env = wartość z momentu startu)
kubectl rollout restart deployment/api-a -n thesis-lab-1
kubectl rollout status deployment/api-a -n thesis-lab-1 --timeout=120s

# 2) Weryfikacja, że nowy pod api-a ma poprawny upstream
kubectl logs -n thesis-lab-1 -l app=api-a --tail=5          # oczekiwane: "upstream":"http://db/work", status 200
kubectl get pods -n thesis-lab-1 -o wide --show-labels
kubectl get endpointslice -n thesis-lab-1 -o wide

# 3) Test końcowy – brak 500 z api-a
kubectl logs -n thesis-lab-1 -l app=client --tail=20        # oczekiwane: same "status":200, ok:true
```

Zalecenia trwałe (aby klasa błędu nie wróciła):

```bash
# a) readiness sprawdzający zależność (DB), by zepsuta replika wypadała z Service
kubectl patch deployment api-a -n thesis-lab-1 --type=json -p \
 '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/work"}]'
kubectl patch deployment api-b -n thesis-lab-1 --type=json -p \
 '[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/work"}]'

# b) wymuszanie rolloutu przy każdej zmianie ConfigMap (np. Helm: checksum/config w anotacji podTemplate) – u Ciebie: Helm values + adnotacja
kubectl rollout restart deployment/api-a -n thesis-lab-1   # po każdej zmianie `settings`

# c) docelowo: jeden Deployment api z 2 replikami zamiast api-a + api-b pod wspólnym selektorem tier=api
#    (teraz każdy Deployment ma własny cykl życia i własną, rozjechaną konfigurację)
```

## 4. Niepewność

- Nie mam dostępu do historii zmian ConfigMap `settings` (widoczna tylko bieżąca wartość) — wniosek, że przed poprawką było `http://missing-db/work`, opieram na logach `listen` obu podów startujących przed/po edycji ConfigMapy.
- Narzędzie MCP jest tylko do odczytu — nie mogłem wykonać `rollout restart` ani sprawdzić stanu po naprawie; skuteczność potwierdzi log `listen` nowego poda api-a z `http://db/work` i brak 500 w logach klienta.
- Nie wiem, czy `api-a` i `api-b` to celowo dwie wersje (A/B), czy pozostałość po wdrożeniu — jeśli celowo, usunięcie/restart api-a musi być uzgodnione z właścicielem wdrożenia.

**Hipotezy alternatywne (odrzucone jako główna przyczyna):**
1. **Ruch do „starego” poda w stanie Terminating** – `api-b-6b45bcc9f-v8l9m` (10.42.0.31) przez kilkadziesiąt sekund był w EndpointSlice (widać go w pierwszym odczycie), ale ten pod miał identyczny błąd (`missing-db`) i już nie istnieje; nie tłumaczy utrzymujących się 500.
2. **Przejściowa niedostępność `db`** – event `Readiness probe failed: ... connection refused` dla `db-5b4f5dfbc4-zb9n5` dotyczył tylko startu; obecnie `db` jest 1/1 Ready i odpowiada 200 z `value: "record"`, więc nie generuje 500.
