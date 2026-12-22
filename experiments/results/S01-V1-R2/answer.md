ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: **niepełny/niejednorodny rollout Deploymentu `api` w przestrzeni `thesis-lab-1`**. Service `api` kieruje ruch do mieszanki podów starego i nowego ReplicaSetu, a nowe pody mają regresję w ścieżce **odczytu danych** (np. błąd zapytania, konfiguracji połączenia do bazy/read-repliki/cache). Dlatego żądania trafiające na wadliwe pody kończą się HTTP 500, a trafiające na stare/zdrowe pody działają poprawnie.  
Dotknięte zasoby: **Deployment `api`, nowy ReplicaSet/Pody, Service/Endpoints `api`**; ewentualnie zależność odczytu, np. baza/read-replica/cache.

2. **Dowody / brak danych**  
Brak danych operacyjnych: nie ma logów, eventów, listy podów, wersji obrazów, stanu rollout ani Endpoints. Z samego zgłoszenia wynikają tylko przesłanki:  
- problem pojawił się **po wdrożeniu poprawki**,  
- dotyczy **części żądań**, więc możliwy jest mix replik/wersji albo błąd zależny od danych,  
- dotyczą **operacji odczytu**, co wskazuje na read-path lub zależność odczytową.  
To sugeruje główną diagnozę, ale jej nie potwierdza.

3. **Konkretne polecenia diagnostyczno-naprawcze**  
Poniżej zakładam, że Deployment i Service nazywają się `api`; jeśli nie, ustal nazwy pierwszym poleceniem.

```bash
kubectl -n thesis-lab-1 get deploy,rs,pods,svc,endpoints -o wide
kubectl -n thesis-lab-1 rollout status deploy/api
kubectl -n thesis-lab-1 rollout history deploy/api
kubectl -n thesis-lab-1 get pods -l app=api -o wide
kubectl -n thesis-lab-1 get pods -l app=api -o custom-columns=NAME:.metadata.name,IMAGE:.spec.containers[*].image,READY:.status.containerStatuses[*].ready
kubectl -n thesis-lab-1 logs -l app=api --all-containers --since=30m --prefix | grep -Ei '500|error|exception|sql|select|read|timeout|refused|denied'
kubectl -n thesis-lab-1 get events --sort-by=.lastTimestamp | tail -n 50
kubectl -n thesis-lab-1 get endpoints api -o wide
```

Jeśli potwierdzisz, że 500 koreluje z nowym ReplicaSetem/obrazem/podami, wykonaj rollback jako natychmiastowe ograniczenie skutków:

```bash
kubectl -n thesis-lab-1 rollout undo deploy/api
kubectl -n thesis-lab-1 rollout status deploy/api --timeout=5m
kubectl -n thesis-lab-1 get pods -l app=api -o wide
kubectl -n thesis-lab-1 get endpoints api -o wide
```

W razie potrzeby rollback do konkretnej wersji:

```bash
kubectl -n thesis-lab-1 rollout history deploy/api
kubectl -n thesis-lab-1 rollout undo deploy/api --to-revision=<POPRZEDNIA_REWIZJA>
kubectl -n thesis-lab-1 rollout status deploy/api --timeout=5m
```

Jeżeli rollback potwierdzi, że problem wprowadziła nowa wersja, należy poprawić kod/konfigurację read-path i wdrożyć hotfix. Jeśli po naprawie konfiguracji potrzebny będzie restart podów:

```bash
kubectl -n thesis-lab-1 rollout restart deploy/api
kubectl -n thesis-lab-1 rollout status deploy/api --timeout=5m
```

4. **Niepewność**  
**Umiarkowana/duża.** Bez logów, eventów, stanu rollout i korelacji 500 z konkretnym podem/obrazem nie można jednoznacznie potwierdzić mechanizmu. Główna diagnoza jest najbardziej prawdopodobna z treści zgłoszenia, ale wymaga weryfikacji. Jeśli 500 występują na wszystkich podach tylko dla części danych, to bardziej prawdopodobny jest błąd zależny od danych niż mix wersji.

**Dodatkowe hipotezy alternatywne:**  
- **Błąd zależny od danych w nowym kodzie odczytu** — np. nieobsłużony `NULL`, brakujący indeks, timeout lub błędne zapytanie dla części rekordów; dotyczy Deploymentu `api` oraz bazy/cache.  
- **Niespójność współdzielonej zależności odczytu** — np. jedna read-replica, cache lub pool połączeń działa błędnie, albo pody używają różnych/nieaktualnych Secret/ConfigMap; dotyczy ConfigMap/Secret, EndpointSlice zależności, bazy/read-repliki.
