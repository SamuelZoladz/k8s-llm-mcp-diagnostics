ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm:** do usługi `api` (Service z selektorem `tier=api`) trafiają jednocześnie **dwa różne, niespójne pody API**, a jeden z nich trzyma **nieaktualną wartość zmiennej środowiskowej `UPSTREAM` z ConfigMapy `settings`**. „Poprawka” została wdrożona jako nowy ReplicaSet `api-b` po zmianie wpisu `upstream` w ConfigMapie (`http://missing-db/work` → `http://db/work`), ale **stary pod `api-a-775fffc6b9-zppls` nie został odtworzony**, więc nadal ma wstrzykniętą przy starcie wartość `http://missing-db/work`. Zmienne z ConfigMapy nie są odświeżane w działającym kontenerze – potrzebny jest restart poda.

**Dotknięty zasób:** pod `thesis-lab-1/api-a-775fffc6b9-zppls` (Deployment `api-a`, RS `api-a-775fffc6b9`) za Service `api` → zwraca **HTTP 500 tylko na ścieżce `/work`, czyli na operacjach wymagających odczytu danych z upstreamu `db`**. Pod `api-b-bb7469ff8-hmtzv` robi to samo poprawnie (200). Ponieważ oba są endpointami jednej usługi, klient dostaje odpowiedzi naprzemiennie 200/500.

## 2. Dowody z zebranych danych

- **Service `api`**: `selector: tier=api`, port 80 → `targetPort: http`. Oba Deploymenty (`api-a`, `api-b`) mają w template label `tier: api`, więc **oba są w endpointach**.
- **EndpointSlice `api-4kgqr`** zawiera dwa gotowe adresy: `10.42.0.28` (`api-a-775fffc6b9-zppls`) i `10.42.2.31` (`api-b-bb7469ff8-hmtzv`) – oba `ready: true`.
- **ConfigMap `settings`** (aktualny stan): `upstream: http://db/work`.
- **Log startowy poda `api-b`** (utworzony 13:13:59): `{"event":"listen", ..., "upstream":"http://db/work"}` → poprawna wartość.
- **Logi żądań poda `api-a`** (kontener wystartował 13:13:25, `describe` potwierdza `Started: 14:13:25`): wyłącznie
  `{"event":"request","status":500,...,"upstream":{"stage":"dns","error":"[Errno -2] Name does not resolve","host":"missing-db"}}` → pod próbuje rozwiązać nazwę **`missing-db`**, czyli stary wpis z ConfigMapy.
- **Logi `api-b`**: `{"status":200,...,"upstream":{"backend":"db-5b4f5dfbc4-mw7vg","value":"record"}}`.
- **Logi klienta** – naprzemiennie: `status 200` z `backend: api-b-...` i `status 500` z `backend: api-a-...`, dokładnie współgrające z logami `db` (200 na `/work`) – to potwierdza „część działa, część nie”.
- **Wykluczenia:** brak NetworkPolicies w namespace, brak PVC (baza nie czyta SQLite, `db` ma tylko `RESPONSE=record` i odpowiada 200), readiness probe `/healthz` **nie sprawdza upstreamu**, więc wadliwy pod pozostaje `Ready` i dalej dostaje ruch.
- **Kontekst wdrożenia:** `api-a` ma `lab-revision: initial`, `api-b` `lab-revision: b`; wcześniejszy RS `api-b-6b45bcc9f` (start 13:13:25, też ze starą wartością) został zescalowany do 0 i zastąpiony nowym RS `bb7469ff8` — typowy objaw „poprawki” wdrożonej bez odtworzenia starego poda.

## 3. Konkretne polecenia naprawcze

```bash
# 1) Odtworzenie poda api-a, aby wstrzyknął aktualną wartość UPSTREAM z ConfigMapy settings
kubectl -n thesis-lab-1 rollout restart deployment/api-a
kubectl -n thesis-lab-1 rollout status deployment/api-a --timeout=120s

# 2) Weryfikacja: nowy pod api-a musi logować upstream=http://db/work i status 200
kubectl -n thesis-lab-1 get pods -l tier=api -o wide
kubectl -n thesis-lab-1 logs -l app=api-a --tail=20
kubectl -n thesis-lab-1 logs -l app=client --tail=20   # oczekiwane 100% "status":200,"ok":true
```

Dodatkowo (zalecane, aby problem nie wrócił):
```bash
# 3) Readiness probe powinien zależeć od zależności, nie tylko od /healthz – inaczej wadliwy pod zostaje w endpointach
#    (w kodzie: /healthz ma zwracać 503, gdy test odczytu/upstreamu nie przechodzi)
# 4) Włączenie ponownego rolloutu przy każdej zmianie ConfigMapy – np. checksum/config annotation w PodTemplate
#    lub hash wpisu w labelu/annotation template, aby "helm upgrade" zawsze odtwarzał pody
# 5) Rozważenie rozdzielenia ruchu: jeden aktywny Deployment API za Service (np. selektor tier=api + wersja),
#    zamiast dwóch niezależnych Deploymentów o tym samym labelu tier=api
```
Jeśli `api-b` jest wersją docelową, a `api-a` miało zostać wycofane: alternatywnie `kubectl -n thesis-lab-1 scale deployment/api-a --replicas=0` (natychmiast usuwa 500, ale też połowę zdolności obsługi).

## 4. Niepewność

- Nie mam dostępu do `kubectl exec`, więc wartości `UPSTREAM` w działających podach odczytuję pośrednio z logów; wniosek o kolejności zdarzeń (edycja `settings` ok. 13:13:5x) opieram na czasach startu kontenerów, a nie na historii zmian ConfigMapy.
- Nie widzę zawartości chartu Helm (`deployment.kubernetes.io/revision`), więc nie wiem, czy źródło prawdy (`values.yaml`) też jeszcze zawiera `missing-db` — jeśli tak, kolejny `helm upgrade` może ponownie zepsuć konfigurację.
- Nie da się wykluczyć, że intencją było trzymanie w usłudze wyłącznie `api-b` — wtedy właściwą naprawą jest skalowanie `api-a` do 0, a nie restart.

**Hipotezy alternatywne (max 2):**
1. **Nieaktualny stan po `helm upgrade` w ogóle (dryf konfiguracji):** gdyby `restart` nie pomógł i nowy pod `api-a` też logował `missing-db`, to źródłem jest chart/values (albo inna kopia wpisu `upstream`), a nie sam „stale env” w podzie.
2. **Limit/awaria zależności `db` przy odczytach:** pod `db` mógłby zwracać 500 przy odczycie (np. `SQLITE_PATH` na wolumenie tylko-do-odczytu bez pliku), co dawałoby te same objawy. Dane to odrzucają: `db` nie ma `SQLITE_PATH`, brak PVC, a jego logi pokazują wyłącznie `status 200` na `/work`, więc 500 pochodzi z warstwy `api-a` (błąd DNS `missing-db`), nie z bazy.
