ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza (mechanizm + dotknięty zasób)

**Mechanizm: rozwiązywanie krótkiej nazwy DNS w obrębie własnej przestrzeni nazw (namespace-local short name resolution) + „sobowtór” usługi `catalog` w `thesis-lab-4`.**

Klient (deployment `client` w `thesis-lab-4`) ma `URL=http://catalog/work` — czyli **krótką nazwę** `catalog`. Pod ma `dnsPolicy: ClusterFirst`, więc resolver dokleja kolejno `thesis-lab-4.svc.cluster.local`, `svc.cluster.local`, `cluster.local`. Pierwszy pasujący wpis to `catalog.thesis-lab-4.svc.cluster.local` (ClusterIP `10.43.25.80`), a nie `catalog.thesis-lab-4-peer.svc.cluster.local` (ClusterIP `10.43.42.103`).

Efekt: żądanie trafia do **lokalnego** deploymentu `catalog` w `thesis-lab-4`, który ma `RESPONSE=dataset-b`, a nie do oczekiwanego `catalog` w `thesis-lab-4-peer`, który ma `RESPONSE=dataset-a`. Dlatego status HTTP jest poprawny (200 — usługa odpowiada prawidłowo na `/work`), ale „value” jest nieoczekiwane. Oczekiwana wartość w kliencie (`EXPECTED=dataset-a`) już jest ustawiona — źródłem problemu jest wyłącznie adres, nie logika klienta.

Dotknięty zasób: `deployment/client` w `thesis-lab-4` (zmienna `URL`), we współdziałaniu z `deployment/catalog` + `service/catalog` w `thesis-lab-4`. Brak jakiejkolwiek NetworkPolicy — ruch nie jest blokowany, jest tylko kierowany „obok”.

## 2. Dowody z zebranych danych

- Logi klienta (`thesis-lab-4/client-f7fcf8c46-vtlrp`), powtarzalne co 0,5 s:
  `{"url": "http://catalog/work", "status": 200, "ok": false, "response": {"backend": "catalog-5df7b75cbd-lz5q2", "value": "dataset-b"}}`
  → `ok:false`, bo `EXPECTED=dataset-a`, a backend to pod z `thesis-lab-4`.
- Logi `catalog-5df7b75cbd-lz5q2` (`thesis-lab-4`): seria `{"event":"request","status":200,"value":"dataset-b"}` — to ten pod obsługuje ruch klienta.
- Logi `catalog-b7776fd47-g29sb` (`thesis-lab-4-peer`): tylko `{"event":"listen","port":8080,...}` — **zero żądań** dotarło do peera.
- Endpoints/EndpointSlice `catalog` w `thesis-lab-4`: `10.42.2.44` → `catalog-5df7b75cbd-lz5q2` (ns `thesis-lab-4`); w `thesis-lab-4-peer`: `10.42.2.45` → `catalog-b7776fd47-g29sb`. Obie usługi mają identyczny selektor `tier=catalog`, ale usługa jest namespace-scoped — nie „przecieka” między namespace’ami; problemem jest nazwa użyta przez klienta.
- Spec `deployment/catalog` w `thesis-lab-4`: `RESPONSE=dataset-b`; w `thesis-lab-4-peer`: `RESPONSE=dataset-a`. Potwierdza źródło „nieoczekiwanych danych”.
- `get networkpolicies` w obu namespace’ach: `items: []` — brak polityk sieciowych (wyklucza blokadę ruchu i tłumaczy czysty HTTP 200).
- `service/catalog` w obu ns: typ `ClusterIP`, port 80 → targetPort `http` (8080), bez `ExternalName` — brak nietypowego przekierowania na poziomie Service.

## 3. Konkretne polecenia naprawcze

Docelowo klient ma korzystać z usługi peera — użyj FQDN, aby pominąć wyszukiwanie w search-path:

```bash
kubectl -n thesis-lab-4 set env deployment/client \
  URL=http://catalog.thesis-lab-4-peer.svc.cluster.local/work
```

(alternatywnie, przez patch — zachowując `EXPECTED=dataset-a`):

```bash
kubectl -n thesis-lab-4 patch deployment client --type=strategic -p \
'{"spec":{"template":{"spec":{"containers":[{"name":"app","env":[
{"name":"EXPECTED","value":"dataset-a"},
{"name":"URL","value":"http://catalog.thesis-lab-4-peer.svc.cluster.local/work"}]}]}}}}'
```

Weryfikacja:

```bash
kubectl -n thesis-lab-4 rollout status deployment/client
kubectl -n thesis-lab-4 logs deploy/client --tail=5        # oczekiwane: "ok": true, value "dataset-a", backend catalog-b7776fd47-...
kubectl -n thesis-lab-4-peer logs deploy/catalog --tail=5  # pojawią się event=request
```

Jeżeli lokalny `catalog` w `thesis-lab-4` jest pozostałością po migracji (a nie celowo częścią tego namespace’u), warto go usunąć, aby krótka nazwa `catalog` nie mogła już kierować ruchu w złe miejsce:

```bash
kubectl -n thesis-lab-4 delete deployment catalog
kubectl -n thesis-lab-4 delete service catalog
```

Uwaga: samo usunięcie lokalnej usługi **nie naprawi** klienta — krótka nazwa `catalog` nie rozwiąże się wtedy wcale (nie ma fallbacku do innego namespace’u). Zmiana `URL` na FQDN jest konieczna.

## 4. Niepewność

- Nie mogłem wykonać `exec`/`nslookup` w podzie, więc ścieżka rozwiązywania DNS jest wnioskowana z `dnsPolicy: ClusterFirst` i standardowego search-path, a nie zaobserwowana bezpośrednio; potwierdzeniem pośrednim jest brak ruchu w logach peera i ruch w logach lokalnego `catalog`.
- Nie wiem, czy lokalny `catalog` w `thesis-lab-4` jest zamierzony (np. środowisko testowe z `dataset-b`) czy to omyłkowe wdrożenie tej samej release „lab” do dwóch namespace’ów — wpisy Helm (`meta.helm.sh/release-name: lab`) są identyczne w obu, więc intencji nie da się rozstrzygnąć z klastra. Stąd dwie wskazówki: jeśli lokalny katalog ma zostać, wystarczy FQDN; jeśli nie — dodatkowo usunięcie duplikatu.

Hipotezy alternatywne (maks. 2):
1. **Pozostałość/duplikat wdrożenia Helm** — `catalog` w `thesis-lab-4` został utworzony przez pomyłkę przy migracji (ta sama nazwa release `lab`, ten sam ConfigMap `lab-app`), a nie przez zmianę konfiguracji klienta; wtedy „właściwą” naprawą jest usunięcie lokalnego katalogu i ustawienie FQDN — efekt końcowy identyczny, inna jest przyczyna źródłowa.
2. **Nadpisanie zmiennej `URL` poza manifestem** — np. `URL` został ustawiony ręcznie/`kubectl set env` przy przenoszeniu klienta, bez aktualizacji chartu; wtedy poprawka „na żywo” zostanie cofnięta przy następnym `helm upgrade` i trzeba ją utrwalić w values/manifeście (FQDN zamiast krótkiej nazwy).
