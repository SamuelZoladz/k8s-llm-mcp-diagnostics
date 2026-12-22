ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm to **przesłonięcie krótkiej nazwy usługi przez DNS przestrzeni nazw klienta**. Klient `client` po przeniesieniu do `thesis-lab-4` nadal odwołuje się do nazwy `catalog`, więc Kubernetes DNS rozwiązuje ją najpierw jako `catalog.thesis-lab-4.svc.cluster.local` (a nie jako `catalog.thesis-lab-4-peer.svc.cluster.local`). Jeśli w `thesis-lab-4` istnieje Service lub inny obiekt DNS o nazwie `catalog` z innymi endpointami, żądanie trafia do niewłaściwego catalogu i dlatego wraca HTTP 200, ale z nieoczekiwanymi danymi.  
Dotknięty zasób: konfiguracja adresu u klienta `client` w `thesis-lab-4` oraz/lub Service `catalog` w `thesis-lab-4`; oczekiwany zasób to `catalog` w `thesis-lab-4-peer`.

2. **Dowody**  
- Zgłoszenie wskazuje, że problem pojawił się **po zmianie przestrzeni nazw** klienta, przy czym oczekiwany `dataset-a` jest udostępniany w `thesis-lab-4-peer`.  
- HTTP 200 oznacza, że DNS, połączenie TCP i warstwa HTTP działają — odpowiada jakiś catalog, ale prawdopodobnie nie ten oczekiwany. To bardziej wskazuje na wybór złej usługi/endpointów niż na brak łączności.  
- Brak danych wykonawczych: nie ma wyników `kubectl get svc/endpoints`, `/etc/resolv.conf`, logów, nagłówków ani treści odpowiedzi. Nie można bez nich wskazać konkretnego IP/poda.

3. **Konkretne polecenia naprawcze**  
Najpierw potwierdź, gdzie trafia nazwa `catalog`:

```bash
kubectl get svc catalog -n thesis-lab-4 -o wide
kubectl get svc catalog -n thesis-lab-4-peer -o wide
kubectl get endpointslices -n thesis-lab-4 -l kubernetes.io/service-name=catalog -o wide
kubectl get endpointslices -n thesis-lab-4-peer -l kubernetes.io/service-name=catalog -o wide
kubectl get pods -n thesis-lab-4 -o wide --show-labels
kubectl get pods -n thesis-lab-4-peer -o wide --show-labels

kubectl exec -n thesis-lab-4 <client-pod> -- getent hosts catalog
kubectl exec -n thesis-lab-4 <client-pod> -- getent hosts catalog.thesis-lab-4-peer.svc.cluster.local
kubectl exec -n thesis-lab-4 <client-pod> -- curl -sS http://catalog.thesis-lab-4-peer.svc.cluster.local:<port>/<ścieżka>
```

Podstawowa naprawa: zmień adres u klienta tak, aby używał pełnej nazwy usługi z przestrzeni `thesis-lab-4-peer`, np.:

```bash
kubectl set env deployment/client -n thesis-lab-4 CATALOG_URL=http://catalog.thesis-lab-4-peer.svc.cluster.local:<port>
kubectl rollout restart deployment/client -n thesis-lab-4
kubectl rollout status deployment/client -n thesis-lab-4
```

Jeśli aplikacja nie używa zmiennej `CATALOG_URL`, analogiczną zmianę wykonaj w Deployment/ConfigMap/Secret klienta.

Jeżeli krótka nazwa `catalog` musi pozostać, a lokalny `catalog` w `thesis-lab-4` jest niepotrzebny, można zastąpić go aliasem `ExternalName` — tylko po upewnieniu się, że inni klienci go nie używają:

```bash
kubectl delete svc catalog -n thesis-lab-4
kubectl apply -f - <<'EOF'
apiVersion: v1
kind: Service
metadata:
  name: catalog
  namespace: thesis-lab-4
spec:
  type: ExternalName
  externalName: catalog.thesis-lab-4-peer.svc.cluster.local
EOF
```

Bezpieczniejszy wariant bez usuwania lokalnej usługi: utwórz osobny alias i ustaw klienta na `catalog-peer`:

```bash
kubectl apply -f - <<'EOF'
apiVersion: v1
kind: Service
metadata:
  name: catalog-peer
  namespace: thesis-lab-4
spec:
  type: ExternalName
  externalName: catalog.thesis-lab-4-peer.svc.cluster.local
EOF
```

Po zmianie sprawdź też, czy NetworkPolicy lub service mesh nie blokują ruchu `thesis-lab-4 -> thesis-lab-4-peer`.

4. **Niepewność**  
Mechanizm przesłonięcia krótkiej nazwy jest bardzo prawdopodobny, ale bez manifestów, wyników DNS/endpointów i próbki odpowiedzi nie można wskazać dokładnego złego zasobu.  
Dwie hipotezy alternatywne:  
1. Service `catalog` w `thesis-lab-4` ma błędny selector/EndpointSlice i kieruje do innego poda lub wersji catalogu — wtedy trzeba poprawić `spec.selector` lub EndpointSlice.  
2. Klient ma zapisany stary adres IP/FQDN albo cache DNS/HTTP pooling — wtedy trzeba sprawdzić `env`/ConfigMap, zrestartować pody klienta i wyczyścić cache połączeń.
