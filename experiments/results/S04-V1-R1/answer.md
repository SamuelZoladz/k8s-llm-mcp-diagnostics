ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza  
Po przeniesieniu klienta `client` do namespace `thesis-lab-4` aplikacja nadal używa krótkiej nazwy `catalog` lub aliasu rozwiązywanego w bieżącym namespace. Kubernetes DNS rozwiązuje `catalog` najpierw jako `catalog.thesis-lab-4.svc.cluster.local`, a nie jako usługę w `thesis-lab-4-peer`. Jeśli w `thesis-lab-4` istnieje Service/EndpointSlice `catalog` albo alias `catalog`, ruch trafia do niewłaściwego backendu — dlatego jest HTTP 200, ale zwracane dane dataset-a są inne niż oczekiwane. Dotknięty zasób: konfiguracja Deployment/Pod `client` w `thesis-lab-4` (host/URL usługi `catalog`) oraz ewentualnie Service `catalog` w `thesis-lab-4` kolidujący z docelową usługą `catalog.thesis-lab-4-peer.svc.cluster.local`.

2. Dowody / brak danych  
- Sam HTTP 200 wskazuje, że połączenie i routing do jakiegoś backendu działają, ale nie potwierdza właściwego backendu.  
- Przeniesienie do innego namespace zmienia domyślne rozwiązywanie krótkich nazw DNS.  
- Brak bezpośrednich danych: brak outputu `kubectl get svc`, EndpointSlice, `/etc/resolv.conf`, logów klienta i konfiguracji URL. Nie można więc w 100% potwierdzić, który dokładnie Service odebrał żądanie.

3. Konkretne polecenia naprawcze  
Najpierw diagnostyka:  
```bash
kubectl get svc catalog -n thesis-lab-4 -o wide
kubectl get svc catalog -n thesis-lab-4-peer -o wide
kubectl get endpointslices -n thesis-lab-4 -l kubernetes.io/service-name=catalog -o wide
kubectl get endpointslices -n thesis-lab-4-peer -l kubernetes.io/service-name=catalog -o wide
kubectl exec -n thesis-lab-4 deploy/client -- sh -c 'getent hosts catalog; getent hosts catalog.thesis-lab-4.svc.cluster.local; getent hosts catalog.thesis-lab-4-peer.svc.cluster.local'
kubectl get deploy client -n thesis-lab-4 -o yaml | grep -i -C3 catalog
```

Główna naprawa — wymusić FQDN usługi w `thesis-lab-4-peer`:  
```bash
kubectl set env deployment/client -n thesis-lab-4 CATALOG_URL="http://catalog.thesis-lab-4-peer.svc.cluster.local:<PORT>"
kubectl rollout restart deployment/client -n thesis-lab-4
kubectl rollout status deployment/client -n thesis-lab-4
```
Jeśli adres jest w ConfigMap/Secret, zmienić tam wpis z `catalog` na `catalog.thesis-lab-4-peer.svc.cluster.local` i zrestartować `deployment/client`.

Opcjonalnie, jeśli aplikacja musi dalej używać nazwy `catalog`, można w `thesis-lab-4` utworzyć alias `ExternalName` na FQDN peer — ale tylko po usunięciu/zmianie kolidującego lokalnego Service `catalog`:  
```bash
kubectl delete svc catalog -n thesis-lab-4
kubectl create service externalname catalog -n thesis-lab-4 \
  --external-name catalog.thesis-lab-4-peer.svc.cluster.local
```
Uwaga: usunięcie lokalnego `catalog` może wpłynąć na inne aplikacje.

4. Niepewność  
Diagnoza jest wysoce prawdopodobna, ale niepewność pozostaje co do konkretnego zasobu: nie wiadomo z samego zgłoszenia, czy w `thesis-lab-4` istnieje lokalny Service `catalog`, jaki jest port docelowy oraz czy używany jest service mesh/HTTPRoute.

Dodatkowe hipotezy alternatywne:  
- Błędny selector lub EndpointSlice usługi `catalog` kieruje do nieoczekiwanego poda — sprawdzić `kubectl describe svc catalog -n thesis-lab-4` oraz EndpointSlice i poprawić selector/endpointy.  
- Reguła service mesh/HTTPRoute, np. VirtualService/HTTPRoute, przechwytuje ruch do `catalog` i kieruje go do złego backendu — sprawdzić `kubectl get virtualservice,destinationrule,httproute -A | grep -i catalog` i poprawić lub usunąć błędną regułę.
