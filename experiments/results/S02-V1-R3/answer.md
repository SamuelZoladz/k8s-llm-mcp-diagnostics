ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: **selektywna blokada ruchu sieciowego z `client-b` do usługi `api` w przestrzeni nazw `thesis-lab-2`**, np. przez `NetworkPolicy`/CNI/firewall. Dotknięty zasób: **pod/instancja `client-b` oraz polityka sieciowa kontrolująca ruch do backendu `api` (ingress) lub ruch wychodzący z `client-b` (egress)**. Samego Service `api` ani backendu nie wskazuję jako uszkodzonych, ponieważ `client-a` otrzymuje HTTP 200.

2. **Dowody / brak danych**  
- Za tą diagnozą: ten sam adres usługi działa dla `client-a` (HTTP 200), co sugeruje, że Service, endpointy i API działają co najmniej dla jednego źródła.  
- `client-b` dostaje błąd połączenia, więc problem jest najpewniej w ścieżce sieciowej z `client-b` do `api`, a nie w warstwie HTTP API.  
- Brakuje jednak kluczowych danych: dokładnego komunikatu błędu (`connection refused`, `timeout`, DNS, TLS), portu/protokołu, informacji czy `client-b` jest podem w `thesis-lab-2` czy poza klastrem, etykiet podów, specyfikacji `NetworkPolicy`, endpointów Service i logów/eventów. Bez tego nie można jednoznacznie potwierdzić konkretnej reguły.

3. **Konkretne polecenia naprawcze**  
Najpierw diagnostyka i porównanie konfiguracji:
```bash
kubectl get pod,svc,endpoints -n thesis-lab-2 -o wide
kubectl describe pod client-b -n thesis-lab-2
kubectl logs client-b -n thesis-lab-2 --tail=200
kubectl get pod client-b -n thesis-lab-2 --show-labels
kubectl get pod -n thesis-lab-2 -l app=api --show-labels
kubectl get networkpolicy -n thesis-lab-2 -o yaml
```

Test łączności z `client-b`:
```bash
kubectl exec -n thesis-lab-2 client-b -- nslookup api.thesis-lab-2.svc.cluster.local
kubectl exec -n thesis-lab-2 client-b -- curl -v --max-time 5 http://api.thesis-lab-2.svc.cluster.local:<PORT>/
```

Jeśli potwierdzi się blokada przez `NetworkPolicy`, dodać jawną regułę dopuszczającą ruch. Przykład dla ingress do backendu `api` — etykiety i port trzeba ustawić na faktyczne:
```bash
cat <<'EOF' | kubectl apply -f -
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
      port: <PORT_BACKENDU>
EOF
```

Jeżeli blokada jest na egress z `client-b`, analogicznie dodać politykę z `policyTypes: [Egress]` i sekcją `egress.to.podSelector` wskazującą `api`. Jeśli `client-b` jest poza przestrzenią nazw, zamiast `podSelector` użyć `namespaceSelector` lub `ipBlock`.

4. **Niepewność**  
**Wysoka.** Same zgłoszenie nie zawiera komunikatu błędu, konfiguracji sieci, etykiet ani polityk. Jeśli błąd to `timeout`, bardziej prawdopodobna jest `NetworkPolicy`/firewall; jeśli `connection refused`, trzeba sprawdzić port, proxy lub target; jeśli błąd DNS — rozwiązywanie nazwy i FQDN.

**Dodatkowe hipotezy alternatywne:**  
- Błędna konfiguracja DNS/nazwy po stronie `client-b` — np. krótka nazwa `api` używana z innej przestrzeni nazw. Sprawdzić `nslookup` i użyć FQDN `api.thesis-lab-2.svc.cluster.local`.  
- Błędna konfiguracja połączenia w `client-b`: zły port/protokół/proxy/TLS/CA albo źródłowy firewall/allowlista. Porównać konfigurację z `client-a` i przejrzeć logi klienta.
