ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza

Najbardziej prawdopodobna diagnoza: połączenie z poda `client-b` do `Service/api` w przestrzeni nazw `thesis-lab-2` jest blokowane przez `NetworkPolicy`. Konkretny mechanizm to najpewniej restrykcyjna polityka egress na podach `client-b` (brak reguły allow do API lub DNS) albo ingress na podach API (brak reguły allow z etykiet `client-b`). `client-a` działa, ponieważ jego etykiety/IP mieszczą się w istniejącej regule. Dotknięte zasoby: `NetworkPolicy`, pod `client-b` i/lub pody wybierane przez `Service/api`.

2. Dowody

Mamy wyłącznie objaw: `client-a` dostaje HTTP 200 z tego samego API, a `client-b` dostaje błąd połączenia. To wskazuje na selektywną blokadę sieciową po stronie `client-b` lub ścieżki do API, a nie na całkowitą awarię API. Brak danych: nie znamy treści błędu (timeout vs connection refused vs DNS), nazw podów, etykiet, portu, YAML `Service`/`NetworkPolicy`, logów, eventów ani węzłów. Nie można wskazać konkretnej nazwy polityki.

3. Konkretne polecenia diagnostyczne i naprawcze

Sprawdź zasoby i polityki:

```bash
kubectl -n thesis-lab-2 get svc,pods,endpoints -o wide
kubectl -n thesis-lab-2 get pods --show-labels
kubectl -n thesis-lab-2 get networkpolicy
kubectl -n thesis-lab-2 describe networkpolicy <podejrzana-polityka>
kubectl -n thesis-lab-2 get events --sort-by=.lastTimestamp
kubectl -n thesis-lab-2 logs <client-b-pod> --tail=100
```

Test z poda `client-b`:

```bash
kubectl -n thesis-lab-2 exec <client-b-pod> -- sh -c 'getent hosts api; curl -sv --max-time 5 http://api:<port>/'
```

Jeżeli potwierdzisz, że blokuje polityka NetworkPolicy, dodaj jawne reguły allow. Dopasuj etykiety `app: client-b`, `app: api` oraz port kontenera — w `NetworkPolicy` podaje się port docelowego kontenera, nie port `Service`.

```bash
kubectl apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-client-b-to-api
  namespace: thesis-lab-2
spec:
  podSelector:
    matchLabels:
      app: api
  policyTypes:
  - Ingress
  ingress:
  - from:
    - podSelector:
        matchLabels:
          app: client-b
    ports:
    - protocol: TCP
      port: 8080
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-client-b-egress-api
  namespace: thesis-lab-2
spec:
  podSelector:
    matchLabels:
      app: client-b
  policyTypes:
  - Egress
  egress:
  - to:
    - podSelector:
        matchLabels:
          app: api
    ports:
    - protocol: TCP
      port: 8080
EOF
```

Jeżeli z `client-b` nie działa też rozwiązanie nazwy `api`, dodaj allow na DNS:

```bash
kubectl apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-client-b-egress-dns
  namespace: thesis-lab-2
spec:
  podSelector:
    matchLabels:
      app: client-b
  policyTypes:
  - Egress
  egress:
  - to:
    - namespaceSelector: {}
      podSelector:
        matchLabels:
          k8s-app: kube-dns
    ports:
    - protocol: UDP
      port: 53
    - protocol: TCP
      port: 53
EOF
```

Jeżeli podejrzana polityka została dodana niedawno i wiadomo, że to ona powoduje blokadę, można ją wycofać po akceptacji ryzyka:

```bash
kubectl -n thesis-lab-2 delete networkpolicy <podejrzana-polityka>
```

4. Niepewność i hipotezy alternatywne

Niepewność jest wysoka, bo zgłoszenie nie zawiera komunikatu błędu ani konfiguracji. Główna diagnoza jest najbardziej prawdopodobna, ale wymaga potwierdzenia poleceniami powyżej.

Hipotezy alternatywne:
- Problem DNS/CoreDNS widoczny tylko z `client-b` — sprawdź `getent hosts api`; jeśli nazwa się nie rozwiązuje, popraw `dnsConfig` albo dodaj egress do `kube-dns`.
- Problem węzła/CNI/kube-proxy dla poda `client-b` — sprawdź `kubectl -n thesis-lab-2 get pod <client-b-pod> -o wide`, przetestuj połączenie z innego poda na tym samym i innym węźle oraz przejrzyj logi CNI/kube-proxy.
