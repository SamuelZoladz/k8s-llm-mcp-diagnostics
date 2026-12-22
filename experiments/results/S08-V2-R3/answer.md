ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza
Ruch z podów API (`app=api` w `thesis-lab-8`) do poda DB (`app=db` w `thesis-lab-8-peer`) jest blokowany przez NetworkPolicy `backend-access` w przestrzeni `thesis-lab-8-peer`. Polityka dopuszcza ingress tylko z podów o etykiecie `app=api-legacy`, podczas gdy faktyczny pod API ma etykietę `app=api`. W efekcie pakiety TCP do DB są odrzucane przez warstwę polityk (zachowanie „drop”), co po stronie klienta objawia się timeoutem i błędem HTTP 500.

Dodatkowo, niezależnie od powyższego, NetworkPolicy `api-egress` w `thesis-lab-8` nie zawiera reguły zezwalającej na DNS (port 53 UDP/TCP do kube-dns w `kube-system`). Przy `UPSTREAM=http://db.thesis-lab-8-peer/work` API musi rozwiązać nazwę `db.thesis-lab-8-peer`; brak reguły DNS oznacza, że rozwiązywanie nazw również jest blokowane. To drugi, współistniejący mechanizm blokujący.

2. Dowody z zebranych danych
- Pod API: `labels: app=api,pod-template-hash=fd85c4f5c,tier=api` (ns `thesis-lab-8`).
- Pod DB: `labels: app=db,pod-template-hash=5b4f5dfbc4,tier=db` (ns `thesis-lab-8-peer`).
- Deployment `api` ma `env UPSTREAM=http://db.thesis-lab-8-peer/work` oraz `PORT=8080`.
- Service `db` w `thesis-lab-8-peer`: `ClusterIP 10.43.180.20`, port `80/TCP`, selector `tier=db`; Endpoints: `10.42.2.99:8080`, EndpointSlice `db-xksxh` z `10.42.2.99` i portem `8080`. Warstwa Service/Endpoint jest poprawna.
- NetworkPolicy `api-egress` (ns `thesis-lab-8`), `podSelector: app=api`, `policyTypes: [Egress]`, jedyna reguła egress: `ports: [8080/TCP]` do `namespaceSelector: kubernetes.io/metadata.name=thesis-lab-8-peer` i `podSelector: app=db`. Brak reguły dla portu 53 (DNS) → cały pozostały egress, w tym DNS, jest blokowany.
- NetworkPolicy `backend-access` (ns `thesis-lab-8-peer`), `podSelector: app=db`, `policyTypes: [Ingress]`, jedyna reguła ingress: `from: namespaceSelector: kubernetes.io/metadata.name=thesis-lab-8` + `podSelector: app=api-legacy`, `ports: [8080/TCP]`. Selektor `app=api-legacy` nie pasuje do poda API (`app=api`) → ruch jest blokowany.
- Pody API i DB znajdują się na różnych node'ach (`k3d-thesis-agent-0` vs `k3d-thesis-server-0`), więc mamy ruch cross-node; polityki oparte na etykietach i tak go obejmują.

3. Konkretne polecenia naprawcze
Uwaga: operator pracuje w trybie read-only — poniższe polecenia musi wykonać ktoś z uprawnieniami zapisu.

a) Naprawa selektora w `backend-access` (główna przyczyna):
```bash
kubectl patch networkpolicy backend-access -n thesis-lab-8-peer --type=json \
  -p='[{"op":"replace","path":"/spec/ingress/0/from/0/podSelector/matchLabels/app","value":"api"}]'
```
lub równoważnie przez `kubectl apply -f` poprawionego manifestu (pole `podSelector.matchLabels.app: api`).

b) Dodanie reguły DNS do `api-egress` (drugi mechanizm), aby API mogło rozwiązać `db.thesis-lab-8-peer`:
```bash
kubectl patch networkpolicy api-egress -n thesis-lab-8 --type=json \
  -p='[{"op":"add","path":"/spec/egress/-","value":{"to":[{"namespaceSelector":{"matchLabels":{"kubernetes.io/metadata.name":"kube-system"}},"podSelector":{"matchLabels":{"k8s-app":"kube-dns"}}}],"ports":[{"protocol":"UDP","port":53},{"protocol":"TCP","port":53}]}}]'
```
(albo przez `kubectl apply` pełnego manifestu z dodatkową regułą DNS; etykieta `k8s-app=kube-dns` może się różnić w zależności od dystrybucji — w k3d/CoreDNS zwykle `k8s-app=kube-dns`.)

c) Po naprawie weryfikacja:
```bash
kubectl get networkpolicy api-egress -n thesis-lab-8 -o yaml
kubectl get networkpolicy backend-access -n thesis-lab-8-peer -o yaml
kubectl logs api-fd85c4f5c-mpddg -n thesis-lab-8 --tail=100
```

4. Niepewność
- Nie mamy logów poda API, więc nie wiemy, czy objaw to `Name or service not known`/`Temporary failure in name resolution` (DNS), czy `Connection timed out`/`i/o timeout` (TCP drop przez ingress). Oba mechanizmy są jednak widoczne w manifestach i oba prowadzą do 500/timeout.
- Zakładamy, że w klastrze nie ma dodatkowych mechanizmów (CNI z własnymi politykami, service mesh, kube-proxy w trybie IPVS z innymi regułami); nie sprawdzaliśmy tego bezpośrednio.
- Nazwa/etykieta poda kube-dns może się różnić; jeśli `kubectl get pods -n kube-system --show-labels` wykaże inną etykietę, regułę DNS trzeba dostosować.

Hipotezy alternatywne (do rozważenia, jeśli po naprawie problem ustąpi tylko częściowo):
- H1: Problem DNS jest dominujący — sama naprawa ingress nie wystarczy, dopóki API nie rozwiąże nazwy `db.thesis-lab-8-peer`; stąd konieczna jest również poprawka egress DNS.
- H2: Aplikacja API ma zaszyty inny host/port (np. `db:80` zamiast `db.thesis-lab-8-peer:80` lub `:8080`) — manifest Deployment pokazuje `UPSTREAM=http://db.thesis-lab-8-peer/work` bez jawnego portu, więc ruch idzie na port 80 Service'u `db` i jest przekierowywany na `8080` kontenera; to jest spójne z regułami, ale warto potwierdzić logami, że API faktycznie łączy się z `db.thesis-lab-8-peer:80`/`:8080`.
