ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Niezgodność portu docelowego w usłudze `api` z rzeczywistym portem nasłuchu jednego z backendów.**

Usługa `service/api` (selector `tier=api`, `port: 80`, `targetPort: 8080` – wartość **liczbowa**) skupia oba Deploymenty: `api-a` (kontener nasłuchuje na **8080**) oraz `api-b` (kontener nasłuchuje na **9090**, `PORT=9090`, `containerPort: 9090`). Ponieważ `targetPort` jest podany jako liczba, kube-proxy kieruje ruch do `10.42.2.36:8080` (pod api-b) — a tam nic nie nasłuchuje. Gniazdo odrzuca SYN → klient dostaje `connect: connection refused`. Około połowa żądań (te trafiające na api-b przez losowy wybór endpointu w iptables/IPVS) kończy się błędem, pozostałe trafiają na api-a i wracają HTTP 200.

Dlaczego Pody są zdrowe, a problem niewidoczny w statusie: readiness probe `api-b` używa **nazwanego** portu `http` (czyli 9090 w tym Podzie), więc sonda nie wykrywa rozjazdu — Pod jest `Ready`, ale niedostępny pod portem z Service.

## 2. Dowody z zebranych danych

- `get service api -o yaml`: `ports: [{name: http, port: 80, targetPort: 8080}]`, selector `tier: api`.
- `get endpoints api`: `10.42.2.36:8080, 10.42.2.37:8080` — oba Pody wystawione na porcie **8080**.
- `get deployments -o yaml`: `api-a` → `PORT: "8080"`, `containerPort: 8080`; `api-b` → `PORT: "9090"`, `containerPort: 9090`; oba mają etykietę `tier: api` (dlatego oba są w jednej usłudze). Sonda readiness w obu: `port: http` (nazwany).
- `describe pod api-b-…`: `Port: 9090/TCP (http)`, `Ready: True`, `Restart Count: 0`.
- Log `api-b`: `{"event":"listen","port":9090,...}` — potwierdzenie nasłuchu na 9090; brak jakichkolwiek logów `request` z api-b.
- Log `client`: naprzemiennie `status: 200, backend: api-a-…` oraz `status: 0, error: "[Errno 111] Connection refused", stage: "http", host: "api"` — błąd na etapie TCP (host rozwiązany, więc DNS działa), brak jakiegokolwiek 5xx z backendu.
- Log `api-a`: wyłącznie `status: 200` — api-a obsługuje wszystkie udane żądania.
- `get networkpolicies`: brak (pusta lista) → wykluczono blokady sieciowe. Brak restartów/nieudanych sond w `get events`.

## 3. Polecenia naprawcze

Najszybsza naprawa (bez zmiany obrazu) — użycie **nazwanego** portu w Service, aby kube-proxy rozwiązywał `http` per-Pod (8080 dla api-a, 9090 dla api-b). Oba Pody mają port nazwany `http`, więc to zadziała:

```bash
kubectl -n thesis-lab-3 patch svc api --type=merge -p \
  '{"spec":{"ports":[{"name":"http","port":80,"protocol":"TCP","targetPort":"http"}]}}'
```

Weryfikacja:

```bash
kubectl -n thesis-lab-3 get endpoints api -o wide        # oczekiwane: 10.42.2.36:9090, 10.42.2.37:8080
kubectl -n thesis-lab-3 logs deploy/client --tail=20     # oczekiwane: wyłącznie status: 200, backend api-a i api-b
kubectl -n thesis-lab-3 logs deploy/api-b --tail=20      # powinny pojawić się wpisy event=request, status=200
```

Alternatywa „doktrynalna” (spójny port we wszystkich replikach) — ujednolicić api-b do 8080, pamiętając, że trzeba zmienić **oba** pola, inaczej sonda readiness (nazwany port `http` = containerPort) przestanie przechodzić:

```bash
kubectl -n thesis-lab-3 patch deploy api-b --type=json -p \
  '[{"op":"replace","path":"/spec/template/spec/containers/0/env/1/value","value":"8080"},
    {"op":"replace","path":"/spec/template/spec/containers/0/ports/0/containerPort","value":8080}]'
kubectl -n thesis-lab-3 rollout status deploy/api-b
```

Wycofanie zmiany / przywrócenie spójności po stronie Helm (Deploymenty mają adnotacje `meta.helm.sh/release-name: lab`, więc ręczne patche zostaną nadpisane przy kolejnym `helm upgrade`):

```bash
helm -n thesis-lab-3 upgrade lab <chart> --set api-b.port=8080   # lub targetPort: http w values
helm -n thesis-lab-3 history lab
helm -n thesis-lab-3 rollback lab <poprzednia-rewizja>           # jeśli nowa wersja zmieniła port api-b
```

## 4. Niepewność

- Wysoka pewność co do mechanizmu: rozjazd `targetPort: 8080` vs nasłuch 9090 w api-b jest bezpośrednio widoczny w specyfikacji i potwierdzony błędem `Errno 111` przy braku jakichkolwiek żądań w logach api-b.
- Umiarkowana niepewność co do „właściwego” kierunku naprawy (nazwany port vs przywrócenie 8080 w api-b) — zależy od intencji nowej wersji; nie widzę manifestu/values chartu, więc nie wiem, czy 9090 to zamierzona zmiana, czy regresja. Nie mam też dostępu do `kubectl exec/curl`, więc weryfikacja jest pośrednia (endpoints + logi po zmianie Service).
- Nie sprawdzałem konfiguracji kube-proxy/IPVS ani stanu CoreDNS (nie są dostępne w tej przestrzeni nazw); na podstawie danych nie są one jednak potrzebne do wyjaśnienia objawu.

Hipotezy alternatywne (mniej prawdopodobne):
1. **Niespójne/rozjeżdżające się EndpointSlice** (np. reszta wpisów ze starej wersji) — odrzucone: jedyny slice `api-wrlkb` zawiera dokładnie 2 adresy odpowiadające aktualnym Podom, ale warto to potwierdzić po zmianie.
2. **Awaryjność warstwy sieci między węzłami** (client na `k3d-thesis-agent-0`, apki na `k3d-thesis-server-0`) — mało prawdopodobne: błędy są deterministyczne (tylko „co drugie” żądanie, zawsze przy braku wpisu w logach api-b), a nie losowo-sieciowe; niemniej przy utrzymywaniu się problemów po naprawie Service warto sprawdzić `get nodes` i polityki Cilium/kube-proxy.
