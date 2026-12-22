ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
   Usługa `Service/api` w przestrzeni `thesis-lab-1` ma selektor `tier=api`, więc kieruje ruch do dwóch podów: `api-a-775fffc6b9-xflq8` oraz `api-b-bb7469ff8-cp8c7`. Pod `api-a` ma w środowisku procesu nieaktualną wartość `UPSTREAM` wskazującą na `http://missing-db/work` – najprawdopodobniej z momentu startu poda, gdy ConfigMap `settings` miał jeszcze starą wartość. Próba rozwiązania nazwy `missing-db` kończy się błędem DNS, więc aplikacja zwraca HTTP 500 dla operacji odczytu (`/work`). Pod `api-b` ma poprawną wartość `http://db/work` i zwraca 200. Dlatego część żądań trafia na `api-a` i kończy się 500, a część na `api-b` i działa.  
   **Dotknięty zasób:** Deployment/Pod `api-a` (pośrednio `Service/api`).

2. **Dowody z zebranych danych**  
   - `kubectl get svc api -o yaml` – selektor `tier=api`; `kubectl get endpointslice -o wide` pokazuje endpointy `10.42.2.69` (`api-a`) i `10.42.0.65` (`api-b`).  
   - `kubectl logs api-a-775fffc6b9-xflq8 ...` – wielokrotnie `status: 500` z `"stage": "dns"`, `"error": "[Errno -2] Name does not resolve"`, `"host": "missing-db"`.  
   - `kubectl logs api-b-bb7469ff8-cp8c7 ...` – `status: 200` oraz `"upstream": "http://db/work"` i odpowiedzi z `db-5b4f5dfbc4-mgvfj`.  
   - `kubectl get cm settings -o yaml` – aktualna wartość `upstream: http://db/work` (poprawna).  
   - `kubectl logs db-5b4f5dfbc4-mgvfj ...` – baza odpowiada 200, więc `db` działa.  
   - `kubectl describe deploy api-a` / `api-b` – oba pobierają `UPSTREAM` z ConfigMap `settings`, ale pod `api-a` wystartował wcześniej (15:34:54) niż `api-b` (15:35:29); zmienne środowiskowe z ConfigMap nie odświeżają się w działającym podzie.

3. **Konkretne polecenia naprawcze**  
   Wymusić ponowne utworzenie poda `api-a`, aby wczytał aktualny ConfigMap:
   ```bash
   kubectl -n thesis-lab-1 rollout restart deployment/api-a
   ```
   Następnie zweryfikować:
   ```bash
   kubectl -n thesis-lab-1 rollout status deployment/api-a
   kubectl -n thesis-lab-1 get pods -o wide
   kubectl -n thesis-lab-1 get endpointslice -o wide
   kubectl -n thesis-lab-1 logs <nowy-pod-api-a> --tail=100
   ```
   W logach nowego poda `api-a` powinno pojawić się `"upstream": "http://db/work"` i statusy 200 dla `/work`.  
   Opcjonalnie, jeśli intencją jest kierowanie ruchu tylko do nowej wersji `api-b`, należy zmienić selektor `Service/api` na `app=api-b` lub usunąć Deployment `api-a` – wymaga to jednak decyzji właściciela aplikacji.

4. **Informacja o niepewności**  
   Nie mamy bezpośredniego wglądu w wartość zmiennej `UPSTREAM` wewnątrz działającego procesu `api-a` (wymagałoby to `exec`), ale logi `api-a` jednoznacznie pokazują używanie hosta `missing-db`, podczas gdy bieżący ConfigMap zawiera `db`. To bardzo silnie wskazuje na nieodświeżoną konfigurację w podzie `api-a`. Po restarcie należy potwierdzić, że nowy pod ma poprawny `UPSTREAM` i że DNS w klastrze rozwiązuje nazwę `db`.

**Dodatkowe hipotezy alternatywne**  
- `Service/api` celowo lub przypadkowo obejmuje dwa różne wdrożenia (`api-a` i `api-b`) o odmiennym stanie konfiguracji; docelowo może być konieczne zawężenie selektora lub ujednolicenie wersji.  
- Błąd DNS `missing-db` może pochodzić z innego starego manifestu/Helm release, który nadpisał konfigurację; jednak bieżący ConfigMap jest poprawny, więc najbardziej prawdopodobny jest brak restartu poda `api-a`.
