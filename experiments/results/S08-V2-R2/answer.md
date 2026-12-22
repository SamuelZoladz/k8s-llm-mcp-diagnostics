ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza

Główny mechanizm to błędnie skonstruowana `NetworkPolicy` `api-egress` w przestrzeni `thesis-lab-8`. Polityka zezwala podom API wyłącznie na egress TCP/8080 do podów `app=db` w `thesis-lab-8-peer`, a nie zezwala na ruch DNS (UDP/TCP 53) do CoreDNS/kube-dns. W efekcie `socket.getaddrinfo("db.thesis-lab-8-peer", ...)` w API kończy się błędem `[Errno -3] Try again` (EAI_AGAIN), API zwraca HTTP 500, a klient widzi timeout.

Dodatkowo, niezależnie od DNS, druga `NetworkPolicy` `backend-access` w `thesis-lab-8-peer` dopuszcza ruch do bazy tylko z podów o etykiecie `app=api-legacy`, podczas gdy faktyczne pody API mają etykietę `app=api`. To drugi błąd konfiguracji, który ujawniłby się po naprawie DNS (połączenie TCP do DB zostałoby zablokowane i objawiałoby się timeoutem).

2. Dowody z zebranych danych

- Logi API (`thesis-lab-8/api-fd85c4f5c-qd25l`) powtarzają:
  `"status": 500, "upstream": {"stage": "dns", "error": "[Errno -3] Try again", "host": "db.thesis-lab-8-peer"}`.
  Błąd jest na etapie rozwiązywania nazwy, a nie na etapie TCP/HTTP — czyli wina leży po stronie DNS/egress, nie samej bazy.
- Pod DB (`thesis-lab-8-peer/db-5b4f5dfbc4-27h92`) działa i nasłuchuje: log `{"event": "listen", "port": 8080, ...}`. `Endpoints/db` ma adres `10.42.2.97:8080`, więc sam obiekt Service i Endpoints są poprawne.
- `describe networkpolicy api-egress -n thesis-lab-8` pokazuje `Policy Types: Egress` i jedyną regułę egress: port 8080/TCP do `namespaceSelector: kubernetes.io/metadata.name=thesis-lab-8-peer` i `podSelector: app=db`. Brak reguły na port 53 (UDP/TCP) do kube-dns — a gdy istnieje egress-owa NetworkPolicy z selektorem podów, cały inny egress jest domyślnie blokowany.
- `describe pod api-...` potwierdza `UPSTREAM: http://db.thesis-lab-8-peer/work`, `PORT 8080`, kontener Running/Ready, brak restartów, więc awaria nie jest po stronie samego procesu API.
- `describe networkpolicy backend-access -n thesis-lab-8-peer` pokazuje ingress z `namespaceSelector: kubernetes.io/metadata.name=thesis-lab-8` i `podSelector: app=api-legacy`. W `describe pod api-...` faktyczna etykieta to `app=api` (oraz `tier=api`, `pod-template-hash=fd85c4f5c`) — nie ma `app=api-legacy`. Reguła ingress nie dopasuje więc podów API.
- Logi klienta pokazują `Connection refused` tuż po starcie (API jeszcze nie nasłuchiwał), a potem `timed out` przy `http://api/work`. Wynika to z tego, że żądanie API do bazy wisi dłużej niż 1 s timeout klienta; w logach API widać `BrokenPipeError: [Errno 32] Broken pipe`, co jest skutkiem zerwania połączenia przez klienta, a nie przyczyną.

3. Konkretne polecenia naprawcze

A. Dodać do `api-egress` regułę egress na DNS (UDP/TCP 53) do kube-dns w `kube-system`:

```bash
kubectl patch networkpolicy api-egress -n thesis-lab-8 --type=json -p='[
  {"op":"add","path":"/spec/egress/-","value":{
    "ports":[{"protocol":"UDP","port":53},{"protocol":"TCP","port":53}],
    "to":[{"namespaceSelector":{"matchLabels":{"kubernetes.io/metadata.name":"kube-system"}},
           "podSelector":{"matchLabels":{"k8s-app":"kube-dns"}}}]}}
]'
```

B. Poprawić selektor w `backend-access`, aby dopuszczał `app=api` (a nie `app=api-legacy`):

```bash
kubectl patch networkpolicy backend-access -n thesis-lab-8-peer --type=json -p='[
  {"op":"replace","path":"/spec/ingress/0/from/0/podSelector/matchLabels/app","value":"api"}
]'
```

C. Ponieważ obie polityki mają `app.kubernetes.io/managed-by=Helm` i `meta.helm.sh/release-name: lab`, w praktyce trwałą naprawą jest poprawa values w Helm chart i `helm upgrade`, np.:

```bash
helm upgrade lab <chart> -n thesis-lab-8 \
  --reuse-values \
  --set networkPolicy.apiEgress.allowDns=true \
  --set networkPolicy.dbIngress.fromPodSelector=api
```

(patch z punktów A i B zadziała doraźnie, ale kolejny `helm upgrade` nadpisze zmiany — docelowo należy poprawić chart).

D. Weryfikacja po naprawie (poza trybem read-only — wymaga `exec` przez osobę z uprawnieniami):

```bash
kubectl exec -it api-fd85c4f5c-qd25l -n thesis-lab-8 -- nslookup db.thesis-lab-8-peer
kubectl logs api-fd85c4f5c-qd25l -n thesis-lab-8 --tail=20
kubectl logs client-65c775f75d-5j5pl -n thesis-lab-8 --tail=20
```

Oczekiwane: brak `stage: dns` w logach API, w logach klienta `status: 200, ok: true`.

4. Niepewność i hipotezy alternatywne

Niepewność: nie mam bezpośredniego dowodu (np. `dig`/`nslookup` z poda API przed naprawą ani stanu podów CoreDNS), że to właśnie `NetworkPolicy` blokuje DNS — wnioskuję to z połączenia faktu istnienia egress-owej polityki z komunikatem `stage: dns` i `EAI_AGAIN`. Warto to potwierdzić np. `kubectl get pods -n kube-system -l k8s-app=kube-dns` oraz testem DNS z poda API po naprawie.

Hipoteza alternatywna 1: CoreDNS/kube-dns w `kube-system` jest w złym stanie (CrashLoopBackOff, brak endpointów). Wtedy DNS nie działałby dla nikogo — sprawdzenie: `kubectl get pods,endpoints -n kube-system -l k8s-app=kube-dns` i logi CoreDNS.

Hipoteza alternatywna 2: CNI w klastrze (k3d) nie egzekwuje `NetworkPolicy` i faktyczną przyczyną jest coś innego, np. błędne `/etc/resolv.conf` w podzie API (np. `dnsPolicy` inna niż `ClusterFirst`). Sprawdzenie: `kubectl get pod api-fd85c4f5c-qd25l -n thesis-lab-8 -o yaml` w części `spec.dnsPolicy`/`dnsConfig`. Jednak gdyby polityka nie była egzekwowana, nie widzielibyśmy korelacji czasowej z wprowadzeniem `api-egress`; dodatkowo `EAI_AGAIN` przy działającym CoreDNS jest klasycznym objawem blokady egress na porcie 53.
