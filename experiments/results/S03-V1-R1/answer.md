ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najprawdopodobniej `Service/api` w przestrzeni nazw `thesis-lab-3` kieruje ruch do mieszanki endpointów: części zdrowych Podów oraz Podów nowej wersji, które są w stanie `Running`, ale **nie przyjmują połączeń na `targetPort` usługi** – np. nasłuchują na innym porcie, jeszcze nie wystartowały albo nie są gotowe do ruchu, a mimo to znajdują się w EndpointSlice/Endpoints, bo brakuje poprawnego `readinessProbe`/`startupProbe` lub włączone jest `publishNotReadyAddresses: true`. W efekcie kube-proxy losowo kieruje żądania: część trafia do sprawnego backendu i kończy się HTTP 200, część do niedostępnego portu/procesu i kończy się błędem połączenia. Dotknięty zasób: `Service/api` i jego EndpointSlice/Endpoints w `thesis-lab-3`, ewentualnie nowy Deployment/ReplicaSet/Pody nowej wersji.

2. **Dowody**  
- Dowód pośredni: jednocześnie HTTP 200 i błędy połączenia przy jednej usłudze wskazują na load balancing do co najmniej dwóch grup backendów o różnej osiągalności.  
- `Running` nie oznacza `Ready` ani tego, że proces nasłuchuje na właściwym porcie.  
- **Brak danych:** nie znamy YAML `Service/api`, jego selektora, `targetPort`, stanu EndpointSlice, readinessProbe, portów kontenerów, logów ani nazw Deploymentów/Podów. Z samego zgłoszenia nie można wskazać konkretnego Pod-a, Deploymentu ani numeru portu.

3. **Konkretne polecenia naprawcze/diagnostyczne**  
Najpierw sprawdź usługę i endpointy:
```bash
kubectl -n thesis-lab-3 get svc api -o yaml
kubectl -n thesis-lab-3 get endpoints api -o wide
kubectl -n thesis-lab-3 get endpointslice -l kubernetes.io/service-name=api -o yaml
kubectl -n thesis-lab-3 get pods -o wide --show-labels
kubectl -n thesis-lab-3 get deploy -o wide
```
Dla podejrzanych Podów:
```bash
kubectl -n thesis-lab-3 describe pod <pod>
kubectl -n thesis-lab-3 logs <pod> --tail=200
kubectl -n thesis-lab-3 exec <pod> -- sh -c 'ss -ltnp || netstat -ltnp'
```
Szybka mitigacja – wycofanie nowej wersji, jeśli problem pojawił się po wdrożeniu:
```bash
kubectl -n thesis-lab-3 rollout undo deployment/<nowy-deployment>
kubectl -n thesis-lab-3 rollout status deployment/<nowy-deployment>
```
Jeśli potwierdzisz niezgodność portu, popraw `targetPort` usługi np. przez:
```bash
kubectl -n thesis-lab-3 edit svc api
# ustaw spec.ports[*].targetPort na faktyczny port/nazwę portu, na którym słuchają wszystkie Pody
```
lub przykładowo, gdy kontenery wystawiają nazwany port `http`:
```bash
kubectl -n thesis-lab-3 patch svc api --type=merge -p '{"spec":{"ports":[{"name":"http","port":80,"targetPort":"http","protocol":"TCP"}]}}'
```
Dodanie/wymuszenie gotowości nowych Podów:
```bash
kubectl -n thesis-lab-3 patch deployment <nowy-deployment> --type=json -p '[{"op":"add","path":"/spec/template/spec/containers/0/readinessProbe","value":{"tcpSocket":{"port":<port>},"initialDelaySeconds":5,"periodSeconds":5,"failureThreshold":3}},{"op":"add","path":"/spec/template/spec/containers/0/startupProbe","value":{"tcpSocket":{"port":<port>},"failureThreshold":30,"periodSeconds":2}}]'
```
Jeśli probe już istnieje, użyj `replace` zamiast `add` lub popraw przez `kubectl edit deployment <nowy-deployment>`.

Upewnij się, że usługa nie publikuje niegotowych adresów:
```bash
kubectl -n thesis-lab-3 patch svc api --type=merge -p '{"spec":{"publishNotReadyAddresses":false}}'
```
Na koniec restart i weryfikacja:
```bash
kubectl -n thesis-lab-3 rollout restart deployment/<nowy-deployment>
kubectl -n thesis-lab-3 rollout status deployment/<nowy-deployment>
kubectl -n thesis-lab-3 get endpointslice -l kubernetes.io/service-name=api -o yaml
kubectl -n thesis-lab-3 get pods -o wide --show-labels
```

4. **Niepewność**  
Umiarkowana do wysokiej. Zgłoszenie nie pozwala jednoznacznie wskazać konkretnego Deploymentu, Pod-a ani portu. Główna hipoteza jest prawdopodobna, jeśli w EndpointSlice/Endpoints widać Pody nowej wersji, które nie są gotowe lub nie nasłuchują na `targetPort`. Jeśli EndpointSlice zawiera tylko gotowe Pody, a błędy dotyczą klientów spoza klastra, należy sprawdzić `externalTrafficPolicy: Local`. Jeśli selektor `Service/api` obejmuje również Pody innego workloadu, przyczyną może być zbyt szeroki selektor.

Dodatkowe hipotezy alternatywne:
- **`externalTrafficPolicy: Local`** dla usługi typu NodePort/LoadBalancer – węzły bez lokalnego endpointu odrzucają część połączeń. Sprawdzenie/naprawa:
```bash
kubectl -n thesis-lab-3 get svc api -o jsonpath='{.spec.type}{" "}{.spec.externalTrafficPolicy}{"\n"}'
kubectl -n thesis-lab-3 patch svc api --type=merge -p '{"spec":{"externalTrafficPolicy":"Cluster"}}'
```
- **Zbyt szeroki lub kolidujący selektor** `Service/api`, przez który usługa łapie Pody innej wersji/workloadu albo Pody kończące pracę bez graceful shutdown. Sprawdź etykiety i rozważ zawężenie selektora oraz poprawne `preStop`/`terminationGracePeriodSeconds`/`maxUnavailable`.
