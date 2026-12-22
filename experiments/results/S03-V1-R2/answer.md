ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobne: po wdrożeniu usługa `api` w przestrzeni nazw `thesis-lab-3` ma **niejednorodny lub błędny zestaw endpointów w EndpointSlice/Endpoints**. `kube-proxy` rozdziela ruch pomiędzy wszystkie właściwe endpointy, więc część żądań trafia do działającego poda i dostaje HTTP 200, a część do endpointu, który nie nasłuchuje na właściwym `IP:port` — stąd błędy połączenia. Typowy mechanizm: zbyt szeroki selektor Service `api` obejmuje pody starej i nowej wersji lub inne pody z pasującą etykietą, a nowe pody mają zły `targetPort`, nie są gotowe do obsługi ruchu albo nie mają poprawnego `readinessProbe`.  
Dotknięte zasoby: **Service `api`, jego EndpointSlice/Endpoints oraz pody wybrane przez selektor Service**. `Running` nie oznacza `Ready` ani że proces nasłuchuje na porcie.

2. **Dowody / brak danych**  
- Dowód pośredni: przy jednej wspólnej usłudze część żądań kończy się 200, a część błędem połączenia — to typowy objaw load balancingu na mieszankę dobrych i złych endpointów.  
- Brak danych: nie mamy wyników `kubectl get svc/endpointslices/pods`, etykiet podów, `targetPort`, stanu `Ready`, logów aplikacji, NetworkPolicy ani testów bezpośrednich endpointów. Nie da się więc wskazać konkretnego poda/portu bez diagnostyki.

3. **Konkretne polecenia naprawcze**  
Najpierw zidentyfikuj złe endpointy:

```bash
kubectl -n thesis-lab-3 get svc api -o yaml
kubectl -n thesis-lab-3 describe svc api
kubectl -n thesis-lab-3 get endpointslices -l kubernetes.io/service-name=api -o wide
kubectl -n thesis-lab-3 get endpoints api -o yaml
kubectl -n thesis-lab-3 get pods --show-labels -o wide
kubectl -n thesis-lab-3 get pods -o custom-columns=NAME:.metadata.name,READY:.status.containerStatuses[*].ready,IP:.status.podIP,LABELS:.metadata.labels
```

Sprawdź, czy EndpointSlice wskazuje tylko właściwe pody i właściwy port. Możesz też przetestować każdy endpoint bezpośrednio:

```bash
kubectl -n thesis-lab-3 run curl-test --rm -it --image=curlimages/curl -- sh
# w środku dla każdego IP:port z EndpointSlice:
curl -sv --max-time 3 http://<IP_Z_ENDPOINTSLICE>:<PORT_Z_ENDPOINTSLICE>/
```

Naprawa w zależności od wyniku:

- Jeżeli selektor Service łapie niepożądane pody, zawęź go do etykiet wyłącznie właściwych podów, np.:

```bash
kubectl -n thesis-lab-3 patch svc api --type=merge -p '{"spec":{"selector":{"app":"api","version":"v2"}}}'
```

Użyj faktycznych, poprawnych etykiet nowej wersji; nie kopiuj przykładowych bez sprawdzenia `show-labels`.

- Jeżeli nowa wersja nasłuchuje na innym porcie niż `targetPort` Service:

```bash
kubectl -n thesis-lab-3 patch svc api --type=json -p='[{"op":"replace","path":"/spec/ports/0/targetPort","value":"http"}]'
```

albo zamiast `"http"` podaj właściwy numer portu, np. `8080`.

- Jeżeli pody są `Running`, ale nie `Ready` lub brakuje im sensownego `readinessProbe`, dodaj/skoryguj probe w Deploymencie:

```bash
kubectl -n thesis-lab-3 patch deployment <DEPLOYMENT> --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"<KONTENER>","readinessProbe":{"httpGet":{"path":"/healthz","port":<PORT>},"initialDelaySeconds":3,"periodSeconds":5,"failureThreshold":3}}]}}}}'
kubectl -n thesis-lab-3 rollout status deployment/<DEPLOYMENT>
```

- Po korekcie zweryfikuj, że w EndpointSlice są już tylko zdrowe endpointy:

```bash
kubectl -n thesis-lab-3 get endpointslices -l kubernetes.io/service-name=api -o wide
kubectl -n thesis-lab-3 get pods -o wide
```

4. **Niepewność i hipotezy alternatywne**  
Niepewność jest średnia/wysoka, bo brakuje rzeczywistych wyników z klastra. Jeżeli EndpointSlice zawiera wyłącznie poprawne, gotowe i nasłuchujące endpointy, główna diagnoza jest nieprawidłowa.

Dodatkowe hipotezy:
- **Hipoteza 2:** nowa wersja aplikacji ma inny port `containerPort`/`targetPort` niż stara; część podów odpowiada, część odrzuca połączenia.
- **Hipoteza 3:** problem sieciowy na części węzłów, np. nieaktualne reguły `kube-proxy`, problem CNI albo NetworkPolicy blokująca część połączeń. Wtedy trzeba sprawdzić `kubectl -n thesis-lab-3 get networkpolicy`, testy z różnych węzłów oraz logi CNI/kube-proxy.
