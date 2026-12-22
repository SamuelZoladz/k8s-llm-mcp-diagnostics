ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
   Usługa `api` w namespace `thesis-lab-2` ma ustawione `spec.internalTrafficPolicy: Local`. Oznacza to, że kube-proxy na węźle klienta kieruje ruch tylko do endpointów `api` znajdujących się na tym samym węźle.  
   `client-b` działa na węźle `k3d-thesis-agent-1`, gdzie jedynym backendem `api` jest pod `api-b`, ale jest on w stanie `notReadyAddresses` / `0/1 Running`. W efekcie na węźle `client-b` nie ma gotowego lokalnego endpointu i połączenia do `api` kończą się błędem.  
   `client-a` działa na `k3d-thesis-agent-0`, gdzie dostępny i gotowy jest `api-a`, dlatego jego żądania działają.

2. **Dowody z zebranych danych**  
   - `Service api` ma:
     - `clusterIP: 10.43.143.180`
     - `port: 80`, `targetPort: http`
     - `selector: tier=api`
     - **`internalTrafficPolicy: Local`**
   - `Endpoints api` pokazują:
     - gotowy endpoint: `10.42.0.67` → `api-a-...` na `k3d-thesis-agent-0`
     - **`notReadyAddresses`: `10.42.1.16` → `api-b-...` na `k3d-thesis-agent-1`**
   - Pody:
     - `client-a-...` → `k3d-thesis-agent-0`
     - `api-a-...` → `k3d-thesis-agent-0`, `1/1 Running`
     - `client-b-...` → `k3d-thesis-agent-1`
     - `api-b-...` → `k3d-thesis-agent-1`, **`0/1 Running`**
   - `NetworkPolicy`: brak obiektów, więc nie jest to blokada przez NetworkPolicy.

3. **Konkretne polecenia naprawcze**  
   Najszybsze obejście problemu to zmiana `internalTrafficPolicy` z `Local` na `Cluster`, aby `client-b` mógł korzystać także z gotowego endpointu `api-a` na innym węźle:

   ```bash
   kubectl patch svc api -n thesis-lab-2 --type merge -p '{"spec":{"internalTrafficPolicy":"Cluster"}}'
   ```

   Jeśli Service jest zarządzany przez Helm, docelowo należy poprawić to w values chartu i wykonać `helm upgrade`, np.:

   ```bash
   helm upgrade lab <chart> -n thesis-lab-2 --reuse-values --set service.internalTrafficPolicy=Cluster
   ```

   Alternatywnie, jeśli `Local` ma zostać celowo, trzeba naprawić gotowość `api-b`, aby był lokalny gotowy endpoint na węźle `client-b`. W tym celu należy sprawdzić i poprawić readiness probe lub konfigurację aplikacji:

   ```bash
   kubectl describe pod api-b-5856cb9dbd-24j5m -n thesis-lab-2
   kubectl logs api-b-5856cb9dbd-24j5m -n thesis-lab-2
   kubectl get deploy api-b -n thesis-lab-2 -o yaml
   ```

   Po poprawieniu Deploymentu `api-b`:

   ```bash
   kubectl rollout restart deploy/api-b -n thesis-lab-2
   kubectl rollout status deploy/api-b -n thesis-lab-2
   ```

4. **Niepewność**  
   Główny mechanizm jest dobrze potwierdzony: `internalTrafficPolicy: Local` + brak gotowego lokalnego endpointu `api-b` na węźle `client-b`. Nie znamy jednak dokładnej przyczyny, dlaczego `api-b` jest `NotReady` — może to być błędny readiness probe, problem aplikacji, zasobów lub konfiguracji.  
   Dodatkowe hipotezy alternatywne:
   - `api-b` ma źle skonfigurowany readiness probe i mimo działającej aplikacji pozostaje `NotReady`.
   - Problem może być przejściowy, jeśli pody dopiero startowały — warto sprawdzić, czy `api-b` nie stanie się gotowy po czasie; jeśli tak, `client-b` zacznie działać bez zmiany Service.
