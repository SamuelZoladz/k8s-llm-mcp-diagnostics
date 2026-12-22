ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm: blokada ruchu DNS (UDP/TCP 53) przez politykę sieciową `NetworkPolicy/api-egress` w przestrzeni `thesis-lab-8`.**

Polityka `api-egress` ma `policyTypes: [Egress]` (czyli domyślnie odrzuca cały ruch wychodzący) i dopuszcza **wyłącznie** ruch TCP/8080 do podów `app=db` w namespace `thesis-lab-8-peer`. Nie ma żadnej reguły zezwalającej podowi `api` na wysłanie zapytań DNS do CoreDNS w `kube-system`. W efekcie wywołanie `socket.getaddrinfo("db.thesis-lab-8-peer", 8080)` w kodzie aplikacji nie może rozwiązać nazwy i zwraca `[Errno -3] Try again` (EAI_AGAIN — typowy objaw "drop" pakietów DNS, a nie braku rekordu), aplikacja odpowiada **HTTP 500**, a klient kończy się „timed out” (jego timeout to 1 s, a `getaddrinfo` w `api` blokuje się dłużej).

Dotknięty zasób: pod `api-fd85c4f5c-tjcvf` (Deployment `api`), źródło problemu: `NetworkPolicy/api-egress` w `thesis-lab-8`.

**Drugi, ukryty defekt (ujawni się po naprawie DNS):** `NetworkPolicy/backend-access` w `thesis-lab-8-peer` wpuszcza do `app=db` tylko pody o etykiecie `app: api-legacy`, podczas gdy realny pod to `app: api` (+ `tier: api`). Po odblokowaniu DNS połączenie TCP do `db:8080` zostanie odrzucone. Oba defekty trzeba naprawić razem.

## 2. Dowody z zebranych danych

- Log `api` (jądro sprawy):
  `{"event":"request","status":500,...,"upstream":{"stage":"dns","error":"[Errno -3] Try again","host":"db.thesis-lab-8-peer"}}` — błąd na etapie DNS, nie HTTP.
- `NetworkPolicy/api-egress` (ns `thesis-lab-8`): `policyTypes: [Egress]`, jedna reguła `to: [namespaceSelector thesis-lab-8-peer + podSelector app: db], ports: [TCP/8080]` — **brak reguły dla portu 53**.
- `NetworkPolicy/backend-access` (ns `thesis-lab-8-peer`): ingress `from: namespaceSelector thesis-lab-8 + podSelector app: api-legacy`, port 8080.
- Etykiety podów (`--show-labels`): `api-fd85c4f5c-tjcvf` → `app=api,tier=api` (brak `api-legacy`), `db-5b4f5dfbc4-gft5g` → `app=db,tier=db`.
- Log `db`: tylko `{"event":"listen","port":8080}` — **żadnego wpisu `event:"request"`**, czyli ruch z `api` nigdy nie dotarł do bazy.
- Endpoints poprawnie zestawione: `endpoints/db 10.42.2.58:8080`, `endpoints/api 10.42.0.54:8080`; `Service/api` (tier=api) i `Service/db` (tier=db, port 80→targetPort http=8080) — warstwa Service/DNS-nazw jest OK, więc problem nie leży w selektorach usług.
- `Deployment/api`: `UPSTREAM=http://db.thesis-lab-8-peer/work`, port 8080 — zgodne z polityką egress po porcie; niezgodne po DNS.
- Log `client`: `status 0 ... "timed out"` (pojedynczeConnection refused tylko na starcie, przed podniesieniem `api`) — potwierdza objaw „przekroczenie czasu” widziany przez użytkownika, będący pochodną blokady DNS w `api`.
- Brak innych polityk w obu namespace (tylko te dwie) — ruch `client → api` nie jest blokowany politykami, więc źródłem 500 jest wyłącznie wywołanie do `db`.

## 3. Polecenia naprawcze

A. Dopuścić DNS w egress `api` (naprawa główna):

```bash
kubectl patch networkpolicy api-egress -n thesis-lab-8 --type=json -p '[
 {"op":"add","path":"/spec/egress/-","value":{
   "to":[{"namespaceSelector":{"matchLabels":{"kubernetes.io/metadata.name":"kube-system"}}}],
   "ports":[{"protocol":"UDP","port":53},{"protocol":"TCP","port":53}]}}]'
```

B. Zsynchronizować ingress w peer z realnymi etykietami `api`:

```bash
kubectl patch networkpolicy backend-access -n thesis-lab-8-peer --type=json -p '[
 {"op":"replace","path":"/spec/ingress/0/from/0/podSelector/matchLabels","value":{"app":"api"}}]'
```

(Alternatywa, jeśli woli się zachować nazwę `api-legacy`: `kubectl label pod -n thesis-lab-8 -l app=api api-legacy=true --overwrite` — ale to obejście, nie naprawa.)

C. Weryfikacja:

```bash
kubectl logs deploy/api -n thesis-lab-8 --tail=20          # oczekiwane status:200, brak stage:dns
kubectl logs deploy/db  -n thesis-lab-8-peer --tail=20     # oczekiwany event:"request", status:200
kubectl get networkpolicy -n thesis-lab-8 -o yaml
```

D. Trwale: polityki są zarządzane przez Helm (`meta.helm.sh/release-name: lab`), więc poprawki należy wprowadzić w values/chartach (dodać regułę DNS do `api-egress`, poprawić `podSelector` w `backend-access`) i wykonać `helm upgrade lab <chart> -n thesis-lab-8`; inaczej `kubectl patch` zostanie nadpisany przy kolejnym deployu. Opcjonalnie rozważyć podniesienie timeoutu w `api` (obecnie 1 s), ale to nie jest przyczyną.

## 4. Niepewność

- Nie mam dostępu do `exec`/narzędzi sieciowych w podach, więc blokadę DNS wnioskuję z `EAI_AGAIN` w logach + braku reguły 53 w polityce; nie widziałem bezpośrednio zrzutu pakietów. Pewność wysoka, ale pośrednia.
- Nie mogłem odczytać polityk w `kube-system` ani konfiguracji CNI — zakładam, że NetworkPolicy są faktycznie egzekwowane (k3s/k3d z kontrolerem kube-router domyślnie je egzekwuje) i że CoreDNS działa; jeśli DNS działa inaczej (np. NodeLocal DNS), adres docelowy reguły 53 mógłby wymagać innego `namespaceSelector`/`ipBlock`.
- Adresowanie: egress dopuszcza port 8080, a `UPSTREAM` używa portu 80 usługi `db` (tłumaczonego przez DNAT na 8080) — zaobserwowane 500 wynika z DNS, lecz kolejność sprawdzania (DNS → egress → ingress) może maskować dalsze problemy do momentu naprawy obu polityk.

**Hipotezy alternatywne (do 2):**
1. Po naprawie DNS nadal wystąpiłby błąd — winna jest niezgodność `podSelector: app: api-legacy` w `backend-access` (ns `thesis-lab-8-peer`) z etykietą `app=api`; objaw zmieniłby się z `stage:"dns"` na `stage:"http"`/timeout. W praktyce to równoległy defekt, który trzeba naprawić w tej samej zmianie.
2. Zbyt agresywne timeouty (klient 1 s, `api` 1 s na upstream) mogą sprawiać, że nawet po odblokowaniu ruchu część żądań będzie raportowana jako „timed out” przy chwilowych opóźnieniach — warto zweryfikować po naprawie i ewentualnie zwiększyć timeouty.
