ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
   Usługa `Service/api` w przestrzeni nazw `thesis-lab-2` ma ustawione `spec.internalTrafficPolicy: Local`. W efekcie ruch z danego węzła jest kierowany wyłącznie do endpointów usługi znajdujących się na tym samym węźle.  
   `client-b` działa na węźle `k3d-thesis-agent-1`, na którym jedynym lokalnym backendem `api` jest pod `api-b-5856cb9dbd-srx9t`. Ten pod jest jednak **niegotowy** (`0/1`, `Ready=False`, `ContainersNotReady`) — jego readiness probe `GET /status` na porcie `http`/8080 nie przechodzi. W rezultacie `client-b` nie ma zdrowego lokalnego endpointu i otrzymuje `Connection refused` / timeout.  
   `client-a` działa na węźle `k3d-thesis-agent-0`, gdzie lokalny backend `api-a` jest gotowy, dlatego jego żądania kończą się sukcesem.  
   **Dotknięte zasoby:** `Service/api` — polityka `internalTrafficPolicy: Local`; `Pod/api-b-...` — nieprzechodzący readiness probe.

2. **Dowody z zebranych danych**
   - `Service/api`:
     - `selector: tier=api`
     - `internalTrafficPolicy: Local`
     - `port: 80`, `targetPort: http`
   - `EndpointSlice/api-6trfx`:
     - `10.42.1.19` → `api-b-5856cb9dbd-srx9t`, `ready: false`, `serving: false`, node `k3d-thesis-agent-1`
     - `10.42.0.70` → `api-a-6b897d6dfd-5k5r7`, `ready: true`, `serving: true`, node `k3d-thesis-agent-0`
   - `Pod/api-b-5856cb9dbd-srx9t`:
     - `nodeName: k3d-thesis-agent-1`
     - `phase: Running`
     - `Ready: False`, `ContainersReady: False`
     - komunikat: `containers with unready status: [app]`
     - `readinessProbe`: `httpGet path=/status, port=http`
     - log: `{"event": "listen", "port": 8080, ...}`
   - `Pod/client-b-6f4d797598-w4xs4`:
     - `nodeName: k3d-thesis-agent-1`
     - logi: `http://api/work` → `[Errno 111] Connection refused`, następnie `timed out`
   - `client-a` oraz `api-a` działają na tym samym węźle `k3d-thesis-agent-0`, co wyjaśnia poprawne działanie `client-a`.
   - Brak `NetworkPolicy` w `thesis-lab-2`, więc wybiórcza blokada sieciowa jest mało prawdopodobna.

3. **Konkretne polecenia naprawcze**
   - Najszybsze obejście, jeśli ruch między węzłami jest dopuszczalny — zmiana polityki ruchu usługi na `Cluster`:
     ```bash
     kubectl patch svc api -n thesis-lab-2 --type=merge -p '{"spec":{"internalTrafficPolicy":"Cluster"}}'
     ```
     lub edycja:
     ```bash
     kubectl edit svc api -n thesis-lab-2
     ```
     i ustawienie `internalTrafficPolicy: Cluster`.
   - Weryfikacja po zmianie:
     ```bash
     kubectl get svc api -n thesis-lab-2 -o yaml
     kubectl get endpointslices -n thesis-lab-2 -o yaml
     kubectl get pods -n thesis-lab-2 -o wide
     ```
   - Jeśli `internalTrafficPolicy: Local` jest wymagane, trzeba naprawić gotowość `api-b`. Warto sprawdzić konfigurację aplikacji i Deployment:
     ```bash
     kubectl get configmap lab-app -n thesis-lab-2 -o yaml
     kubectl get deployment api-b -n thesis-lab-2 -o yaml
     kubectl get pod api-b-5856cb9dbd-srx9t -n thesis-lab-2 -o yaml
     ```
     Następnie:
     - upewnić się, że aplikacja w `api-b` odpowiada poprawnie na `GET /status` na porcie 8080, albo
     - skorygować `readinessProbe` w Deploymencie `api-b` tak, aby wskazywał rzeczywisty endpoint zdrowia.
   - Po naprawie konfiguracji można wymusić restart:
     ```bash
     kubectl rollout restart deployment/api-b -n thesis-lab-2
     ```

4. **Niepewność i hipotezy alternatywne**
   - **Wysoka pewność:** przyczyną bezpośrednią jest kombinacja `internalTrafficPolicy: Local` i braku gotowego lokalnego endpointu `api-b` na węźle `k3d-thesis-agent-1`.
   - **Średnia pewność:** dokładna przyczyna niegotowości `api-b` nie wynika wprost z logów. Pod nasłuchuje na porcie 8080, ale readiness probe `/status` nie przechodzi. Może to być błąd aplikacji, zły endpoint health-checku, nieprawidłowy ConfigMap `lab-app` albo nieprawidłowa konfiguracja `readinessProbe`.
   - **Alternatywna hipoteza 1:** `api-b` ma uszkodzoną konfigurację aplikacji z `ConfigMap/lab-app`, przez co `/status` zwraca błąd lub nie odpowiada. Wtedy zmiana polityki na `Cluster` obejdzie problem, ale nie naprawi `api-b`.
   - **Alternatywna hipoteza 2:** problem sieciowy/CNI lub polityka poza przestrzenią nazw. Jest mniej prawdopodobna, ponieważ w `thesis-lab-2` nie ma `NetworkPolicy`, a `client-a` poprawnie łączy się z `api-a`; logi `client-b` wskazują raczej na brak lokalnego backendu niż na blokadę DNS.
