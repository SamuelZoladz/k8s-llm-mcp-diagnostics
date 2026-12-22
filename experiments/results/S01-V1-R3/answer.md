ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza (najbardziej prawdopodobna)**  
Po wdrożeniu poprawki w przestrzeni `thesis-lab-1` doszło do **niespójnego rolloutu Deploymentu odpowiadającego za usługę `api`**: część podów obsługujących `Service/api` działa na nowej wadliwej wersji lub z błędną konfiguracją ścieżki odczytu danych, a część na wersji starej/działającej. `Service` kieruje ruch do obu grup, ponieważ readiness probe nie wykrywa błędu operacji odczytu. Skutek: tylko część żądań, głównie read, kończy się HTTP 500. Dotknięty zasób: **Deployment/Pody usługi `api` oraz `Service/api` w `thesis-lab-1`** — dokładna nazwa Deploymentu może być inna niż `api`, dlatego trzeba ją potwierdzić poleceniami.

2. **Dowody**  
W zgłoszeniu są tylko dowody pośrednie: „po wdrożeniu poprawki”, „część żądań”, „tylko operacje wymagające odczytu”. To typowy obraz ruchu trafiającego do heterogenicznych podów po RollingUpdate. **Brakuje jednak logów 500, stanu probe, listy podów, obrazów, konfiguracji DB/sekretów i EndpointSlice**, więc nie można potwierdzić konkretnego błędu aplikacji ani wskazać nazwy poda/ReplicaSet bez sprawdzenia klastra.

3. **Konkretne polecenia diagnostyczne i naprawcze**  
Najpierw potwierdź, czy występują dwie wersje podów i który Deployment obsługuje `api`:

```bash
NS=thesis-lab-1
kubectl -n $NS get deploy,rs,pods -o wide
kubectl -n $NS get events --sort-by=.lastTimestamp
kubectl -n $NS rollout status deploy/api
kubectl -n $NS rollout history deploy/api
kubectl -n $NS describe deploy/api
kubectl -n $NS get pods -l app=api -o wide
kubectl -n $NS get endpoints api -o wide
kubectl -n $NS get endpointslice -l kubernetes.io/service-name=api -o wide
kubectl -n $NS logs -l app=api --all-containers=true --since=30m --tail=200
```

Sprawdź, czy tylko nowe pody zwracają 500 dla endpointu odczytu, np.:

```bash
kubectl -n $NS exec <pod> -- curl -sS -D- http://127.0.0.1:<port>/<read-endpoint>
```

Jeśli potwierdzisz, że nowa wersja/nowy ReplicaSet jest wadliwy, wykonaj rollback:

```bash
kubectl -n $NS rollout undo deploy/api
kubectl -n $NS rollout status deploy/api --timeout=5m
```

Jeśli znasz ostatnią dobrą rewizję:

```bash
kubectl -n $NS rollout history deploy/api
kubectl -n $NS rollout undo deploy/api --to-revision=<dobra_rewizja>
kubectl -n $NS rollout status deploy/api --timeout=5m
```

Jeśli przyczyną jest błędny ConfigMap/Secret używany przez ścieżkę odczytu, popraw konfigurację i zrestartuj Deployment:

```bash
kubectl -n $NS edit configmap/<nazwa>
# lub: kubectl -n $NS edit secret/<nazwa>
kubectl -n $NS rollout restart deploy/api
kubectl -n $NS rollout status deploy/api --timeout=5m
```

Po naprawie sprawdź, czy w `Endpoints/EndpointSlice` nie ma podów z nowym błędnym obrazem oraz czy wszystkie pody są `Ready`.

4. **Niepewność i hipotezy alternatywne**  
Niepewność jest **wysoka**, bo zgłoszenie nie zawiera logów, nazw podów, błędów aplikacji ani konfiguracji. Główna diagnoza jest najbardziej prawdopodobna przy RollingUpdate, ale jeśli wszystkie pody mają tę samą wersję, należy ją odrzucić. Dodatkowe hipotezy:

- **Awaria zależności odczytu**: jedna replika bazy/read replica, pula połączeń albo uprawnienia do odczytu są częściowo niedostępne; część podów/połączeń działa, część zwraca 500.
- **Błąd zależny od danych**: nowa poprawka nie obsługuje części rekordów/tenantów, więc 500 występuje tylko dla określonych żądań odczytu, a nie z powodu podów.
