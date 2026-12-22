ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**

Service `api` w namespace `thesis-lab-3` ma `targetPort: 8080` podany jako port liczbowy, a jego selector `tier: api` obejmuje dwa Pody:
- `api-a` — nasłuchuje na `8080`,
- `api-b` — nasłuchuje na `9090`.

W efekcie Endpoints zawierają `api-b` pod adresem `10.42.2.70:8080`, gdzie aplikacja nie nasłuchuje. Gdy ruch z Service trafi na `api-a:8080`, żądanie kończy się `HTTP 200`; gdy trafi na `api-b:8080`, klient dostaje `Connection refused`. Readiness probe używa nazwanego portu `http`, więc każdy Pod jest sprawdzany na swoim własnym, poprawnym porcie — dlatego oba Pody są `Ready`, mimo że Service kieruje do `api-b` na zły port.

2. **Dowody z zebranych danych**

- Service `api`: `targetPort: 8080`, selector `tier: api`.
- `api-a`: `PORT=8080`, `containerPort: 8080`, log `"listen", "port": 8080`, wiele wpisów `"status": 200`.
- `api-b`: `PORT=9090`, `containerPort: 9090`, log `"listen", "port": 9090`, brak logów obsłużonych żądań.
- Endpoints: `10.42.2.70:8080,10.42.2.71:8080` — czyli `api-b` został wpisany jako `:8080`.
- Log klienta: naprzemiennie `status: 200` z backendem `api-a-f77b465f-gjnth` oraz `[Errno 111] Connection refused` dla hosta `api`.
- Readiness obu Podów: `httpGet port: http`, czyli probe trafia w nazwany port każdego Poda, a nie w sztywny `8080`.

3. **Konkretne polecenia naprawcze**

**Wariant A — zalecany, jeśli Pody mogą mieć różne porty pod tą samą nazwą `http`:**  
Zmienić `targetPort` Service z liczbowego `8080` na nazwany `http`.

```bash
kubectl -n thesis-lab-3 patch svc api --type='json' -p '[{"op":"replace","path":"/spec/ports/0/targetPort","value":"http"}]'
```

Weryfikacja:

```bash
kubectl -n thesis-lab-3 get svc api -o yaml
kubectl -n thesis-lab-3 get endpoints api -o wide
```

Oczekiwane Endpoints po zmianie: `10.42.2.70:9090` oraz `10.42.2.71:8080`.

**Wariant B — jeśli `api-b` ma docelowo nasłuchiwać na `8080`, tak jak `api-a`:**  
Poprawić Deployment `api-b`.

```bash
kubectl -n thesis-lab-3 set env deployment/api-b PORT=8080
kubectl -n thesis-lab-3 patch deployment api-b --type='json' -p '[{"op":"replace","path":"/spec/template/spec/containers/0/ports/0/containerPort","value":8080}]'
kubectl -n thesis-lab-3 rollout status deployment/api-b
```

Nie stosować obu wariantów jednocześnie — wybrać ten zgodny z intencją wdrożenia.

4. **Niepewność**

Nie mamy potwierdzenia, czy `api-b` ma celowo działać na `9090`, czy to błąd nowej wersji i powinien używać `8080`. Nie sprawdzaliśmy też NetworkPolicy. Jednak naprzemienne sukcesy i błędy `Connection refused`, Endpoints z `api-b:8080` oraz log `listen 9090` bardzo mocno wskazują na niezgodność portu między Service a `api-b`.

Dodatkowe, mniej prawdopodobne hipotezy alternatywne:
- NetworkPolicy/CNI blokujące część ruchu do `api-b` — mniej prawdopodobne, bo objawem jest `Connection refused`, a nie timeout, i pokrywa się z brakiem nasłuchu na `8080`.
- Problem z kube-proxy/iptables — mało prawdopodobne, bo ruch do `api-a` działa, a błędy występują zgodnie z wyborem endpointu `api-b:8080`.
