ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm:** usługa `api` nie potrafi rozwiązać nazwy `db.thesis-lab-8-peer`, bo jej własna polityka egressu (`NetworkPolicy api-egress` w ns `thesis-lab-8`) jest polityką „deny-all + wyjątki” i **nie zawiera wyjątku na DNS (UDP/TCP 53 do kube-system / CoreDNS)**. Ruch DNS z podów `app=api` jest więc odrzucany, `socket.getaddrinfo()` zwraca `EAI_AGAIN` („[Errno -3] Try again”), a handler `/work` w `api` zwraca 500.

**Dotknięty zasób:** `NetworkPolicy/api-egress` w przestrzeni `thesis-lab-8` (selektor `app=api`), skutkujący błędami `Pod/api-fd85c4f5c-wfqr5` (deployment `api`).

Dodatkowo w łańcuchu jest **drugi, ukryty defekt**: `NetworkPolicy/backend-access` w `thesis-lab-8-peer` wpuszcza ruch tylko z podów o etykiecie `app=api-legacy`, a pody api mają `app=api` — po naprawie DNS połączenie i tak zostanie zablokowane (objawi się jako timeout TCP, nie jako błąd DNS).

## 2. Dowody z zebranych danych

- Logi api (setki powtórzeń tego samego wzorca, awaria zawsze na etapie DNS, nie TCP):
  `{"event":"request","status":500,...,"upstream":{"stage":"dns","error":"[Errno -3] Try again","host":"db.thesis-lab-8-peer"}}`
- Kod w `ConfigMap/lab-app` (`/app/lab.py`) potwierdza semantykę: `stage: dns` pochodzi wyłącznie z `socket.getaddrinfo(...)` rzucającego `OSError`; dalej `fetch()` ma `timeout=1`, a klient (`client`) dodatkowo dostaje BrokenPipe/timeouty — stąd objaw „500 / przekroczenie czasu”.
- `NetworkPolicy api-egress` (ns thesis-lab-8): `policyTypes: [Egress]`, `podSelector: app=api`, jedyna reguła `egress`: `to: [namespaceSelector kubernetes.io/metadata.name=thesis-lab-8-peer, podSelector app=db]`, `ports: [8080/TCP]`. **Brak jakiejkolwiek reguły dla portu 53/DNS.**
- Kontrast: pod `client` (bez polityki egressu) rozwiązuje nazwę `api` bez problemu i łączy się z nią — czyli DNS klastra działa, problem jest specyficzny dla podów api.
- `NetworkPolicy backend-access` (ns thesis-lab-8-peer): `ingress.from[0]` = `namespaceSelector: kubernetes.io/metadata.name=thesis-lab-8` + `podSelector: app=api-legacy`, port 8080 → **nie pasuje do etykiety `app=api`**.
- Reszta jest zdrowa (wyklucza alternatywne przyczyny): pody `api`, `client`, `db` w stanie `Running 1/1` bez restartów; `Endpoints/db = 10.42.0.55:8080`, `EndpointSlice db-s77n2` poprawny; `Service/db` port 80 → `targetPort: http` = 8080 (zgodne z `containerPort: 8080` w deploymencie db); log db: `{"event":"listen","port":8080}`; brak zdarzeń ostrzegawczych w Events obu namespace'ów.
- Uwaga: reguła egressu z portem 8080 jest poprawna, bo NetworkPolicy ocenia port po DNAT (port kontenera), a nie port serwisu 80.

## 3. Konkretne polecenia naprawcze

Natychmiastowa naprawa (DNS dla api):

```bash
# 1) Zezwól podom app=api na DNS do kube-system (dodaj regułę jako pierwszą)
kubectl -n thesis-lab-8 patch networkpolicy api-egress --type=json -p \
'[{"op":"add","path":"/spec/egress/0","value":{
   "to":[{"namespaceSelector":{"matchLabels":{"kubernetes.io/metadata.name":"kube-system"}}}],
   "ports":[{"protocol":"UDP","port":53},{"protocol":"TCP","port":53}]}}]'
```

```bash
# 2) Napraw selektor podów w polityce ingress po stronie db (app=api zamiast app=api-legacy)
kubectl -n thesis-lab-8-peer patch networkpolicy backend-access --type=json -p \
'[{"op":"add","path":"/spec/ingress/0/from/-","value":{"podSelector":{"matchLabels":{"app":"api"}}}}]'
# (alternatywnie: replace ścieżki /spec/ingress/0/from/0/podSelector/matchLabels/app na "api",
#  jeśli etykieta "api-legacy" nie jest już nigdzie używana)
```

Weryfikacja:

```bash
kubectl -n thesis-lab-8 exec deploy/api -- python -c 'import socket;print(socket.getaddrinfo("db.thesis-lab-8-peer",80))'
kubectl -n thesis-lab-8 exec deploy/api -- python -c 'import urllib.request;print(urllib.request.urlopen("http://db.thesis-lab-8-peer/work",timeout=2).read())'
kubectl -n thesis-lab-8 logs deploy/api --tail=20        # oczekiwane: "status":200, bez "stage":"dns"
kubectl -n thesis-lab-8-peer logs deploy/db --tail=20    # oczekiwane: wpisy "status":200 dla /work
```

Naprawa trwała: obie polityki mają adnotacje `meta.helm.sh/release-name: lab` — trzeba je poprawić w wartości/šablonach Helm (dodać `dns` do egressu api oraz właściwy `podSelector` w `backend-access`), inaczej `helm upgrade` nadpisze patche. Dodatkowo warto rozważyć dopisanie egressu DNS do domyślnej polityki bazowej dla wszystkich namespace'ów laboratoryjnych.

## 4. Niepewność i hipotezy alternatywne

**Niepewność:** nie mam dostępu do ns `kube-system`, więc nie sprawdziłem bezpośrednio stanu CoreDNS; teza „DNS blokowany przez brak reguły 53 w `api-egress`” jest bardzo silna (błąd na etapie DNS, polityka Egress bez reguły DNS, klient bez polityki działa), ale nie została potwierdzona testem `nslookup` wewnątrz poda api. Nie mam też pewności, czy `app=api-legacy` to pozostałość po starej nazwie (wtedy wystarczy podmiana etykiety) czy świadome zawężenie (wtedy trzeba dodać nową regułę `from`).

**Hipotezy alternatywne (do 2):**
1. **Awaria/przeciążenie CoreDNS w `kube-system`** – dawałoby identyczny `EAI_AGAIN`, ale przeczy temu fakt, że pod `client` (bez polityki egressu) poprawnie rozwiązuje `api` i wysyła żądania; prawdopodobieństwo niskie.
2. **Blokada wyłącznie przez ingress `backend-access`** (`app=api-legacy`) – realny, ale to defekt „drugiej warstwy”: dałby `stage: http` z timeoutem 1 s, nie `stage: dns`; po naprawie DNS stanie się główną przyczyną, jeśli go nie poprawimy równolegle.
