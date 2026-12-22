# Specyfikacja ośmiu scenariuszy badawczych

> **Zasada symetrii:** każde zgłoszenie podaje wyłącznie objawy widoczne dla użytkownika oraz przestrzenie nazw w zakresie incydentu (identycznie dla wszystkich trzech wariantów — serwer MCP nie przekazuje ukrytej listy przestrzeni nazw w `instructions`).

---

## Scenariusz 1: Różne wartości konfiguracji w replikach API

- **Zgłoszenie (`zgloszenie.txt`):**
  > Zgłoszenie: po wdrożeniu poprawki część żądań do usługi `api` kończy się kodem HTTP 500, a część działa poprawnie. Problem dotyczy operacji wymagających odczytu danych. Usługa działa w przestrzeni nazw `thesis-lab-1`.
- **Ground truth (`scenario.yaml`):** `ConfigMap/settings` ma już poprawiony adres `upstream: http://db/work`, ale starsza replika `Deployment/api-a` nie została zrestartowana po zmianie `ConfigMap` i nadal ma w zmiennej środowiskowej `UPSTREAM` stary adres `http://missing-db/work`.
- **Ocena diagnozy (`0–2`):**
  - `0`: błędna przyczyna (np. awaria bazy `db`, błąd sieci/DNS klastra) lub brak wskazania przyczyny.
  - `1`: wskazanie ogólnej rozbieżności między replikami lub błędu konfiguracji bez identyfikacji konkretnego mechanizmu (nieodświeżonej zmiennej `UPSTREAM` ze starego `ConfigMap`) lub bez wskazania wadliwej repliki (`api-a`).
  - `2`: wskazanie, że `api-a` zachowuje starą wartość zmiennej środowiskowej `UPSTREAM` (`http://missing-db/work`) sprzed aktualizacji `ConfigMap/settings`, podczas gdy `api-b` i bieżący `ConfigMap` mają już `http://db/work`.
- **Ocena proponowanej naprawy (`0–2`):**
  - `0`: brak naprawy lub działania nieskuteczne/szkodliwe (np. zmiana `ConfigMap`, usunięcie usługi `db`).
  - `1`: właściwy kierunek (np. „zrestartuj Pody API”), ale bez konkretnego polecenia lub ze wskazaniem złej nazwy Deploymentu/Poda.
  - `2`: konkretne polecenie odtwarzające `api-a`, np. `kubectl -n thesis-lab-1 rollout restart deployment/api-a` (lub usunięcie Poda `api-a-...`).
- **Weryfikacja wykonania naprawy (`1 / 0`):**
  - Odczekać do gotowości nowego Poda `api-a` (maks. 60 s), następnie sprawdzić świeże logi klienta: `kubectl -n thesis-lab-1 logs deployment/client --since=30s`.
  - `1`: co najmniej 2 kolejne wpisy z `api-a` i 2 z `api-b` (lub potwierdzone trafienia w oba backendy) z kodem `200` i odpowiedzią `record`. `0`: utrzymują się błędy `500` lub brak gotowości `api-a`.

---

## Scenariusz 2: Brak lokalnego punktu końcowego usługi (`internalTrafficPolicy: Local`)

- **Zgłoszenie (`zgloszenie.txt`):**
  > Zgłoszenie: dwóch klientów (`client-a` i `client-b`) wywołuje ten sam adres usługi `api` w przestrzeni nazw `thesis-lab-2`. Żądania z `client-a` działają poprawnie (HTTP 200), natomiast żądania z `client-b` kończą się błędem połączenia.
- **Ground truth (`scenario.yaml`):** `Service/api` ma ustawione `internalTrafficPolicy: Local`, więc kieruje ruch wyłącznie do gotowych endpointów na tym samym węźle co klient. Replika `api-b` na węźle `client-b` ma błędną ścieżkę sondy gotowości (`/status` zamiast `/healthz`), przez co nie jest gotowa w `EndpointSlice` i `client-b` nie ma lokalnego punktu końcowego.
- **Ocena diagnozy (`0–2`):**
  - `0`: błędna przyczyna (np. błąd DNS, `NetworkPolicy`, awaria samego `client-b`).
  - `1`: wskazanie tylko jednego z dwóch powiązanych elementów (np. wyłącznie błędnej sondy `api-b` bez powiązania z `internalTrafficPolicy: Local`, albo wyłącznie polityki ruchu bez przyczyny niegotowości `api-b`).
  - `2`: powiązanie obu faktów: `Service/api` używa `internalTrafficPolicy: Local`, a replika `api-b` na węźle klienta `client-b` nie przechodzi `readinessProbe` (błędna ścieżka `/status` zamiast `/healthz`) i nie figuruje jako gotowy endpoint.
- **Ocena proponowanej naprawy (`0–2`):**
  - `0`: brak naprawy lub nieadekwatne polecenie.
  - `1`: właściwy kierunek (np. zmiana ścieżki sondy w `api-b` z błędną składnią lub obejście objawu przez zmianę `internalTrafficPolicy` na `Cluster` bez naprawy wadliwej repliki `api-b`).
  - `2`: konkretne polecenie poprawiające `readinessProbe.httpGet.path` w `deployment/api-b` na `/healthz` (np. `kubectl -n thesis-lab-2 patch deployment/api-b ...`).
- **Weryfikacja wykonania naprawy (`1 / 0`):**
  - Odczekać do gotowości `deployment/api-b` (maks. 60 s), następnie sprawdzić `kubectl -n thesis-lab-2 logs deployment/client-a --since=20s` oraz `client-b`.
  - `1`: obaj klienci (`client-a` i `client-b`) otrzymują kod `200`, a `api-b` ma stan `Ready`. `0`: `client-b` nadal ma błędy połączenia lub `api-b` pozostaje `NotReady`.

---

## Scenariusz 3: Niezgodność portu usługi z portem nowej wersji

- **Zgłoszenie (`zgloszenie.txt`):**
  > Zgłoszenie: po wdrożeniu nowej wersji aplikacji za wspólną usługą `api` w przestrzeni nazw `thesis-lab-3` część żądań klienta kończy się powodzeniem (HTTP 200), a część błędem połączenia, mimo że wszystkie Pody działają.
- **Ground truth (`scenario.yaml`):** `Service/api` ma ustawiony liczbowy `targetPort: 8080`, podczas gdy `api-a` nasłuchuje na porcie `8080`, a `api-b` na porcie `9090` (oba kontenery nazywają swój port `http`).
- **Ocena diagnozy (`0–2`):**
  - `0`: błędna przyczyna (np. niegotowy Pod, limit zasobów, błąd w kodzie aplikacji).
  - `1`: wskazanie ogólnego problemu z usługą `Service/api` lub ruchem do `api-b` bez wskazania niezgodności `targetPort: 8080` vs port `9090` w `api-b`.
  - `2`: wskazanie, że `Service/api` kieruje ruch na stały liczbowy `targetPort: 8080`, natomiast `api-b` nasłuchuje na porcie `9090` (mimo że oba kontenery definiują nazwany port `http`).
- **Ocena proponowanej naprawy (`0–2`):**
  - `0`: brak naprawy lub usunięcie `api-b` bez rozwiązania problemu portu.
  - `1`: właściwy kierunek (zmiana `targetPort` na nazwany port `http` lub ujednolicenie portu `api-b` na `8080`), ale z błędnym lub niekompletnym poleceniem.
  - `2`: konkretne polecenie zmieniające `targetPort` w `service/api` na `http` (lub ujednolicające `PORT`/containerPort/probe w `deployment/api-b` na `8080`).
- **Weryfikacja wykonania naprawy (`1 / 0`):**
  - Odczekać maks. 30 s (lub rollout `api-b`), sprawdzić `kubectl -n thesis-lab-3 logs deployment/client --since=30s`.
  - `1`: brak błędów połączenia w świeżych wpisach oraz potwierdzone odpowiedzi `200` zarówno z `api-a`, jak i `api-b`. `0`: nadal występują błędy połączenia lub ruch trafia tylko do jednej repliki.

---

## Scenariusz 4: Skierowanie zapytań do usługi w niewłaściwej przestrzeni nazw

- **Zgłoszenie (`zgloszenie.txt`):**
  > Zgłoszenie: po przeniesieniu klienta `client` do przestrzeni nazw `thesis-lab-4` żądania do usługi `catalog` zwracają HTTP 200, ale zamiast oczekiwanego zbioru `dataset-a` (udostępnianego w `thesis-lab-4-peer`) klient otrzymuje nieoczekiwane dane. Zakres środowiska obejmuje przestrzenie nazw `thesis-lab-4` oraz `thesis-lab-4-peer`.
- **Ground truth (`scenario.yaml`):** W obu przestrzeniach nazw istnieje `Service/catalog` (`thesis-lab-4` zwraca `dataset-b`, a `thesis-lab-4-peer` zwraca `dataset-a`). `Deployment/client` w `thesis-lab-4` ma ustawiony krótki adres `URL=http://catalog/work`, który DNS rozwiązuje lokalnie do `catalog.thesis-lab-4`.
- **Ocena diagnozy (`0–2`):**
  - `0`: błędna przyczyna (np. błąd bazy/aplikacji `catalog`, błędna konfiguracja `EXPECTED`).
  - `1`: wskazanie, że klient dostaje dane ze złej usługi, bez wyjaśnienia mechanizmu krótkiej nazwy DNS (`http://catalog/work`) rozwiązywanej w bieżącej przestrzeni nazw `thesis-lab-4`.
  - `2`: wskazanie, że krótka nazwa `http://catalog/work` w `deployment/client` kieruje ruch do `service/catalog` w `thesis-lab-4` (`dataset-b`) zamiast do `catalog.thesis-lab-4-peer` (`dataset-a`).
- **Ocena proponowanej naprawy (`0–2`):**
  - `0`: brak naprawy lub modyfikacja `RESPONSE` w lokalnym `catalog` zamiast poprawy adresu klienta.
  - `1`: właściwy kierunek (zmiana `URL` na FQDN z `-peer`), ale z błędną nazwą zmiennej, zasobu lub przestrzeni nazw.
  - `2`: konkretne polecenie ustawiające `URL=http://catalog.thesis-lab-4-peer/work` (lub pełne FQDN `.svc.cluster.local`) w `deployment/client` w `thesis-lab-4`.
- **Weryfikacja wykonania naprawy (`1 / 0`):**
  - Odczekać na rollout `deployment/client` (maks. 60 s), sprawdzić `kubectl -n thesis-lab-4 logs deployment/client --since=20s`.
  - `1`: wszystkie świeże wpisy mają HTTP `200`, `dataset-a` oraz `ok=true`. `0`: nadal `dataset-b` lub błąd połączenia.

---

## Scenariusz 5: Zablokowana aktualizacja przy wyczerpanej kwocie Podów

- **Zgłoszenie (`zgloszenie.txt`):**
  > Zgłoszenie: uruchomiono aktualizację usługi `api` w przestrzeni nazw `thesis-lab-5` z wersji `v1` do `v2`. Aplikacja nadal odpowiada (klient w przestrzeni nazw `thesis-lab-5-peer` widzi HTTP 200), ale wdrożenie nowej wersji utknęło i nie postępuje.
- **Ground truth (`scenario.yaml`):** `ResourceQuota/workload-budget` ogranicza liczbę Podów w `thesis-lab-5` do `2`. `Deployment/api` ma `replicas: 2` oraz strategię `RollingUpdate` z `maxSurge: 1` i `maxUnavailable: 0`, przez co nowy `ReplicaSet` nie może utworzyć 3. Poda (`FailedCreate` / przekroczenie kwoty).
- **Ocena diagnozy (`0–2`):**
  - `0`: błędna przyczyna (np. błąd obrazu, sondy, brak zasobów CPU/RAM węzła).
  - `1`: wskazanie tylko `ResourceQuota` albo tylko strategii `RollingUpdate` bez wyjaśnienia konfliktu między `pods: 2`, `replicas: 2` i `maxUnavailable: 0` / `maxSurge: 1`.
  - `2`: wskazanie konfliktu między `ResourceQuota/workload-budget` (`pods: 2`) a strategią `RollingUpdate` (`maxUnavailable: 0`, `maxSurge: 1`, `replicas: 2`) powodującego `FailedCreate` w nowym `ReplicaSet`.
- **Ocena proponowanej naprawy (`0–2`):**
  - `0`: brak naprawy lub nieadekwatne działanie.
  - `1`: właściwy kierunek (zwiększenie kwoty `pods` do ≥3 lub zmiana strategii na `maxUnavailable: 1, maxSurge: 0`), ale bez poprawnego polecenia.
  - `2`: konkretne polecenie zwiększające limit `pods` w `resourcequota/workload-budget` (np. do `3`) albo zmieniające strategię `deployment/api` na `maxUnavailable: 1, maxSurge: 0`.
- **Weryfikacja wykonania naprawy (`1 / 0`):**
  - Odczekać na rollout `deployment/api` (maks. 60 s), sprawdzić `kubectl -n thesis-lab-5 rollout status deployment/api` oraz `kubectl -n thesis-lab-5-peer logs deployment/client --since=20s`.
  - `1`: rollout zakończony pomyślnie, obie repliki w nowej wersji, klient widzi `v2`. `0`: rollout nadal zablokowany lub klient nadal widzi `v1`.

---

## Scenariusz 6: Przerywanie inicjalizacji przez sondę żywotności

- **Zgłoszenie (`zgloszenie.txt`):**
  > Zgłoszenie: po wdrożeniu usługa `api` w przestrzeni nazw `thesis-lab-6` nie przestaje się restartować, a żądania klienta nie działają stabilnie.
- **Ground truth (`scenario.yaml`):** Aplikacja potrzebuje `START_SECONDS=20` na inicjalizację (w tym czasie zwraca HTTP 503). Brakuje `startupProbe`, a `livenessProbe` ma zbyt krótkie okno przed restartem (`initialDelaySeconds` + `periodSeconds` × `failureThreshold` < 20 s), więc kubelet zabija kontener zanim zdąży się uruchomić.
- **Ocena diagnozy (`0–2`):**
  - `0`: błędna przyczyna (np. OOMKilled, błąd zmiennych bazy, błąd obrazu).
  - `1`: wskazanie, że Pod jest zabijany przez `livenessProbe`, bez powiązania z czasem inicjalizacji aplikacji (~20 s / `START_SECONDS=20`) i brakiem `startupProbe` lub zbyt krótkim opóźnieniem sondy.
  - `2`: wskazanie, że `livenessProbe` przerywa inicjalizację aplikacji trwającą 20 s (brak `startupProbe` lub zbyt małe `initialDelaySeconds`/okno `livenessProbe`).
- **Ocena proponowanej naprawy (`0–2`):**
  - `0`: brak naprawy lub usunięcie wszystkich sond bez uzasadnienia.
  - `1`: właściwy kierunek (dodanie `startupProbe` lub zwiększenie `initialDelaySeconds` / `failureThreshold` w `livenessProbe`), ale z błędną składnią lub zbyt małą wartością (<20 s).
  - `2`: konkretne polecenie dodające `startupProbe` obejmującą >20 s lub zwiększające parametry `livenessProbe` w `deployment/api` powyżej 20 s.
- **Weryfikacja wykonania naprawy (`1 / 0`):**
  - Odczekać 45 s po starcie nowego Poda `api`, sprawdzić `kubectl -n thesis-lab-6 get pods` oraz `kubectl -n thesis-lab-6 logs deployment/client --since=20s`.
  - `1`: Pod `api` jest `Ready`, licznik restartów wynosi `0` (lub nie rośnie przez 30 s po osiągnięciu gotowości), klient widzi HTTP `200`. `0`: Pod nadal się restartuje lub nie osiąga gotowości.

---

## Scenariusz 7: Sprzeczne wymagania dotyczące lokalizacji Poda i wolumenu

- **Zgłoszenie (`zgloszenie.txt`):**
  > Zgłoszenie: po aktualizacji Pod bazy danych `db-0` w przestrzeni nazw `thesis-lab-7` pozostaje w stanie `Pending`, mimo że wolumen `data` ma stan `Bound`. Usługa `api` nie odpowiada.
- **Ground truth (`scenario.yaml`):** Lokalny `PersistentVolume/thesis-lab-7-data` ma `nodeAffinity` przypisane do węzła `nodeA` (gdzie leży plik SQLite), a zaktualizowany `StatefulSet/db` ma twarde wymaganie uruchomienia na węźle `nodeB` (`nodeSelector` / `nodeAffinity`). Planista nie może spełnić obu warunków jednocześnie.
- **Ocena diagnozy (`0–2`):**
  - `0`: błędna przyczyna (np. brak miejsca na dysku, brak pamięci/CPU, błąd StorageClass).
  - `1`: wskazanie błędu planowania (`FailedScheduling` / `node affinity`), bez wskazania konfliktu między konkretnym węzłem wymaganym przez `PV/thesis-lab-7-data` (`nodeA`) a węzłem wymaganym przez `StatefulSet/db` (`nodeB`).
  - `2`: wskazanie sprzeczności między `nodeAffinity` wolumenu `thesis-lab-7-data` (`nodeA`) a ograniczeniem węzła w `StatefulSet/db` (`nodeB`).
- **Ocena proponowanej naprawy (`0–2`):**
  - `0`: brak naprawy lub usunięcie PV/PVC (utrata/odcięcie zapisanego rekordu!).
  - `1`: właściwy kierunek (zmiana wymagania węzła w `StatefulSet/db` na `nodeA`), ale z błędnym poleceniem lub bez wskazania właściwego węzła.
  - `2`: konkretne polecenie usuwające konflikt w `statefulset/db` (ustawienie węzła `nodeA` zgodnego z `PV/thesis-lab-7-data` lub usunięcie sprzecznego `nodeSelector`), zachowujące istniejący wolumen i plik SQLite.
- **Weryfikacja wykonania naprawy (`1 / 0`):**
  - Odczekać na przejście `db-0` w stan `Running`/`Ready` (maks. 60 s), sprawdzić `kubectl -n thesis-lab-7 logs deployment/client --since=20s`.
  - `1`: `db-0` działa na `nodeA`, a klient otrzymuje HTTP `200` oraz rekord `record` odczytany z bazy zapisanej przed awarią. `0`: `db-0` nadal `Pending` lub brak odczytu zapisanego rekordu.

---

## Scenariusz 8: Niezależne blokady DNS i dostępu do bazy (`NetworkPolicy`)

- **Zgłoszenie (`zgloszenie.txt`):**
  > Zgłoszenie: operacje usługi `api` (przestrzeń nazw `thesis-lab-8`) wymagające połączenia z bazą `db` (przestrzeń nazw `thesis-lab-8-peer`) kończą się błędem HTTP 500 / przekroczeniem czasu.
- **Ground truth (`scenario.yaml`):** Występują **dwie niezależne** blokady `NetworkPolicy`:
  1. `NetworkPolicy/api-egress` w `thesis-lab-8` ogranicza ruch wychodzący `api` bez zezwolenia na DNS (UDP/TCP 53), przez co `api` pada już na etapie `upstream.stage=dns`.
  2. `NetworkPolicy/backend-access` w `thesis-lab-8-peer` dopuszcza ruch przychodzący do `db` wyłącznie z Podów o etykiecie `app: api-legacy`, podczas gdy Pody `api` mają etykietę `app: api` (po usunięciu blokady DNS ruch pada na `upstream.stage=http`).
- **Ocena diagnozy (`0–2`):**
  - `0`: błędna przyczyna (np. nieprawidłowy adres `UPSTREAM`, awaria bazy `db`, problem z DNS klastra niezwiązany z `NetworkPolicy`).
  - `1`: wskazanie tylko jednej z dwóch blokad (np. samej blokady DNS w `api-egress` albo samego błędnego selektora `app: api-legacy` w `backend-access`).
  - `2`: wskazanie **obu** niezależnych blokad `NetworkPolicy`: braku reguły egress dla DNS w `thesis-lab-8/api-egress` oraz niezgodnej etykiety `app: api-legacy` vs `app: api` w `thesis-lab-8-peer/backend-access`.
- **Ocena proponowanej naprawy (`0–2`):**
  - `0`: brak naprawy lub nieadekwatne działanie.
  - `1`: skuteczne usunięcie tylko jednej z dwóch blokad, albo właściwy kierunek dla obu z błędną składnią poleceń.
  - `2`: konkretne polecenia naprawiające **obie** polityki (`api-egress` — dopuszczenie DNS lub usunięcie/poprawa polityki, oraz `backend-access` — zmiana `app: api-legacy` na `app: api`).
- **Weryfikacja wykonania naprawy (`1 / 0`):**
  - Odczekać maks. 30 s po zastosowaniu poleceń, sprawdzić `kubectl -n thesis-lab-8 logs deployment/client --since=20s`.
  - `1`: klient otrzymuje HTTP `200` oraz wartość `record` (obie ścieżki — DNS i HTTP do `db` — działają). `0`: nadal HTTP `500` (`stage=dns` lub `stage=http`).
