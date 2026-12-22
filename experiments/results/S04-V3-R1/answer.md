ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm: kolizja nazw usług między przestrzeniami nazw (namespace-local DNS) + nieaktualny adres w konfiguracji klienta.**

Klient w `thesis-lab-4` ma w zmiennej `URL` **krótką nazwę** `http://catalog/work`. Krótka nazwa jest rozwiązywana przez DNS wyszukiwaniem w domenie własnej przestrzeni nazw (`catalog` → `catalog.thesis-lab-4.svc.cluster.local`), więc ruch **nigdy nie trafia do `thesis-lab-4-peer`**. W `thesis-lab-4` istnieje bowiem druga, lokalna, w pełni zdrowa instancja usługi `catalog` (Deployment + Service + EndpointSlice), która zwraca `dataset-b` (env `RESPONSE=dataset-b`). Stąd HTTP 200 z „nieoczekiwanymi danymi” zamiast oczekiwanego `dataset-a`, który udostępnia katalog w `thesis-lab-4-peer` (env `RESPONSE=dataset-a`).

Dotknięty zasób: `Deployment/client` w `thesis-lab-4` (env `URL`), a pośrednio kolizja `Service/catalog` w `thesis-lab-4` z `Service/catalog` w `thesis-lab-4-peer`.

## 2. Dowody z zebranych danych

- `Deployment/client` (thesis-lab-4): `EXPECTED=dataset-a`, `URL=http://catalog/work` (krótka nazwa, bez FQDN).
- `Deployment/catalog` (thesis-lab-4): `RESPONSE=dataset-b`; `Deployment/catalog` (thesis-lab-4-peer): `RESPONSE=dataset-a`.
- `Service/catalog` w obu ns: typu ClusterIP, port 80→`http`, selector `tier=catalog`; **każdy** ma EndpointSlice wyłącznie z lokalnym podem:
  - thesis-lab-4 → `10.42.2.40` = `catalog-5df7b75cbd-p5dnx`
  - thesis-lab-4-peer → `10.42.2.41` = `catalog-b7776fd47-57nq5`
  Zatem nazwa `catalog` w ns `thesis-lab-4` jest w pełni rozwiązywalna lokalnie i nie ma żadnego mechanizmu przekierowania do peera (brak Service typu ExternalName w ns `thesis-lab-4`).
- Logi klienta (`client-f7fcf8c46-fsqhz`): po starcie chwilowe `Connection refused` (katalog jeszcze nie wystartował), potem stabilnie:
  `{"url":"http://catalog/work","status":200,"ok":false,"response":{"backend":"catalog-5df7b75cbd-p5dnx","value":"dataset-b"}}`
  – `ok:false`, bo `dataset-b` ≠ `EXPECTED=dataset-a`; backend wskazuje pod z ns `thesis-lab-4`, nie z peera.
- `NetworkPolicy` w obu ns: brak (`items: []`) → połączenia cross-namespace nie są blokowane, więc po zmianie adresu nic nie stoi na przeszkodzie (katalog peera odpowiada, jego log zawiera `{"event":"listen","port":8080}`).
- `ConfigMap/lab-app` w obu ns identyczny (ten sam kod `lab.py`); kod klienta porównuje `value` z `EXPECTED` — potwierdza, że oczekiwana wartość to `dataset-a`, a źródłem ma być usługa peera. Drobny artefakt: obiekty w `thesis-lab-4-peer` mają adnotację Helm `meta.helm.sh/release-namespace: thesis-lab-4`, co sugeruje skopiowanie/rendering tego samego release do drugiej ns.

## 3. Polecenia naprawcze

Główna naprawa – wskazać klientowi FQDN usługi peera:

```bash
kubectl -n thesis-lab-4 set env deployment/client \
  URL=http://catalog.thesis-lab-4-peer.svc.cluster.local/work

# równoważnie, przez patch (kolejność env: 0=PYTHONDONTWRITEBYTECODE, 1=EXPECTED, 2=URL):
kubectl -n thesis-lab-4 patch deployment client --type=json \
  -p '[{"op":"replace","path":"/spec/template/spec/containers/0/env/2/value","value":"http://catalog.thesis-lab-4-peer.svc.cluster.local/work"}]'
```

Weryfikacja:

```bash
kubectl -n thesis-lab-4 rollout status deployment/client
kubectl -n thesis-lab-4 get endpoints,endpointslices catalog     # dla ns peera
kubectl -n thesis-lab-4 logs deploy/client --tail=5               # oczekiwane: "ok": true, "value": "dataset-a", backend catalog-b7776fd47-57nq5
kubectl -n thesis-lab-4 exec deploy/client -- python -c \
  'import socket;print(socket.getaddrinfo("catalog.thesis-lab-4-peer.svc.cluster.local",80)[0][4])'
```

Opcjonalne porządki / utwardzenie (żeby ta sama pomyłka nie wróciła) – usunąć niepotrzebną lokalną kopię katalogu w `thesis-lab-4`:

```bash
kubectl -n thesis-lab-4 delete deployment catalog
kubectl -n thesis-lab-4 delete service catalog
```
(Uwaga: samo usunięcie lokalnego katalogu **nie naprawi** objawu – krótka nazwa `catalog` nie „spadnie” do innej ns; dałoby błąd DNS. Zmiana `URL` jest konieczna.)

Alternatywa bez zmiany `URL` (gdy adres musi pozostać `http://catalog/...`): w ns `thesis-lab-4` usunąć kolizyjny ClusterIP i utworzyć alias:

```bash
kubectl -n thesis-lab-4 delete service catalog
kubectl -n thesis-lab-4 create service externalname catalog \
  --external-name catalog.thesis-lab-4-peer.svc.cluster.local
# port 80 musi pozostać: ewentualnie Service ExternalName + port 80 w manifeście
```

## 4. Niepewność

- Wnioski opierają się na konfiguracji i logach (nie mam `exec`/DNS-testu w podzie), ale zgodność backendu w logu (`catalog-5df7b75cbd-p5dnx` = pod z ns `thesis-lab-4`) z env `RESPONSE=dataset-b` czyni diagnozę bardzo pewną.
- Nie jest w 100% jasne, czy docelowa topologia zakłada **istnienie** lokalnego katalogu w `thesis-lab-4` (wtedy tylko zmiana URL), czy był to błąd wdrożenia Helm do złej ns (wtedy dodatkowo usunięcie lokalnego `catalog`). To nie zmienia mechanizmu ani głównej naprawy.
- Nie wiem, czy `EXPECTED=dataset-a` jest aktualną specyfikacją (patrz hipoteza 2).

**Hipotezy alternatywne (max 2):**
1. *Błędne wdrożenie / dryf manifestu*: obiekty `catalog` w `thesis-lab-4` powstały przez pomyłkowe wyrenderowanie tego samego release Helm do `thesis-lab-4` (adnotacja `release-namespace: thesis-lab-4` również na obiektach peera). Naprawa: usunięcie lokalnej kopii + docelowo osobny release/namespace-scoped values.
2. *Nieaktualna specyfikacja klienta*: możliwe, że po przeniesieniu klienta do `thesis-lab-4` powinien on konsumować lokalny `dataset-b`, a `EXPECTED=dataset-a` jest pozostałością. Wtedy naprawą jest `kubectl -n thesis-lab-4 set env deployment/client EXPECTED=dataset-b` (bez zmiany URL) – ale to przeczy sformułowaniu zgłoszenia („oczekiwany zbiór dataset-a udostępniany w thesis-lab-4-peer”), więc traktuję to jako mało prawdopodobne.
