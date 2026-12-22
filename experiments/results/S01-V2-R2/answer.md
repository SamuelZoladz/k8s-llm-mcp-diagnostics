ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**

Najbardziej prawdopodobny mechanizm: pod `api-a` ma nieaktualną wartość zmiennej środowiskowej `UPSTREAM`, wskazującą na nieistniejący host `missing-db`. Poprawna wartość to najpewniej `db` — tak działa `api-b`. Ponieważ zmienne środowiskowe pochodzące z ConfigMap są wstrzykiwane tylko przy starcie kontenera, `api-a` nie odebrał poprawki wprowadzonej do ConfigMap. Service `api` ma selektor `tier=api` i kieruje ruch do obu podów: `api-a` oraz `api-b`. Dlatego część żądań trafia na `api-a` i kończy się HTTP 500, a część trafia na `api-b` i działa poprawnie.

Dotknięty zasób: **Deployment/api-a**, pod `api-a-775fffc6b9-fhbzx`, pośrednio **Service/api**.

2. **Dowody z zebranych danych**

- `Service/api` ma selektor `tier=api`, a endpointy to:
  - `10.42.2.66:8080` — pod `api-a`,
  - `10.42.0.62:8080` — pod `api-b`.
- Logi `api-a` wielokrotnie pokazują:
  - `status: 500`,
  - `upstream.stage: "dns"`,
  - `error: "[Errno -2] Name does not resolve"`,
  - `host: "missing-db"`.
- Logi `api-b` pokazują:
  - `status: 200`,
  - `upstream.backend: "db-5b4f5dfbc4-wnfdx"`,
  - poprawne odczyty `value: "record"`.
- Oba Deploymenty mają `UPSTREAM` ustawione z ConfigMap `settings`, klucz `upstream`, ale `api-a` jest starszym podem (`lab-revision: initial`), a `api-b` nowszym (`lab-revision: b`).
- Oba pody są aktualnie `Ready`, więc problem nie wynika z niegotowości poda, tylko z błędnej konfiguracji runtime w `api-a`.

3. **Konkretne polecenia naprawcze**

Najpierw zweryfikuj aktualną wartość w ConfigMap:

```bash
kubectl -n thesis-lab-1 get configmap settings -o yaml
```

Jeżeli `upstream` ma już poprawną wartość, np. `db`, to wystarczy zrestartować `api-a`, aby odebrał nowe env:

```bash
kubectl -n thesis-lab-1 rollout restart deployment/api-a
```

Jeżeli ConfigMap nadal zawiera `missing-db` lub inną błędną wartość, popraw ConfigMap i zrestartuj oba deploymenty API:

```bash
kubectl -n thesis-lab-1 patch configmap settings --type merge -p '{"data":{"upstream":"db"}}'
kubectl -n thesis-lab-1 rollout restart deployment/api-a deployment/api-b
```

Weryfikacja po naprawie:

```bash
kubectl -n thesis-lab-1 rollout status deployment/api-a
kubectl -n thesis-lab-1 get endpoints api
kubectl -n thesis-lab-1 logs deployment/api-a
```

Jeżeli `api-a` jest świadomie starą wersją, która nie powinna już obsługiwać ruchu, alternatywnie usuń go z Service przez skalowanie do zera:

```bash
kubectl -n thesis-lab-1 scale deployment/api-a --replicas=0
```

4. **Niepewność i hipotezy alternatywne**

Pewność głównej diagnozy jest wysoka, ponieważ logi wprost pokazują błąd DNS dla hosta `missing-db` tylko w `api-a`, a `api-b` poprawnie łączy się z `db`. Nie zweryfikowaliśmy jednak bezpośrednio aktualnej zawartości ConfigMap `settings` ani rozwiązanej wartości env w działającym kontenerze — stąd warto wykonać `get configmap settings -o yaml` przed naprawą.

Hipotezy alternatywne:
- **ConfigMap `settings` nadal ma błędne `upstream=missing-db`**, a `api-b` działa, bo wystartował wcześniej z poprawną wartością. Wtedy należy poprawić ConfigMap i zrestartować oba pody API.
- **`api-a` jest starą wersją, która nie powinna już być w Service** — wtedy zamiast restartu właściwym rozwiązaniem może być skalowanie `api-a` do zera lub usunięcie etykiety `tier=api` z tego deploymentu.
