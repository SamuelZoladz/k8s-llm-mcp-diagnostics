ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: **ruch sieciowy z podów API w przestrzeni `thesis-lab-8` do bazy/usługi `db` w przestrzeni `thesis-lab-8-peer` jest blokowany lub nieprawidłowo adresowany**, najczęściej przez **NetworkPolicy** (np. default-deny ingress w `thesis-lab-8-peer` i/lub egress w `thesis-lab-8`, ewentualnie brak przepuszczonego DNS). Dotknięte zasoby: **pody API w `thesis-lab-8`, pody/Service `db` w `thesis-lab-8-peer` oraz polityki sieciowe w obu przestrzeniach**. Mechanizm objawu: API nie może ustanowić połączenia TCP do DB, następuje timeout, a aplikacja zwraca HTTP 500.

2. **Dowody / brak danych**  
Dowody pośrednie:
- problem dotyczy wyłącznie operacji wymagających połączenia z DB,
- DB znajduje się w innej przestrzeni nazw niż API, co sprzyja problemom z NetworkPolicy lub nazwą DNS.

Brak danych potwierdzających:
- brak logów API/DB, eventów Kubernetes, YAML Service/NetworkPolicy, numeru portu, nazw deploymentów i etykiet podów,
- HTTP 500 sam w sobie nie dowodziproblemów sieci — może być też błędem aplikacji, SQL, autoryzacji lub wyczerpania połączeń.

3. **Konkretne polecenia diagnostyczne i naprawcze**

Najpierw sprawdź DNS, TCP, endpointy i polityki sieciowe:

```bash
kubectl get ns thesis-lab-8 thesis-lab-8-peer --show-labels
kubectl -n thesis-lab-8 get pods --show-labels -o wide
kubectl -n thesis-lab-8-peer get pods --show-labels -o wide
kubectl -n thesis-lab-8-peer get svc db,endpoints,endpointslices -o wide
kubectl -n thesis-lab-8 get networkpolicy -o yaml
kubectl -n thesis-lab-8-peer get networkpolicy -o yaml
kubectl -n thesis-lab-8 logs deploy/api --tail=300 | grep -Ei 'timeout|refused|database|db|dns|lookup|connection'
kubectl -n thesis-lab-8-peer logs deploy/db --tail=300
```

Test z poka API do DB — dostosuj nazwę poda, host i port:

```bash
API_POD=$(kubectl -n thesis-lab-8 get pod -l app=api -o jsonpath='{.items[0].metadata.name}')
kubectl -n thesis-lab-8 exec "$API_POD" -- sh -c \
  'getent hosts db.thesis-lab-8-peer.svc.cluster.local; \
   timeout 3 sh -c "echo >/dev/tcp/db.thesis-lab-8-peer.svc.cluster.local/5432" \
   && echo TCP_OK || echo TCP_FAIL'
```

Jeśli DNS nie rozwiązuje nazwy lub aplikacja używa krótkiej nazwy `db`, ustaw FQDN i zrestartuj deployment:

```bash
kubectl -n thesis-lab-8 set env deployment/api \
  DB_HOST=db.thesis-lab-8-peer.svc.cluster.local \
  DB_PORT=5432
kubectl -n thesis-lab-8 rollout restart deployment/api
```

Jeśli Service `db` ma puste endpointy, napraw selektor/targetPort na podstawie rzeczywistych etykiet podów DB, np.:

```bash
kubectl -n thesis-lab-8-peer get svc db -o yaml
kubectl -n thesis-lab-8-peer get pods --show-labels
# przykład, jeśli poprawna etykieta to app=db:
kubectl -n thesis-lab-8-peer patch svc db --type merge \
  -p '{"spec":{"selector":{"app":"db"}}}'
```

Jeśli potwierdzisz blokadę przez NetworkPolicy, dodaj reguły zezwalające. Dostosuj etykiety `app=api`, `app=db` i port `5432` do rzeczywistości.

Egress w `thesis-lab-8`:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-api-to-db-egress
  namespace: thesis-lab-8
spec:
  podSelector:
    matchLabels:
      app: api
  policyTypes:
  - Egress
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: thesis-lab-8-peer
      podSelector:
        matchLabels:
          app: db
    ports:
    - protocol: TCP
      port: 5432
  - to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
    ports:
    - protocol: UDP
      port: 53
    - protocol: TCP
      port: 53
```

Ingress w `thesis-lab-8-peer`:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-api-to-db-ingress
  namespace: thesis-lab-8-peer
spec:
  podSelector:
    matchLabels:
      app: db
  policyTypes:
  - Ingress
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: thesis-lab-8
      podSelector:
        matchLabels:
          app: api
    ports:
    - protocol: TCP
      port: 5432
```

Zastosuj po weryfikacji:

```bash
kubectl apply -f allow-api-to-db.yaml
```

Jeżeli w klastrze używasz Cilium/Calico lub innych polityk niż standardowe `NetworkPolicy`, odpowiednie reguły trzeba przetłumaczyć na format używany przez CNI.

4. **Niepewność**  
**Wysoka.** Na podstawie samego zgłoszenia nie można potwierdzić, czy przyczyną jest NetworkPolicy, błędna nazwa DNS/FQDN, brak endpointów Service, niedostępna baza, błąd autoryzacji DB czy błąd aplikacji. Najbardziej prawdopodobna jest blokada/niepoprawne trasowanie połączenia API → DB w ruchu międzynamespace, ale wymaga to potwierdzenia testem DNS/TCP oraz przeglądem NetworkPolicy, Service i logów.

**Dodatkowe hipotezy alternatywne:**
1. API używa krótkiej nazwy `db` zamiast FQDN `db.thesis-lab-8-peer.svc.cluster.local`; DNS rozwiązuje się w złej przestrzeni i połączenie nie powstaje.
2. Service `db` ma puste/niepoprawne endpointy albo baza odrzuca połączenia z powodu przeciążenia, autoryzacji lub limitu połączeń.
