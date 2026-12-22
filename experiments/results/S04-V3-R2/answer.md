ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

To nie jest problem DNS ani sieci — to **„shadowing” usługi**: w `thesis-lab-4` istnieje lokalna kopia stosu `catalog` (Deployment `catalog` + Service `catalog`, selektor `tier=catalog`), a jej kontener odpowiada własną, zaszyta w env wartością `RESPONSE=dataset-b` zamiast przekazywać żądanie do `catalog` w `thesis-lab-4-peer` (tam `RESPONSE=dataset-a`).

- Klient używa krótkiej nazwy `URL=http://catalog/work` z `EXPECTED=dataset-a`.
- Krótka nazwa `catalog`, zgodnie z `/etc/resolv.conf` (dnsPolicy `ClusterFirst`, search `thesis-lab-4.svc.cluster.local`), rozwiązuje się **zawsze** do usługi z własnej przestrzeni nazw → `10.43.175.172` (Service `catalog` w `thesis-lab-4`).
- Ten Service ma selektor `tier=catalog` i endpoint wyłącznie `10.42.0.43:8080` — czyli lokalny pod `catalog-5df7b75cbd-l7xlv`.
- Lokalny kontener serwera ma env `RESPONSE=dataset-b` i **brak `UPSTREAM`**, więc `lab.py` wchodzi w gałąź `value = os.getenv("RESPONSE","ok")` i zwraca `dataset-b`. Gałąź proxy (`dependency = os.getenv("UPSTREAM")`) nigdy nie jest używana — a to ona jest w tym kodzie jedynym mechanizmem mostkującym do `thesis-lab-4-peer`.

Innymi słowy: **dotknięty zasób to `deployment/catalog` w `thesis-lab-4`** — brakuje mu `UPSTREAM` wskazującego na `catalog.thesis-lab-4-peer.svc.cluster.local`, a zamiast tego ma `RESPONSE=dataset-b`, więc „przykrywa” usługę peeru.

## 2. Dowody z zebranych danych

- `thesis-lab-4`:
  - `deployment/catalog` → env: `PORT=8080`, **`RESPONSE=dataset-b`** (brak `UPSTREAM`), template label `tier=catalog`.
  - `service/catalog` → ClusterIP `10.43.175.172`, selektor `tier=catalog`.
  - `endpoints/catalog` → `10.42.0.43:8080` = pod `catalog-5df7b75cbd-l7xlv` (węzeł `k3d-thesis-agent-0`).
  - `deployment/client` → `URL=http://catalog/work`, `EXPECTED=dataset-a`.
- `thesis-lab-4-peer`:
  - `deployment/catalog` → env `RESPONSE=dataset-a`, `tier=catalog`; pod `catalog-b7776fd47-k2df6` IP `10.42.2.42`; `endpoints/catalog` → `10.42.2.42:8080`.
  - Log poda peeru: **tylko** `{"event":"listen","port":8080,"upstream":"",...}` — **zero** zdarzeń `request`, czyli żaden ruch z klienta tam nie dotarł.
- Log klienta (`client-f7fcf8c46-f6zb8`) — powtarzalne:
  `{"url":"http://catalog/work","status":200,"ok":false,"response":{"backend":"catalog-5df7b75cbd-l7xlv","value":"dataset-b"}}`
- Log lokalnego catalogu: `{"event":"request","status":200,"backend":"catalog-5df7b75cbd-l7xlv","value":"dataset-b"}` — potwierdza, że 200-tki produkuje pod lokalny, nie peer.
- Brak `NetworkPolicy` w obu ns, brak `ResourceQuota`/`PVC`/`StatefulSet` → mechanizm z `SQLITE_PATH`, limity czy blokady ruchu nie wchodzą w grę; pierwsze dwa sampelki `Connection refused` to tylko start kontenera (`strategy: Recreate`).
- Kod `lab.py` (ConfigMap `lab-app`, identyczny w obu ns) potwierdza semantykę: `UPSTREAM` (proxy) ma pierwszeństwo przed `RESPONSE`; przy `UPSTREAM` zwracany jest `result["value"]` z peeru.

## 3. Polecenia naprawcze

Wariant A (zgodny z użyciem krótkiej nazwy `catalog` przez klienta — lokalny catalog staje się proxy do peeru):

```bash
kubectl -n thesis-lab-4 set env deployment/catalog --containers=app \
  UPSTREAM=http://catalog.thesis-lab-4-peer.svc.cluster.local/work
kubectl -n thesis-lab-4 set env deployment/catalog --containers=app RESPONSE-
kubectl -n thesis-lab-4 rollout status deployment/catalog
kubectl -n thesis-lab-4 logs deployment/catalog --tail=5     # oczekiwane: "upstream":"http://catalog.thesis-lab-4-peer..."
kubectl -n thesis-lab-4 logs deployment/client --tail=5      # oczekiwane: ok=true, value=dataset-a, response.upstream.backend=catalog-b7776fd47-k2df6
kubectl -n thesis-lab-4-peer logs deployment/catalog --tail=5  # pojawią się eventy "request"
```

Uwaga: `UPSTREAM` musi wskazywać `/work`, bo `/healthz` i inne ścieżki nie są forwardowane przez proxy.

Wariant B (jeśli lokalna kopia catalogu to artefakt — nie powinno jej w ogóle być, a ruch ma iść wprost do peeru):

```bash
kubectl -n thesis-lab-4 delete deployment catalog
kubectl -n thesis-lab-4 delete service catalog
kubectl -n thesis-lab-4 create service externalname catalog \
  --external-name catalog.thesis-lab-4-peer.svc.cluster.local
```

Wariant C (najprostszy, jeśli kontrakt dopuszcza FQDN po stronie klienta):

```bash
kubectl -n thesis-lab-4 set env deployment/client --containers=app \
  URL=http://catalog.thesis-lab-4-peer.svc.cluster.local/work
```
(ten wariant nie wymaga istnienia lokalnego `catalog`; przy wariancie A/C nie uruchamiaj B jednocześnie)

## 4. Niepewność

- Brak w klastrze referencji „stanu oczekiwanego” (values Helm / chart), więc nie mogę rozstrzygnąć, czy lokalny `catalog` w `thesis-lab-4` to **celowy front/proxy**, czy **przypadkowa duplikacja** tej samej release `lab` w dwóch ns. Wybór między wariantem A i B zależy od tej intencji; sam objaw i mechanizm (200 z `dataset-b` z lokalnego poda, peer całkowicie nieużywany) jest jednak jednoznacznie potwierdzony logami i endpointami.
- Nie mogę wykonać żądań HTTP z podów (narzędzie jest read-only), więc weryfikacja jest oparta na logach `request`/`sample`, a nie na bezpośrednim `curl`.

**Hipotezy alternatywne (do 2):**
1. **Nadmiarowa duplikacja release Helm** — ta sama release `lab` (`meta.helm.sh/release-namespace: thesis-lab-4`) wyrenderowała zasoby do dwóch ns; wtedy poprawną naprawą jest usunięcie lokalnego `catalog` + `ExternalName`/FQDN (warianty B/C), a nie dodawanie `UPSTREAM`.
2. **Błędna konfiguracja po stronie klienta** — `URL` z krótką nazwą jest wadliwy po przeniesieniu klienta (przed przeniesieniem rozwiązywał się do innego ns), a oczekiwana naprawa to FQDN w `URL` (wariant C); lokalny `catalog` byłby wtedy tylko „przeszkadzającym” zależnością poboczną.
