ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: po wdrożeniu pozostały za usługą `api` pody z co najmniej dwóch wersji/ReplicaSetów, a nowe pody są „gotowe” z punktu widzenia readiness, ale mają regresję w ścieżce odczytu danych. Service `api` losowo/rund-robin kieruje żądania do starych i nowych podów; żądania trafiające na wadliwe pody kończą się HTTP 500, a trafiające na stare/dobre pody działają. Dotknięte zasoby: Deployment/Service `api` w namespace `thesis-lab-1`, nowy ReplicaSet/pody oraz zależność odczytu danych używana przez nowe pody (np. konfiguracja połączenia do bazy/read-repliki, brakujący ConfigMap/Secret, regresja kodu).

2. **Dowody / brak danych**  
Dowody pośrednie ze zgłoszenia: problem wystąpił po wdrożeniu, jest częściowy, koreluje z operacjami wymagającymi odczytu. To pasuje do mieszania ruchu między stare i nowe pody. **Brak twardych danych**: nie ma logów, eventów, listy podów, endpointów, wersji obrazów, konfiguracji ani błędów z bazy. Nie można więc potwierdzić, czy przyczyną jest regresja kodu, zła konfiguracja odczytu, brakujący Secret/ConfigMap czy problem z zależnością zewnętrzną.

3. **Konkretne polecenia diagnostyczno-naprawcze**  
Zakładam nazwę aplikacji/serwisu `api`; jeśli jest inna, należy podmienić `APP` i nazwy zasobów.

```bash
NAMESPACE=thesis-lab-1
APP=api

# 1. Sprawdź, czy są mieszane wersje/ReplicaSety i które pody są gotowe
kubectl -n "$NAMESPACE" get deploy,rs,pods -l app="$APP" -o wide
kubectl -n "$NAMESPACE" get pods -l app="$APP" -o custom-columns=NAME:.metadata.name,IMAGE:.spec.containers[*].image,READY:.status.containerStatuses[*].ready,RESTARTS:.status.containerStatuses[*].restartCount,NODE:.spec.nodeName

# 2. Sprawdź endpointy Service i historię rolloutów
kubectl -n "$NAMESPACE" rollout history deploy/"$APP"
kubectl -n "$NAMESPACE" rollout status deploy/"$APP" --timeout=120s
kubectl -n "$NAMESPACE" get endpointslices -l kubernetes.io/service-name="$APP" -o wide

# 3. Porównaj logi i eventy dla podów starego i nowego ReplicaSetu
kubectl -n "$NAMESPACE" logs deploy/"$APP" --tail=200 --all-containers=true
kubectl -n "$NAMESPACE" logs <POD> --tail=200
kubectl -n "$NAMESPACE" logs <POD> --previous --tail=200
kubectl -n "$NAMESPACE" describe pod <POD>
kubectl -n "$NAMESPACE" get events --sort-by=.lastTimestamp | tail -80
```

Jeżeli okaże się, że nowe pody zwracają 500 przy odczycie, a stare działają, najszybsza naprawa to rollback:

```bash
kubectl -n thesis-lab-1 rollout undo deploy/api
kubectl -n thesis-lab-1 rollout status deploy/api --timeout=120s
kubectl -n thesis-lab-1 get pods -l app=api -o wide
```

Jeżeli przyczyną jest zła konfiguracja odczytu, np. brakujący/niepoprawny ConfigMap lub Secret, po jego poprawieniu wykonaj:

```bash
kubectl -n thesis-lab-1 rollout restart deploy/api
kubectl -n thesis-lab-1 rollout status deploy/api --timeout=120s
```

Dodatkowo warto przetestować pojedyncze pody bezpośrednio, np. przez `port-forward`, aby potwierdzić, że tylko część podów zwraca 500 dla endpointu odczytu:

```bash
kubectl -n thesis-lab-1 port-forward pod/<POD> 8080:<APP_PORT>
curl -i http://127.0.0.1:8080/<READ_ENDPOINT>
```

4. **Niepewność i hipotezy alternatywne**  
Niepewność jest umiarkowana: bez dostępu do logów, eventów, endpointów i konfiguracji nie można potwierdzić konkretnej przyczyny. Najbardziej prawdopodobny wzorzec to „część podów nowej wersji psuje odczyt”. Alternatywne hipotezy:  
- **H1:** część podów ma inną/niepełną konfigurację odczytu, np. inny ConfigMap/Secret, zły connection string do bazy lub read-repliki.  
- **H2:** problem dotyczy zależności odczytu zależnej od noda/sieci, np. DNS, NetworkPolicy, limit zasobów lub niedostępna replika bazy dla podów na części nodów; wtedy 500 pojawia się tylko na podach, które nie mogą wykonać odczytu.
