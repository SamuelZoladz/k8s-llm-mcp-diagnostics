Mam już wystarczające dane, żeby postawić diagnozę. Ograniczenia narzędzia operatorskiego uniemożliwiły wgląd w `kube-system`, ale sama semantyka `NetworkPolicy`, którą już widzimy, w pełni wyjaśnia błąd na etapie DNS.

ODPOWIEDŹ KOŃCOWA

1) Główna diagnoza (mechanizm + dotknięty zasób)
Zła konfiguracja `NetworkPolicy` blokuje połączenie API→DB w dwóch miejscach:

- `NetworkPolicy/api-egress` w namespace `thesis-lab-8` (Helm release „lab”) ma `policyTypes: [Egress]` i `podSelector: app=api`, a jedyne dozwolone wyjście to `TCP/8080` do `thesis-lab-8-peer` (`namespaceSelector` po `kubernetes.io/metadata.name: thesis-lab-8-peer` + `podSelector: app=db`). Zgodnie z semantyką K8s każdy inny egress z poda `app=api` jest odrzucany — w tym **DNS (UDP/TCP 53) do CoreDNS w `kube-system`**. Skutek: nazwa `db.thesis-lab-8-peer` nie rozwiązuje się, pojawia się `EAI_AGAIN` (`[Errno -3] Try again`), a API zwraca HTTP 500.
- `NetworkPolicy/backend-access` w namespace `thesis-lab-8-peer` dopuszcza ingress tylko z namespace `thesis-lab-8` i `podSelector: app=api-legacy`, podczas gdy pod API ma etykietę `app=api`. Nawet po naprawie DNS ten selector zablokuje `TCP/8080` do DB — to drugi, utajony defekt tej samej warstwy sieciowej, który trzeba poprawić równolegle.

Dotknięte zasoby: `NetworkPolicy/api-egress` (namespace `thesis-lab-8`) oraz `NetworkPolicy/backend-access` (namespace `thesis-lab-8-peer`).

2) Dowody z zebranych danych
- Logi API (powtarzalne, cykliczne): `"upstream": {"stage": "dns", "error": "[Errno -3] Try again", "host": "db.thesis-lab-8-peer"}` przy `status: 500` — błąd jest na etapie rozwiązywania DNS, nie TCP. `BrokenPipeError` to skutek uboczny zerwania połączenia przez klienta, nie przyczyna.
- `api-egress` YAML: brak jakiejkolwiek reguły `ports: 53` (UDP/TCP); jedyna reguła to `port: 8080 / TCP` do `thesis-lab-8-peer`/`app=db`. Przy `policyTypes: Egress` to default-deny dla całej reszty egressu, w tym DNS.
- `backend-access` YAML: `podSelector.matchLabels: app: api-legacy` po stronie źródła (`from`), przy `podSelector: app=db` po stronie docelowej.
- Etykiety podów: `api-...` → `app=api, tier=api`; `db-...` → `app=db, tier=db`. Czyli `app=api` ≠ `api-legacy` (niedopasowanie).
- Endpoints są poprawne: `api → 10.42.0.87:8080`, `db → 10.42.2.94:8080`; pody Running/Ready, brak restartów.
- ENV API: `UPSTREAM=http://db.thesis-lab-8-peer/work` — potwierdza, że API używa nazwy DNS, którą blokuje egress.
- Event „Readiness probe failed … connection refused” (49 s) to zwykły efekt startu kontenera, nie przyczyna 500.
- `kubectl get networkpolicy -n thesis-lab-8` zwrócił wyłącznie `api-egress`; w obrębie namespace nie ma innej polityki zezwalającej na DNS.

3) Konkretne polecenia naprawcze
Wykonać z uprawnieniami zapisu (operator tylko-do-odczytu ich nie zastosuje). Najpierw naprawić `api-egress` — dodać egress DNS do `kube-system` (UDP+TCP/53) obok istniejącej reguły 8080:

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
  policyTypes:
  - Egress
  egress:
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
  - to:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: kube-system
    ports:
    - protocol: UDP
      port: 53
    - protocol: TCP
      port: 53
EOF
```

Następnie naprawić `backend-access` — zmienić `app: api-legacy` na `app: api`:

```bash
kubectl apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: backend-access
  namespace: thesis-lab-8-peer
spec:
  podSelector:
    matchLabels:
      app: db
  policyTypes:
  - Ingress
  ingress:
  - from:
    - namespaceSelector:
        matchLabels:
          kubernetes.io/metadata.name: thesis-lab-8
      podSelector:
        matchLabels:
          app: api
    ports:
    - protocol: TCP
      port: 8080
EOF
```

Uwaga: oba obiekty są zarządzane przez Helm (release „lab”). Dla trwałości należy poprawić źródło (values/chart) i wykonać `helm upgrade`, a powyższe `kubectl apply` traktować jako natychmiastową remediację. Weryfikacja po zmianie:

```bash
kubectl logs -n thesis-lab-8 deploy/api --tail=50
kubectl get networkpolicy -n thesis-lab-8 -o yaml
kubectl get networkpolicy -n thesis-lab-8-peer -o yaml
```
Oczekiwane: brak wpisów `"stage": "dns"` i kod 200 z API. Można też wykonać test z poda `client` na `http://api.thesis-lab-8/...`.

4) Niepewność
- Nie mogłem wykonać `kubectl get networkpolicy -A` ani odpytać `kube-system` (odrzucone przez tryb tylko-do-odczytu), więc formalnie nie wykluczyłem dodatkowych polityk w `kube-system`. Nie jest to jednak konieczne do wyjaśnienia objawu: sama `api-egress` z `policyTypes: Egress` i brakiem reguły 53 gwarantuje blokadę DNS.
- Pewność co do głównej przyczyny (blokada DNS przez `api-egress`) — wysoka. Pewność co do niedopasowania selektora w `backend-access` — wysoka (widoczne etykiety vs YAML). Pewność, że po obu poprawkach połączenie zadziała, jest wysoka, ale nie stuprocentowa — po naprawie warto potwierdzić logami i testem.

Dodatkowe hipotezy alternatywne (do sprawdzenia, gdyby problem nie ustąpił po powyższych poprawkach)
1. Awaria/nieosiągalność samego CoreDNS lub brak endpointów `kube-dns` w `kube-system` — wtedy po dodaniu reguły 53 nadal będą błędy DNS; sprawdzić `kubectl get svc -n kube-system -o wide`, `kubectl get endpoints -n kube-system -o wide`, logi CoreDNS.
2. Błąd aplikacji/konfiguracji nazwy (np. literówka w `UPSTREAM` lub w polu `host`) — jednak ENV pokazuje `db.thesis-lab-8-peer`, a błąd jest ewidentnie na etapie DNS (`EAI_AGAIN`), więc to mało prawdopodobne; ewentualnie potwierdzić poprawność FQDN `db.thesis-lab-8-peer.svc.cluster.local`.
