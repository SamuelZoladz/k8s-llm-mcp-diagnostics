ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Usługa `Service/api` w namespace `thesis-lab-3` ma selektor `tier: api`, który obejmuje **dwa różne Pody API**: `api-a` i `api-b`. Oba Pody trafiają do EndpointSlice/Endpoints jako gotowe, a usługa kieruje ruch na **port 8080**. Jednak:
- `api-a` faktycznie nasłuchuje na porcie **8080**,
- `api-b` faktycznie nasłuchuje na porcie **9090**.

W efekcie kube-proxy losowo kieruje część połączeń do `api-b:8080`, gdzie nic nie nasłuchuje, co daje `Connection refused`. Część połączeń trafia do `api-a:8080` i kończy się HTTP 200. To nie jest awaria całej sieci ani wszystkich Podów, tylko **niespójność portu docelowego między `Service/api` a Podem `api-b`** przy zbyt szerokim selektorze usługi.

Dotknięte zasoby: `Service/api` oraz `Deployment/Pod api-b` — mechanizm to błędne mapowanie `targetPort: 8080` na Pod, który słucha na `9090`.

2. **Dowody z zebranych danych**
- `Service/api`:
  - `selector: tier: api`
  - `port: 80`
  - `targetPort: 8080`
- Oba Pody mają label `tier=api`, więc oba są wybierane przez usługę:
  - `api-a-...` → `10.42.0.74`
  - `api-b-...` → `10.42.2.74`
- `Endpoints/api` oraz `EndpointSlice` zawierają **oba** adresy jako `ready: true`, z portem **8080**:
  - `10.42.0.74:8080`
  - `10.42.2.74:8080`
- Log `api-a`:
  - `"event": "listen", "port": 8080`
  - następnie wiele wpisów `"event": "request", "status": 200`
- Log `api-b`:
  - tylko `"event": "listen", "port": 9090`
  - brak wpisów o obsłużonych żądaniach
- Log klienta:
  - na przemian `status: 200`, `backend: api-a-...`
  - oraz `status: 0`, `[Errno 111] Connection refused`, `host: api`
- To dokładnie odpowiada sytuacji, w której część połączeń trafia do `api-a:8080`, a część do `api-b:8080`, gdzie nie ma nasłuchującego procesu.

3. **Konkretne polecenia naprawcze**

Poniższe komendy są do wykonania przez osobę z prawem zapisu. Operator tylko do odczytu nie powinien ich wykonywać.

**A. Szybkie przywrócenie dostępności — czasowo wyłącz `api-b` z usługi `api`**  
To jest doraźne obejście, jeśli najważniejsze jest zatrzymanie błędów połączenia:

```bash
kubectl -n thesis-lab-3 patch svc api --type=merge -p '{"spec":{"selector":{"app":"api-a","tier":"api"}}}'
```

Weryfikacja:

```bash
kubectl -n thesis-lab-3 get endpoints api -o yaml
kubectl -n thesis-lab-3 get pods -o wide --show-labels
```

Po tej zmianie w Endpointach powinien zostać tylko `api-a`. Klient nie powinien już dostawać `Connection refused` z powodu `api-b:8080`.

**B. Docelowa naprawa, jeśli oba Pody mają obsługiwać ruch przez tę samą usługę**  
Trzeba sprawić, żeby `api-b` nasłuchiwał na tym samym porcie co `api-a`, czyli na **8080**. Samo ustawienie `containerPort` w manifeście nie wystarczy — trzeba zmienić rzeczywisty port aplikacji, np. przez zmienną środowiskową, argument lub konfigurację w Helm values. Najpierw należy sprawdzić konfigurację:

```bash
kubectl -n thesis-lab-3 describe deployment api-b
kubectl -n thesis-lab-3 describe pod api-b-9dd7864d6-q88gf
```

Jeżeli aplikacja czyta port ze zmiennej `PORT`, można tymczasowo ustawić:

```bash
kubectl -n thesis-lab-3 set env deployment/api-b PORT=8080
kubectl -n thesis-lab-3 rollout status deployment/api-b
```

Następnie sprawdzić log nowego Poda:

```bash
kubectl -n thesis-lab-3 get pods -o wide --show-labels
kubectl -n thesis-lab-3 logs <nowy-pod-api-b> --tail=50
```

W logu powinno pojawić się `"listen", "port": 8080`, a `Service/api` nadal może mieć `targetPort: 8080`.

Uwaga: zasoby mają adnotacje Helm (`meta.helm.sh/release-name: lab`). Trwała zmiana powinna być wprowadzona w chart/values i wdrożona przez `helm upgrade`, inaczej kolejny `helm upgrade` może nadpisać ręczny patch.

**C. Jeśli `api-b` ma pozostać na porcie 9090**  
Nie da się w jednym `Service` mieć różnych `targetPort` dla różnych Podów. Trzeba rozdzielić usługi, np.:

```bash
kubectl -n thesis-lab-3 expose deployment api-b --name=api-b --port=80 --target-port=9090
kubectl -n thesis-lab-3 patch svc api --type=merge -p '{"spec":{"selector":{"app":"api-a","tier":"api"}}}'
```

Wtedy `api` obsługuje tylko `api-a:8080`, a `api-b` jest dostępny przez osobną usługę `api-b:80 → 9090`. Routing nowej wersji trzeba wtedy rozwiązać na poziomie Ingress/Service Mesh, a nie przez wspólny `Service/api`.

**Weryfikacja po naprawie**

```bash
kubectl -n thesis-lab-3 get endpoints api -o yaml
kubectl -n thesis-lab-3 logs api-a-f77b465f-jkghr --tail=50
kubectl -n thesis-lab-3 logs api-b-9dd7864d6-q88gf --tail=50
kubectl -n thesis-lab-3 logs client-65c775f75d-hr9cd --tail=100
```

Oczekiwane: brak `Connection refused`, a w Endpointach tylko Pody rzeczywiście nasłuchujące na porcie wskazanym przez `targetPort`.

4. **Niepewność**
- Nie widziałem pełnego manifestu `Deployment/Pod api-b` z `pod -o yaml`, bo operator odrzucił tę flagę. Nie potwierdziłem więc, czy `api-b` ma readiness probe i jak dokładnie konfiguruje port. Log jednoznacznie pokazuje jednak `listen: 9090`, a EndpointSlice kieruje na `8080`, więc główny mechanizm jest bardzo dobrze udokumentowany.
- Nie wiem, czy docelowo `api-a` i `api-b` mają obsługiwać ten sam ruch, czy `api-b` jest nową wersją/canary. Jeśli oba mają być za jednym `Service`, trzeba ujednolicić port na 8080. Jeśli nie — trzeba rozdzielić selektory/usługi.
- Ponieważ zasoby są zarządzane przez Helm, ręczne `kubectl patch` może być tylko obejściem; trwała naprawa powinna trafić do chartu/values.
