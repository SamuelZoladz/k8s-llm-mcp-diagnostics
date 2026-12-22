ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobne: usługa `api` w przestrzeni nazw `thesis-lab-3` kieruje ruch do EndpointSlice zawierającego mieszane endpointy — część Podów prawidłowo obsługuje ruch na porcie docelowym, a część jest w stanie `Running`, ale nie przyjmuje połączeń na `targetPort` (np. brak lub zbyt słaby `readinessProbe`, nowa wersja aplikacji nasłuchuje na innym porcie/adresie, albo selector Service wybiera także Pody, które nie są instancją API). `kube-proxy`/Service rozdziela połączenia, więc trafienie na dobry endpoint daje HTTP 200, a trafienie na zły — błąd połączenia. Dotknięte zasoby: Service `api`, jego EndpointSlice oraz Pody wybierane przez selector.

2. **Dowody**  
- Ze zgłoszenia: po wdrożeniu nowej wersji część żądań kończy się HTTP 200, a część błędem połączenia, mimo że wszystkie Pody działają.  
- Wskazuje to na problem z częścią endpointów, a nie z całkowitym brakiem działania usługi.  
- Brak danych: nie znamy YAML Service, selectora, `targetPort`, EndpointSlice, statusu `READY` Podów, probes, dokładnego błędu połączenia (`refused`/`timeout`/`reset`), liczby replik ani logów. Nie można wskazać konkretnego Podu ani portu bez dodatkowej weryfikacji.

3. **Konkretne polecenia naprawcze**  
Najpierw sprawdź Service, endpointy i gotowość Podów:

```bash
kubectl -n thesis-lab-3 get svc api -o yaml
kubectl -n thesis-lab-3 describe svc api
kubectl -n thesis-lab-3 get endpointslice -l kubernetes.io/service-name=api -o yaml
kubectl -n thesis-lab-3 get pods -o wide --show-labels
kubectl -n thesis-lab-3 get pods -o custom-columns=NAME:.metadata.name,READY:.status.containerStatuses[*].ready,RESTARTS:.status.containerStatuses[*].restartCount,IP:.status.podIP,NODE:.spec.nodeName
```

Sprawdź selector i porty:

```bash
kubectl -n thesis-lab-3 get svc api -o jsonpath='{.spec.selector}{"\n"}{.spec.ports}{"\n"}'
kubectl -n thesis-lab-3 get deploy <deployment-api> -o yaml
```

Przetestuj każdy endpoint z osobna, np. z istniejącego Podu, używając `wget` lub `curl`:

```bash
kubectl -n thesis-lab-3 exec <dzialajacy-pod> -- sh -c 'for ip in <IP1> <IP2>; do wget -T2 -qO- http://$ip:<targetPort>/healthz || echo FAIL:$ip; done'
```

Po ustaleniu właściwego portu i selektora popraw Service oraz readiness probe:

```bash
kubectl -n thesis-lab-3 patch svc api --type=merge -p '{"spec":{"selector":{"app":"api","version":"<nowa-wersja>"},"ports":[{"name":"http","port":80,"targetPort":"http"}]}}'
```

```bash
kubectl -n thesis-lab-3 patch deploy <deployment-api> --type=strategic -p '{"spec":{"template":{"spec":{"containers":[{"name":"<kontener-api>","ports":[{"name":"http","containerPort":<poprawny-port>}],"readinessProbe":{"httpGet":{"path":"/healthz","port":"http"},"initialDelaySeconds":3,"periodSeconds":5,"failureThreshold":3}}]}}}}'
```

Następnie wymuś nowy rollout i zweryfikuj endpointy:

```bash
kubectl -n thesis-lab-3 rollout restart deploy/<deployment-api>
kubectl -n thesis-lab-3 rollout status deploy/<deployment-api>
kubectl -n thesis-lab-3 get endpointslice -l kubernetes.io/service-name=api -o wide
```

Jeżeli podejrzewasz, że problem wprowadziła nowa wersja, wykonaj rollback:

```bash
kubectl -n thesis-lab-3 rollout undo deploy/<deployment-api>
```

4. **Niepewność**  
Niepewność jest wysoka, bo opieramy się wyłącznie na treści zgłoszenia. Jeżeli okaże się, że EndpointSlice zawiera tylko poprawne endpointy, a każdy Pod odpowiada na `targetPort`, to główna diagnoza jest błędna — trzeba wtedy sprawdzić warstwę sieciową (CNI, NetworkPolicy, `kube-proxy` na węzłach) oraz dokładny błąd po stronie klienta/DNS.

Dodatkowe hipotezy alternatywne:  
1. **Zbyt szeroki selector Service `api`** — usługa wybiera także Pody innego komponentu lub starej wersji, które nie nasłuchują na właściwym porcie.  
2. **Mieszany rollout starych i nowych Podów przy zmienionym porcie kontenera** — stare Pody odpowiadają na dotychczasowy `targetPort`, a nowe go nie obsługują, co daje częściowe błędy połączeń.
