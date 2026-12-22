ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza (najbardziej prawdopodobna):**  
   RollingUpdate Deploymentu `api` w przestrzeni nazw `thesis-lab-5` zatrzymał się, ponieważ nowe Pody z ReplicaSetu w wersji **v2** nie osiągają stanu `Ready` — najczęściej z powodu błędnej `readinessProbe` (zły port/ścieżka/timeout) albo problemu ze startem aplikacji v2. Deployment nie usuwa wtedy starych Podów v1, a Service `api` nadal kieruje ruch do gotowych endpointów v1, dlatego klient w `thesis-lab-5-peer` nadal widzi HTTP 200.  
   Dotknięty zasób: `deployment/api`, nowy `replicaset/api-...` i jego Pody v2; Service `api` prawdopodobnie nadal ma endpointy v1.

2. **Dowody / brak danych:**  
   - Dowód pośredni: klient spoza namespace widzi HTTP 200, więc istnieją zdrowe endpointy — najpewniej stare Pody v1.  
   - Dowód pośredni: „wdrożenie nowej wersji utknęło i nie postępuje” wskazuje, że nowe Pody nie są gotowe albo nie mogą powstać.  
   - Brak danych: nie ma statusu Podów, eventów, `describe`, logów, YAML Deploymentu, informacji o obrazie, probe, quota, zasobach ani strategii rollout. Nie można więc potwierdzić konkretnej przyczyny bez diagnostyki.

3. **Konkretne polecenia diagnostyczne i naprawcze:**  
   ```bash
   kubectl -n thesis-lab-5 rollout status deployment/api
   kubectl -n thesis-lab-5 get deploy api -o wide
   kubectl -n thesis-lab-5 get rs,pods -o wide --show-labels
   kubectl -n thesis-lab-5 describe deployment api
   kubectl -n thesis-lab-5 describe pod <nowy-pod-v2>
   kubectl -n thesis-lab-5 logs <nowy-pod-v2> --tail=200
   kubectl -n thesis-lab-5 get events --sort-by=.lastTimestamp
   kubectl -n thesis-lab-5 get endpoints api -o wide
   kubectl -n thesis-lab-5 get deploy api -o jsonpath='{.spec.paused}{"\n"}'
   ```

   Natychmiastowe odblokowanie przez powrót do poprzedniej wersji:  
   ```bash
   kubectl -n thesis-lab-5 rollout undo deployment/api
   kubectl -n thesis-lab-5 rollout status deployment/api
   ```

   Jeżeli Deployment jest wstrzymany:  
   ```bash
   kubectl -n thesis-lab-5 rollout resume deployment/api
   ```

   Jeżeli `describe`/logi potwierdzą błędną `readinessProbe`, popraw Deployment:  
   ```bash
   kubectl -n thesis-lab-5 edit deployment api
   kubectl -n thesis-lab-5 rollout status deployment/api
   ```

   Przykład korekty ścieżki probe — wykonać tylko po potwierdzeniu, że poprawny endpoint to `/healthz`:  
   ```bash
   kubectl -n thesis-lab-5 patch deployment api --type=json -p='[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/healthz"}]'
   ```

4. **Niepewność:**  
   Wysoka/średnia. Ze zgłoszenia wynika tylko, że stara wersja nadal odpowiada i nowy rollout stoi. Główna diagnoza jest hipotezą; bez `get/describe/logs/events` nie można wskazać dokładnego mechanizmu.  
   Alternatywne hipotezy:  
   - nowe Pody v2 mają `ImagePullBackOff`/`CrashLoopBackOff` z powodu złego tagu obrazu lub konfiguracji,  
   - nowe Pody v2 są `Pending` z powodu limitów zasobów, `ResourceQuota`, reguł schedulowania, taintów lub affinity.
