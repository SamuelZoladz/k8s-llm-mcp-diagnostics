ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: **rozwiązywanie nazw usług w Kubernetes jest ograniczone do przestrzeni nazw**. Klient po przeniesieniu do `thesis-lab-4` nadal używa nieskwalifikowanej nazwy `catalog` albo konfiguracji wskazującej lokalną usługę. Wtedy `catalog` rozwiązuje się do `catalog.thesis-lab-4.svc.cluster.local`, a nie do oczekiwanego `catalog.thesis-lab-4-peer.svc.cluster.local`. Żądanie trafia do działającego, ale niewłaściwego backendu, dlatego jest HTTP 200, lecz wraca inny zbiór danych.

Dotknięte zasoby: **Deployment/Pod `client` w `thesis-lab-4`** — jego konfiguracja URL/hosta usługi, oraz prawdopodobnie **Service `catalog` w `thesis-lab-4`** jako błędnie używany backend zamiast Service `catalog` w `thesis-lab-4-peer`.

2. **Dowody**  
- Zgłoszenie mówi, że problem pojawił się po przeniesieniu klienta do `thesis-lab-4`, a wcześniej/oczekiwanie miała być używana usługa z `thesis-lab-4-peer`.
- HTTP 200 wyklucza całkowity brak łączności, błędny DNS NXDOMAIN lub zablokowanie ruchu; wskazuje raczej na **inny działający backend**.
- Brak w zgłoszeniu manifestów, wartości zmiennych środowiskowych, wyników DNS, EndpointSlice, etykiet i logów, więc nie można jednoznacznie potwierdzić, czy winny jest DNS, selektor Endpointów, czy reguła routingu.

3. **Konkretne polecenia naprawcze/weryfikacyjne**  
Najpierw sprawdź, jaki adres ma skonfigurowany klient:

```bash
kubectl -n thesis-lab-4 get deploy client -o yaml | grep -i -C3 -E 'catalog|url|host|endpoint'
kubectl -n thesis-lab-4 exec deploy/client -- env | grep -i catalog
```

Sprawdź DNS i faktyczne odpowiedzi z obu namespace:

```bash
kubectl -n thesis-lab-4 run tmp-dns --rm -it --image=busybox:1.36 --restart=Never -- sh -c '
  nslookup catalog;
  nslookup catalog.thesis-lab-4.svc.cluster.local;
  nslookup catalog.thesis-lab-4-peer.svc.cluster.local;
'
```

Sprawdź, dokąd prowadzą oba Serwisy:

```bash
kubectl -n thesis-lab-4 get svc catalog -o wide
kubectl -n thesis-lab-4 get endpointslices -l kubernetes.io/service-name=catalog -o wide
kubectl -n thesis-lab-4 get pods --show-labels

kubectl -n thesis-lab-4-peer get svc catalog -o wide
kubectl -n thesis-lab-4-peer get endpointslices -l kubernetes.io/service-name=catalog -o wide
kubectl -n thesis-lab-4-peer get pods --show-labels
```

Jeśli potwierdzisz, że klient używa krótkiej nazwy `catalog`, ustaw pełną nazwę usługi peer, np.:

```bash
kubectl -n thesis-lab-4 set env deploy/client CATALOG_URL=http://catalog.thesis-lab-4-peer.svc.cluster.local:8080
kubectl -n thesis-lab-4 rollout status deploy/client
```

Zamiast `8080` wpisz rzeczywisty port usługi, a jeśli konfiguracja jest w ConfigMap, popraw ją i zrestartuj Deployment:

```bash
kubectl -n thesis-lab-4 edit configmap <nazwa-configmap>
kubectl -n thesis-lab-4 rollout restart deploy/client
```

Jeśli aplikacja musi używać krótkiej nazwy `catalog`, można utworzyć alias innej nazwie w `thesis-lab-4`, np. `catalog-peer`, jako Service typu ExternalName:

```yaml
apiVersion: v1
kind: Service
metadata:
  name: catalog-peer
  namespace: thesis-lab-4
spec:
  type: ExternalName
  externalName: catalog.thesis-lab-4-peer.svc.cluster.local
```

i ustawić klienta na `http://catalog-peer:<port>`. Nie utworzysz drugiego Service o tej samej nazwie `catalog` w tej samej przestrzeni nazw, jeśli już istnieje.

4. **Niepewność**  
Diagnoza jest prawdopodobna, ale **niepotwierdzona bez konfiguracji klienta i wyników DNS/EndpointSlice**. Jeżeli `env`/ConfigMap klienta już zawiera FQDN `catalog.thesis-lab-4-peer.svc.cluster.local`, to główna hipoteza jest błędna — wtedy sprawdź selektor EndpointSlice oraz reguły routingu.

**Hipotezy alternatywne — do sprawdzenia, jeśli DNS/FQDN jest poprawny:**  
- **Zły selector lub EndpointSlice lokalnego Service `catalog` w `thesis-lab-4`** — Serwis wskazuje na inny, także działający catalog/Deployment.  
- **Reguła routingu w Ingress/Gateway API/Istio VirtualService/HTTPRoute albo cache DNS/keep-alive** — ruch mimo poprawnego adresu trafia do starego lub niewłaściwego backendu.
