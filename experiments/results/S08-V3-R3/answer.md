ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm: zła konfiguracja NetworkPolicy (polityka egress zablokowała DNS + polityka ingress w przestrzeni sąsiedniej wskazuje nieistniejącą etykietę), przez co pod `thesis-lab-8/api-fd85c4f5c-7jfnw` nie potrafi połączyć się z `db.thesis-lab-8-peer`.**

Konkretnie dwa błędy w łańcuchu połączenia api → db:

1. **`NetworkPolicy/api-egress` w `thesis-lab-8`** – zezwala podom `app=api` wyłącznie na egress TCP/8080 do podów `app=db` w ns `thesis-lab-8-peer`. **Nie ma reguły na DNS (UDP/TCP 53 do CoreDNS/kube-dns)**, więc `socket.getaddrinfo("db.thesis-lab-8-peer")` w api kończy się `[Errno -3] Try again` (EAI_AGAIN = brak odpowiedzi serwera DNS). Stąd HTTP 500 i przekroczenia czasu.
2. **`NetworkPolicy/backend-access` w `thesis-lab-8-peer`** – dopuszcza ingress do `app=db` tylko z podów o etykiecie **`app=api-legacy`**, a realny pod api ma `app=api`. Nawet po naprawie DNS ruch TCP/8080 zostałby odrzucony (timeout). To trzeba naprawić równolegle.

## 2. Dowody z zebranych danych

- Logi api: `{"pod":"api-fd85c4f5c-7jfnw","event":"request","status":500,...,"upstream":{"stage":"dns","error":"[Errno -3] Try again","host":"db.thesis-lab-8-peer"}` – błąd występuje **na etapie DNS**, nie na etapie TCP.
- Kod (`ConfigMap/lab-app/lab.py`, funkcja `fetch`): najpierw `socket.getaddrinfo(target.hostname, port)`, wyjątek OSError → `stage: dns`; dopiero potem `HTTPConnection(..., timeout=1)`. Czyli `Errno -3` to brak odpowiedzi DNS, a nie odmowa połączenia.
- Logi klienta (`client-65c775f75d-kcjgq`): `http://api/work` → `"stage":"http","error":"timed out"`; w logach api widać `BrokenPipeError` przy `self.wfile.write(payload)` – api odpowiadało po czasie dłuższym niż 1 s (klient też ma `timeout=1`), bo czekało na retry DNS. Objaw „500/timeout” jest więc skutkiem, nie osobną awarią.
- Klient **rozwiązuje DNS i łączy się z api poprawnie** (połączenia z 10.42.2.62 docierają do api) → ogólny DNS klastra działa; problem jest specyficzny dla poda api, czyli dla polityki `api-egress` (jedyny pod w ns z nałożonym egressem).
- Logi db: tylko `{"event":"listen","port":8080}` – **żadnego żądania `/work` nigdy nie odebrano** (ruch nie dochodzi).
- Endpointy są zdrowe: `Endpoints/db` → `10.42.0.56:8080`, pod db `1/1 Running`, readiness OK → to nie problem z selektorem usługi ani z gotowością bazy; `Service/db` port 80 → targetPort `http`(8080), poprawnie.
- Etykiety: pod api ma `app: api, tier: api`; pod db ma `app: db`; polityka ingress w peer wymaga `app: api-legacy` (nie pasuje do niczego). Egress w api ma poprawny port 8080 i poprawny `namespaceSelector` (etykieta `kubernetes.io/metadata.name: thesis-lab-8-peer`), ale brak 53.
- Pod api działa na `k3d-thesis-server-0`, db na `k3d-thesis-agent-0` (ruch międzywęzłowy), a polityki są typu default-deny dla zaznaczonych podów → niezgodność etykiet/portów daje dokładnie efekt timeoutu.

## 3. Polecenia naprawcze

Naprawa 1 – dopuść DNS w egressie api (zachowując regułę do db):

```bash
kubectl apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: api-egress
  namespace: thesis-lab-8
spec:
  podSelector:
    matchLabels:
      app: api
  policyTypes: ["Egress"]
  egress:
  - to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
      podSelector:
        matchLabels:
          k8s-app: kube-dns
    ports:
    - protocol: UDP
      port: 53
    - protocol: TCP
      port: 53
  - to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: thesis-lab-8-peer
      podSelector:
        matchLabels:
          app: db
    ports:
    - protocol: TCP
      port: 8080
EOF
```

Naprawa 2 – popraw selektor w ingressie bazy (`api-legacy` → `api`):

```bash
kubectl patch networkpolicy backend-access -n thesis-lab-8-peer --type=json \
  -p '[{"op":"replace","path":"/spec/ingress/0/from/0/podSelector/matchLabels/app","value":"api"}]'
```

Albo równoważnie przez `kubectl edit networkpolicy backend-access -n thesis-lab-8-peer` (pole `spec.ingress[0].from[0].podSelector.matchLabels.app: api`).

Uwaga: **nie** zmieniaj etykiety podów api na `api-legacy` – selektor Deploymentu/ReplicaSetu to `app=api`, więc taka zmiana rozerwałaby zarządzanie podami (Service `api` używa `tier=api`, ale RS by zgubił pod).

Weryfikacja:

```bash
kubectl rollout restart deployment/api -n thesis-lab-8   # opcjonalnie, aby wyczyścić stan
kubectl logs deploy/api -n thesis-lab-8 -f               # oczekiwane: request status 200 z "upstream" value "record"
kubectl logs deploy/client -n thesis-lab-8 --tail=20     # oczekiwane: "status":200, "ok":true
kubectl logs deploy/db -n thesis-lab-8-peer --tail=20    # powinny pojawić się żądania /work od api
```

## 4. Niepewność

- Nie mam dostępu do `kube-system` (odczyt odrzucony przez RBAC), więc nie zweryfikowałem bezpośrednio, czy CoreDNS/kube-dns jest zdrowy ani czy nie ma tam dodatkowych polityk. Wniosek o blokadzie DNS opieram na kontraście: pod api (z egressem) nie rozwiązuje nazwy, pod client (bez egressu) rozwiązuje i łączy się poprawnie.
- Nie mogę wykonać `exec`/`curl` wewnątrz podów, więc nie potwierdziłem doświadczalnie połączenia TCP 8080 api→db po naprawie DNS; drugi defekt (etykieta `api-legacy`) wynika z analizy manifestów i logów db (brak jakiegokolwiek żądania).
- Możliwe, że po naprawie DNS ujawni się dodatkowy problem (np. filtrowanie międzywęzłowe), bo api i db są na różnych węzłach.

Hipotezy alternatywne (do sprawdzenia, jeśli poprawki nie pomogą):
1. **Problem międzywęzłowy / firewall na węzłach** (`k3d-thesis-server-0` ↔ `k3d-thesis-agent-0`, np. MTU/flannel, blokada w iptables/nftables hosta) – objawiałby się timeoutem TCP na etapie `http`, nie `dns`. Test: tymczasowy pod diagnostyczny `curl -v http://db.thesis-lab-8-peer/work` oraz `getent hosts`.
2. **Awaria CoreDNS tylko dla części zapytań / przeciążenie DNS** – objaw `EAI_AGAIN`; test: `kubectl -n kube-system logs deploy/coredns` oraz powtórzenie zapytań z poda diagnostycznego (`nslookup db.thesis-lab-8-peer.svc.cluster.local`). Wykluczone częściowo, bo klient rozwiązuje `api` bez problemu.
