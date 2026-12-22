ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza (konkretny mechanizm i dotknięty zasób)

W Deploymentcie `api-b` (namespace `thesis-lab-2`) readinessProbe wskazuje ścieżkę `/status`, której aplikacja w ogóle nie obsługuje — kod w ConfigMapie `lab-app` zwraca 404 dla każdej ścieżki poza `/healthz` i `/work`. W efekcie pod `api-b-5856cb9dbd-4nlqk` nigdy nie osiąga stanu Ready, nie trafia do `Endpoints` serwisu `api`, a ponieważ `Service api` ma ustawione `internalTrafficPolicy: Local`, klient `client-b` działający na tym samym węźle (`k3d-thesis-agent-1`) nie ma żadnego lokalnego backendu, do którego mógłby się połączyć. `client-a` na węźle `k3d-thesis-agent-0` korzysta z lokalnego, gotowego endpointu `api-a` i dlatego dostaje HTTP 200.

Dotknięte zasoby:
- `Deployment/api-b` — błędna ścieżka readinessProbe (`/status` zamiast `/healthz`).
- `Service/api` — `internalTrafficPolicy: Local` sprawia, że brak lokalnego endpointu na węźle `agent-1` powoduje odmowę/timout połączenia, zamiast przełączenia na `api-a` z innego węzła.

2. Dowody z zebranych danych

- `Service api`: `PORT(S) 80/TCP`, `SELECTOR tier=api`, `targetPort: http`, `internalTrafficPolicy: Local`.
- `Endpoints api`: tylko `10.42.0.69:8080`, czyli wyłącznie `api-a-6b897d6dfd-7nqnc`.
- `Pods`: `api-a-...` → `1/1 Running`; `api-b-...` → `0/1 Running` (not ready). `client-a` i `api-a` na `k3d-thesis-agent-0`; `client-b` i `api-b` na `k3d-thesis-agent-1`.
- `describe pod api-b-...`: `Readiness: http-get http://:http/status`, `Ready: False`, zdarzenia: `Readiness probe failed: ... statuscode: 404`.
- `describe pod api-a-...`: `Readiness: http-get http://:http/healthz`, `Ready: True` — potwierdza, że ścieżką health jest `/healthz`.
- Kod w `ConfigMap lab-app`: `if self.path == "/healthz": ... elif self.path != "/work": code = 404` — wyjaśnia, dlaczego `/status` zwraca 404, a `/healthz` działa.
- `Deployment api-b`: `readinessProbe.httpGet.path: /status` (błędne), `nodeSelector: kubernetes.io/hostname: k3d-thesis-agent-1` (zamierzone przypięcie węzła).
- Logi `client-a`: wszystkie próby `http://api/work` → `status: 200`, backend `api-a-...`.
- Logi `client-b`: `http://api/work` → `status: 0`, naprzemiennie `Connection refused` i `timed out` z `host: "api"` — brak lokalnego endpointu przy `internalTrafficPolicy: Local`.
- Brak `NetworkPolicy` w `thesis-lab-2` — ruch nie jest blokowany przez polityki sieciowe.

3. Konkretne polecenia naprawcze

Poprawa readinessProbe w `api-b` (najważniejsza zmiana, źródło problemu):

```bash
kubectl -n thesis-lab-2 patch deployment api-b --type=json -p='[{"op":"replace","path":"/spec/template/spec/containers/0/readinessProbe/httpGet/path","value":"/healthz"}]'
```

Alternatywnie przez edycję obiektu:

```bash
kubectl -n thesis-lab-2 edit deployment api-b
# zmienić spec.template.spec.containers[0].readinessProbe.httpGet.path: /status  ->  /healthz
```

Po tej zmianie `api-b` powinien przejść w `Ready`, dołączyć do `Endpoints api`, a `client-b` zacznie dostawać 200.

Opcjonalnie (decyzja architektoniczna): jeśli `Service api` ma być dostępny dla klientów niezależnie od tego, na którym węźle leży gotowy backend, rozważyć zmianę `internalTrafficPolicy` z `Local` na `Cluster`:

```bash
kubectl -n thesis-lab-2 patch svc api --type=merge -p='{"spec":{"internalTrafficPolicy":"Cluster"}}'
```

Uwaga: w Helm release `lab` trzeba też zmienić odpowiedni `values.yaml`/`templates` w chartcie, aby zmiana była trwała przy kolejnym `helm upgrade`. Warto też rozważyć dodanie Helmowego `helm lint`/`helm template` w CI z testem, że ścieżka readinessProbe istnieje w kodzie aplikacji.

Weryfikacja po naprawie (tylko do odczytu):

```bash
kubectl -n thesis-lab-2 get pods -o wide
kubectl -n thesis-lab-2 get endpoints api -o wide
kubectl -n thesis-lab-2 logs <nowy-pod-api-b> --tail=20
kubectl -n thesis-lab-2 logs <client-b-pod> --tail=20
```

4. Informacja o niepewności

- Wysoka pewność co do źródła problemu: kod aplikacji jednoznacznie zwraca 404 dla `/status`, a `api-a` z `/healthz` jest Ready — to nie podlega interpretacji.
- Wysoka pewność co do mechanizmu propagacji: `internalTrafficPolicy: Local` + brak lokalnego endpointu na `agent-1` wyjaśnia dokładnie `Connection refused`/`timed out` w logach `client-b`.
- Niepewność dotyczy intencji projektowej: nie wiem, czy `internalTrafficPolicy: Local` jest zamierzone (lab „lokalność”) czy przypadkowe. Jeśli zamierzone, wystarczy poprawić readinessProbe `api-b`; jeśli nie, należy dodatkowo zmienić `internalTrafficPolicy` na `Cluster` w chartcie Helm.
- Nie sprawdziłem Helmowego `values.yaml` ani `templates`, więc nie mam pewności, czy opisane zmiany implementować przez patch runtime, czy przez poprawki w chartcie. Rekomendacja: poprawić w chartcie i zrobić `helm upgrade`.

Hipotezy alternatywne (do dwóch):

- H1: Główną przyczyną było `internalTrafficPolicy: Local` w `Service api` (jeśliby uznać, że klient powinien móc trafić na dowolny węzeł). Wtedy nawet poprawa readiness `api-b` nie jest wymagana do działania `client-b`. Hipoteza słabsza, bo `api-b` jest `0/1` z powodu błędnej probe i to jest realny błąd konfiguracji niezależny od polityki ruchu.
- H2: Błędne przypięcie `nodeSelector: kubernetes.io/hostname=k3d-thesis-agent-1` w `api-b` — mało prawdopodobne; układ węzłów wskazuje, że jest to zamierzone (replika `api-b` na `agent-1`, `api-a` na `agent-0`). Gdyby jednak `api-b` miał działać na dowolnym węźle, usunięcie `nodeSelector` mogłoby zmienić rozkład, ale nie naprawia błędnej ścieżki readinessProbe.
