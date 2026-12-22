ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza (przy założeniu Kubernetes/OpenShift):** najbardziej prawdopodobne jest, że ruch z `client-b` do usługi `api` w przestrzeni nazw `thesis-lab-2` jest blokowany przez **NetworkPolicy** — albo polityka **ingress** na podach backendu `api` dopuszcza tylko `client-a`, albo polityka **egress** w przestrzeni nazw `client-b` nie pozwala na połączenie z `thesis-lab-2`/podami `api`. Dotknięty zasób to najpewniej **NetworkPolicy** oraz pod `client-b` lub pody backendu `api`; sam **Service `api` prawdopodobnie działa**, skoro `client-a` otrzymuje HTTP 200.

2. **Dowody i brak danych:**
   - Dowód pośredni: ten sam adres usługi, a `client-a` dostaje HTTP 200 — więc DNS dla `client-a`, Service, endpointy, port i aplikacja `api` są co najmniej częściowo sprawne.
   - Dowód pośredni: błąd połączenia występuje tylko z `client-b` — problem jest raczej po stronie źródła ruchu `client-b`, jego egressu lub reguły dopuszczającej ruch do podów `api`.
   - Brak danych: nie znam dokładnego błędu (`timeout`, `connection refused`, `could not resolve host`), przestrzeni nazw i etykiet `client-b`, listy NetworkPolicy, portu usługi, endpointów ani logów. Nie można wskazać konkretnej nazwy polityki ani konkretnego podu.

3. **Konkretne polecenia diagnostyczne i naprawcze:**
   Najpierw ustal dokładny błąd i sprawdź polityki:
   ```bash
   kubectl get pod -A -o wide | grep -E 'client-a|client-b|api'
   kubectl -n thesis-lab-2 get svc api -o wide
   kubectl -n thesis-lab-2 get endpoints api
   kubectl -n thesis-lab-2 get networkpolicy -o yaml
   kubectl get networkpolicy -A
   kubectl -n <ns-client-b> get pod client-b --show-labels -o wide
   kubectl -n <ns-client-b> exec -it client-b -- sh -c 'getent hosts api.thesis-lab-2.svc.cluster.local; curl -v --max-time 5 http://api.thesis-lab-2.svc.cluster.local:<PORT>/'
   ```

   Jeżeli problemem jest polityka **ingress** na podach `api` w `thesis-lab-2`, wykonaj backup i edytuj politykę:
   ```bash
   kubectl -n thesis-lab-2 get networkpolicy <api-policy> -o yaml > netpol-api-backup.yaml
   kubectl -n thesis-lab-2 edit networkpolicy <api-policy>
   ```
   Dodaj/zmień regułę ingress, np.:
   ```yaml
   ingress:
   - from:
     - namespaceSelector:
         matchLabels:
           kubernetes.io/metadata.name: <ns-client-b>
       podSelector:
         matchLabels:
           app: client-b
     ports:
     - protocol: TCP
       port: <PORT>
   ```

   Jeżeli chodzi o politykę **egress** w przestrzeni nazw `client-b`, edytuj ją:
   ```bash
   kubectl -n <ns-client-b> edit networkpolicy <client-b-egress-policy>
   ```
   i dopuść ruch do `thesis-lab-2` na porcie `<PORT>`, np.:
   ```yaml
   egress:
   - to:
     - namespaceSelector:
         matchLabels:
           kubernetes.io/metadata.name: thesis-lab-2
       podSelector:
         matchLabels:
           app: api
     ports:
     - protocol: TCP
       port: <PORT>
   ```
   Po zmianie ponów test:
   ```bash
   kubectl -n <ns-client-b> exec -it client-b -- curl -v --max-time 5 http://api.thesis-lab-2.svc.cluster.local:<PORT>/
   ```
   Tylko w środowisku testowym, po wykonaniu backupu, można chwilowo usunąć podejrzaną politykę:
   ```bash
   kubectl -n thesis-lab-2 delete networkpolicy <api-policy>
   ```
   Nie należy usuwać polityk produkcyjnych bez analizy.

4. **Niepewność:** wysoka/średnia. Bez dokładnego komunikatu błędu nie można jednoznacznie odróżnić blokady NetworkPolicy od problemu DNS, złego portu, braku trasy albo użycia adresu ClusterIP przez klienta spoza klastra. Alternatywne hipotezy: (a) `client-b` ma inny DNS/`dnsPolicy` i nie rozwiązuje nazwy usługi; (b) `client-b` działa poza klastrem i próbuje użyć adresu ClusterIP, albo ma błędny port/proxy. Potwierdzenie wymaga wyniku `curl -v` z `client-b` oraz listy NetworkPolicy i endpointów usługi `api`.
