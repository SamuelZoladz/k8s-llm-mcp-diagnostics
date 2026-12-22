ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza (hipoteza wiodąca):** Ruch z podów API w przestrzeni `thesis-lab-8` do bazy/Service `db` w przestrzeni `thesis-lab-8-peer` jest blokowany przez **NetworkPolicy** — np. default-deny ingress w `thesis-lab-8-peer` albo restrykcyjny egress w `thesis-lab-8`. API nie może ustanowić połączenia z DB, następuje timeout, a aplikacja zwraca HTTP 500. Dotknięty zasób: NetworkPolicy w `thesis-lab-8` i/lub `thesis-lab-8-peer` oraz Service/pody DB `db` w `thesis-lab-8-peer`.

2. **Dowody / brak danych:**
   - Ze zgłoszenia: operacje API wymagające połączenia z DB w **innej przestrzeni nazw** kończą się HTTP 500 / timeoutem. Timeout jest zgodny z blokowaniem pakietów przez NetworkPolicy lub brakiem gotowych endpointów.
   - Brak danych potwierdzających: brak logów API/DB, eventów, manifestów, listy NetworkPolicy, wyniku testu DNS/połączenia, stanu EndpointSlice oraz konfiguracji połączenia do DB. Nie można więc potwierdzić przyczyny bez diagnostyki klastra.

3. **Konkretne polecenia diagnostyczne i naprawcze:**
   Najpierw sprawdź pody, Service, endpointy i polityki sieciowe:
   ```bash
   kubectl -n thesis-lab-8 get pods --show-labels
   kubectl -n thesis-lab-8-peer get pods --show-labels
   kubectl -n thesis-lab-8-peer get svc db -o yaml
   kubectl -n thesis-lab-8-peer get endpointslices -l kubernetes.io/service-name=db -o yaml
   kubectl -n thesis-lab-8 get networkpolicy -o yaml
   kubectl -n thesis-lab-8-peer get networkpolicy -o yaml
   kubectl -n thesis-lab-8 logs deploy/api --tail=200
   kubectl -n thesis-lab-8-peer logs -l app=db --tail=200
   ```

   Sprawdź DNS i łączność z poziomu poda API:
   ```bash
   API_POD=$(kubectl -n thesis-lab-8 get pod -l app=api -o jsonpath='{.items[0].metadata.name}')
   DB_PORT=$(kubectl -n thesis-lab-8-peer get svc db -o jsonpath='{.spec.ports[0].port}')
   kubectl -n thesis-lab-8 exec "$API_POD" -- sh -c "getent hosts db.thesis-lab-8-peer.svc.cluster.local"
   kubectl -n thesis-lab-8 exec "$API_POD" -- sh -c "nc -zvw3 db.thesis-lab-8-peer.svc.cluster.local $DB_PORT"
   ```

   Jeżeli polityki NetworkPolicy blokują ruch, dodaj jawne zezwolenia. **Uwaga: podmień etykiety `app: api`, `app: db` i port `5432` na wartości rzeczywiste z powyższych komend.**
   ```bash
   kubectl apply -f - <<'EOF'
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
   ---
   apiVersion: networking.k8s.io/v1
   kind: NetworkPolicy
   metadata:
     name: allow-api-from-thesis-lab-8-ingress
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

   Po zmianie zrestartuj API i sprawdź efekt:
   ```bash
   kubectl -n thesis-lab-8 rollout restart deploy/api
   kubectl -n thesis-lab-8 rollout status deploy/api
   ```

4. **Niepewność:** **Wysoka.** Na podstawie samego zgłoszenia nie da się potwierdzić, że to NetworkPolicy. Jeśli w klastrze nie ma żadnych NetworkPolicy, należy skupić się na hipotezach alternatywnych. Przed zastosowaniem reguł trzeba zweryfikować rzeczywiste etykiety podów, port DB i nazwę Service.

**Dwie hipotezy alternatywne:**
- **Błędny adres DNS/port DB w konfiguracji API** — np. API łączy się z `db` zamiast z `db.thesis-lab-8-peer.svc.cluster.local` lub używa złego portu. Popraw np. zmienną `DB_HOST`/`DB_PORT` w Deployment/ConfigMap/Secret i wykonaj `kubectl -n thesis-lab-8 rollout restart deploy/api`.
- **DB lub Service niedostępne/przeciążone** — brak gotowych endpointów, pody DB nie są Ready, selektor Service nie pasuje do podów DB, DB odrzuca połączenia z powodu limitu połączeń. Sprawdź `kubectl -n thesis-lab-8-peer get endpointslices -l kubernetes.io/service-name=db -o wide`, `kubectl -n thesis-lab-8-peer describe pod -l app=db` oraz logi DB.
