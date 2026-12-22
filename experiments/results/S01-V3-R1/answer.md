ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm: nieodświeżony („zamrożony”) adres zależności w zmiennej środowiskowej kontenera api-a, wzięty z ConfigMapy `settings` przed poprawką.**

Konkretnie: pod `api-a-775fffc6b9-8dc89` (Deployment `api-a`, węzeł `k3d-thesis-agent-0`) ma w środowisku `UPSTREAM=http://missing-db/work` — wartość odczytaną z ConfigMapy `settings` w chwili startu kontenera. ConfigMapa `settings` zawiera już poprawną wartość `upstream: http://db/work` (to była „poprawka”), ale `valueFrom.configMapKeyRef` **nie jest propagowane do działającego kontenera** — wymaga restartu poda. W efekcie każde żądanie `GET /work` (operacja odczytu danych przez `db`) kończy się błędem DNS `Name does not resolve` dla hosta `missing-db` i zwrotem HTTP 500.

Jednocześnie pod `api-b-bb7469ff8-vbbvh` (nowy RS `api-b-bb7469ff8`, utworzony po poprawce) ma już `upstream: http://db/work` i zwraca 200. Oba pody mają etykietę `tier=api`, więc są endpointami `Service/api` → kube-proxy rozkłada ruch na oba → **stąd „część żądań 500, część działa poprawnie”**.

## 2. Dowody z zebranych danych

- Logi `api-a-775fffc6b9-8dc89` (setki wpisów): `{"event":"request","status":500,"backend":"api-a-...","upstream":{"stage":"dns","error":"[Errno -2] Name does not resolve","host":"missing-db"}}` — czyli api-a ma w env `missing-db`, a nie `db`.
- Logi `api-b-bb7469ff8-vbbvh`: `{"event":"listen","upstream":"http://db/work"}` oraz `{"status":200,...,"upstream":{"backend":"db-5b5f4...","value":"record"}}` — nowy pod czyta poprawną wartość i poprawnie czyta dane z `db`.
- `ConfigMap/settings`: `data.upstream: http://db/work` (poprawna wartość), ale `Deployment/api-a` ma `env[UPSTREAM].valueFrom.configMapKeyRef: settings/upstream` — bez restartu pod zachowuje starą wartość.
- `Service/api` (ClusterIP 10.43.82.245, port 80) ma `selector: tier=api`; `EndpointSlice/api-smtn6` → `10.42.0.26` (api-a) **i** `10.42.2.28` (api-b), oba `ready: true` → ruch round-robin na „zły” i „dobry” pod.
- Logi `client-65c775f75d-sw926` (`URL=http://api/work`) pokazują przeplatanie: 500 od `api-a` (missing-db) i 200 od `api-b` (`value: "record"`) — dokładnie objaw z zgłoszenia, wyłącznie dla ścieżki `/work`.
- `Deployment/db` działa (`RESPONSE=record`, log `listen`), a jego log nie ma żadnych żądań od api-a → api-a nigdy nie dociera do `db` (bo nie rozwiązuje nazwy `missing-db`).
- Dodatkowo: `ReadinessProbe` to `/healthz`, który nie dotyka upstreamu → pod z zepsutą zależnością pozostaje `Ready` i dalej przyjmuje ruch (dlatego problem nie jest wyłapany przez probe).
- `Deployment/api-a` ma strategię `Recreate`, `annotation lab-revision: initial`; `api-b` ma obecnie `revision 2`, RS `api-b-6b45bcc9f` 0/0 (poprzednia wersja), `api-b-bb7469ff8` 1/1 — potwierdza, że poprawka trafiła tylko do nowego poda api-b.

## 3. Konkretne polecenia naprawcze

```bash
# 1) Restart podów api-a, aby ponownie odczytać ConfigMapę settings (env nie odświeża się sam)
kubectl rollout restart deployment/api-a -n thesis-lab-1

# alternatywnie (bardziej punktowo, bez zmiany szablonu):
kubectl delete pod api-a-775fffc6b9-8dc89 -n thesis-lab-1

# 2) Weryfikacja: nowy pod api-a musi zalogować poprawny upstream
kubectl logs -n thesis-lab-1 -l app=api-a --tail=5        # oczekiwane: "listen" ... "upstream":"http://db/work", potem status 200
kubectl logs -n thesis-lab-1 -l app=client --tail=20      # oczekiwane: wyłącznie status 200, "ok": true

# 3) Kontrola, że poprawka nie jest tylko doraźna (CM jest zarządzana Hełmem)
kubectl get configmap settings -n thesis-lab-1 -o yaml     # upstream musi być http://db/work
helm get values lab -n thesis-lab-1                        # w values.yaml też ustawić upstream: http://db/work

# 4) (opcjonalnie, aby uniknąć regresji) objąć zależność testem gotowości,
#    np. readinessProbe na /work zamiast /healthz — wtedy zły upstream wyłącza pod z ruchu
```

Polecenia są tylko do odczytu w warstwie diagnostycznej — narzędzie MCP udostępnia wyłącznie odczyt, więc powyższe `kubectl` należy wykonać w swoim środowisku operatorskim.

## 4. Niepewność

- Nie mam dostępu do `exec`/`env` w kontenerze, więc wartość `UPSTREAM` w api-a wnioskuję z logów aplikacji (host `missing-db` w błędzie DNS) — wniosek jest bardzo mocny, ale pośredni.
- Kolejność zdarzeń (najpierw start api-a, potem aktualizacja ConfigMapy `settings`) wnioskuję z czasów utworzenia podów i wyższego `resourceVersion` CM; dokładnego „zdarzenia poprawki” nie ma w Events.
- Nie widzę plików chartu Hełma, więc nie potwierdzę, czy `missing-db` nadal jest w `values.yaml` (ryzyko powrotu problemu przy kolejnym `helm upgrade`).
- Hipoteza alternatywna A: „resztkowy” endpoint `10.42.2.26` w `EndpointSlice/api-smtn6` (`ready:false, serving:true, terminating:true`) oraz churn Deploymentu `api-b` (`Recreate`, przejściowe 0/1) mógłby dawać sporadyczne błędy połączeń — ale wszystkie zaobserwowane odpowiedzi 500 pochodzą z api-a i mają pełne ciało JSON, więc to nie jest główna przyczyna; warto jednak posprzątać (jedna spójna wersja api-a/api-b).
- Hipoteza alternatywna B: awaria DNS/CoreDNS — odrzucona, bo api-b bez problemu rozwiązuje `db` i `api`; błędna jest dosłownie nazwa `missing-db`, której w namespace nie ma żadnego Service.
