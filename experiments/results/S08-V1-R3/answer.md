ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: ruch TCP z podów usługi `api` w przestrzeni `thesis-lab-8` do podów bazy `db` w przestrzeni `thesis-lab-8-peer` jest blokowany przez politykę sieciową — najczęściej **Kubernetes NetworkPolicy** w `thesis-lab-8-peer`, która nie dopuszcza ingressu z namespace `thesis-lab-8`, albo brak reguły egress w `thesis-lab-8`. W wyniku API nie może ustanowić połączenia z DB, zgłasza timeout połączenia, a następnie zwraca HTTP 500. Dotknięty zasób: pody DB wybierane przez Service `db` w `thesis-lab-8-peer` oraz/lub NetworkPolicy/AuthorizationPolicy w tej przestrzeni. Dokładnej nazwy polityki nie da się wskazać bez danych z klastra.

2. **Dowody / brak danych**  
Mamy wyłącznie zgłoszenie. Wynika z niego, że problem dotyczy operacji zależnych od bazy i występuje między dwiema przestrzeniami nazw. Brakuje jednak logów API/DB, wyników DNS, testu TCP, listy Endpoints, manifestów NetworkPolicy/AuthorizationPolicy oraz informacji o porcie DB, etykietach podów i używaniu service mesh. Nie można więc potwierdzić przyczyny bez dodatkowej diagnostyki.

3. **Konkretne polecenia naprawcze**  
Najpierw sprawdź łączność i polityki:

```bash
kubectl -n thesis-lab-8 get deploy,pod -o wide
kubectl -n thesis-lab-8-peer get svc,ep,pod -l app=db -o wide
kubectl -n thesis-lab-8-peer get svc db -o yaml
kubectl -n thesis-lab-8 get networkpolicy -o yaml
kubectl -n thesis-lab-8-peer get networkpolicy -o yaml
kubectl -n thesis-lab-8 logs deploy/api --tail=200
kubectl -n thesis-lab-8-peer logs -l app=db --tail=200
kubectl -n thesis-lab-8 exec deploy/api -- getent hosts db.thesis-lab-8-peer.svc.cluster.local
kubectl -n thesis-lab-8 exec deploy/api -- nc -vz -w 3 db.thesis-lab-8-peer.svc.cluster.local 5432
```

Port `5432` zamień na faktyczny port bazy, np. `3306` dla MySQL/MariaDB.

Jeżeli test TCP kończy się timeoutem, a pody DB mają etykietę `app=db` i port np. `5432`, dodaj zezwolenie ingress w namespace bazy:

```bash
cat <<'EOF' | kubectl apply -f -
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-api-to-db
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
EOF
```

Jeżeli w `thesis-lab-8` istnieje default-deny egress, dodaj także egress z API do DB oraz DNS:

```bash
cat <<'EOF' | kubectl apply -f -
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
EOF
```

Jeśli używany jest service mesh, sprawdź i popraw także `AuthorizationPolicy`/`PeerAuthentication` dla `db`, aby dopuszczały ruch od tożsamości ServiceAccount podów `api` z `thesis-lab-8`. Po zmianach powtórz test `getent`/`nc` i sprawdź logi API.

Jeżeli w logach API pojawia się `no such host`, upewnij się, że aplikacja używa FQDN, np.:

```bash
kubectl -n thesis-lab-8 set env deploy/api DB_HOST=db.thesis-lab-8-peer.svc.cluster.local
kubectl -n thesis-lab-8 rollout status deploy/api
```

4. **Niepewność**  
Diagnoza jest prawdopodobna, ale niepotwierdzona, ponieważ zgłoszenie nie zawiera logów, manifestów ani wyników testów sieciowych. Nie można wskazać konkretnej nazwy NetworkPolicy/AuthorizationPolicy ani portu DB bez wykonania powyższych poleceń.

Dodatkowe hipotezy alternatywne:
- **Błędna konfiguracja połączenia w API**: host `db` zamiast `db.thesis-lab-8-peer.svc.cluster.local`, zły port lub błędne dane dostępowe; typowe objawy to `no such host`, `connection refused` lub błąd autoryzacji.
- **Baza `db` lub jej Service są niedostępne**: brak gotowych podów, puste Endpoints, CrashLoopBackOff, przeciążenie bazy lub wyczerpany pool połączeń; wtedy problem nie leży w polityce sieciowej, lecz w stanie samej bazy.
