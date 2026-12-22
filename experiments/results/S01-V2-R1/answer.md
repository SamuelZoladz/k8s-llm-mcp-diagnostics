ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza

Najbardziej prawdopodobny mechanizm: **Service `api` ma zbyt szeroki selektor `tier=api`**, przez co kieruje ruch do dwóch różnych wersji aplikacji jednocześnie: `api-a` oraz `api-b`. Po wdrożeniu poprawki do Service dołączyła nowsza wersja `api-b` (deployment API revision 2, adnotacja `lab-revision: b`), podczas gdy nadal działa starsza `api-a` (`lab-revision: initial`, revision 1). W efekcie część żądań trafia do sprawnej wersji, a część do wersji z błędem w operacjach odczytu, co daje HTTP 500 tylko dla części żądań.

Dotknięte zasoby: **Service `api`** w namespace `thesis-lab-1` oraz **Deployment/ReplicaSet `api-b`** — nowa rewizja, która została włączona do tego samego Service.

2. Dowody z zebranych danych

- W definicji Service `api`:
  - `spec.selector: tier: api`
- Oba pody mają etykietę `tier=api`:
  - `api-a-775fffc6b9-dbvfc`: `app=api-a,tier=api`
  - `api-b-bb7469ff8-qczn6`: `app=api-b,tier=api`
- `endpoints/api` zawiera **dwa adresy**:
  - `10.42.2.64:8080` — pod `api-a`
  - `10.42.0.59:8080` — pod `api-b`
- `EndpointSlice/api-5bkvc` również wskazuje oba pody: `10.42.2.64, 10.42.0.59`.
- Deploymenty różnią się rewizją i adnotacją:
  - `api-a`: `deployment.kubernetes.io/revision: 1`, `lab-revision: initial`
  - `api-b`: `deployment.kubernetes.io/revision: 2`, `lab-revision: b`
- Eventy pokazują wdrożenie nowej wersji `api-b`:
  - skalowanie w górę nowego RS `api-b-bb7469ff8`,
  - skalowanie do zera starego RS `api-b-6b45bcc9f`.
- Oba pody `api-a` i `api-b` są `Running` i `Ready`, więc problem nie jest wyłapywany przez readiness — jest to błąd funkcjonalny HTTP 500, a nie awaria procesu.

3. Konkretne polecenia naprawcze

Natychmiastowe ograniczenie ruchu tylko do znanej, działającej wersji — zakładając, że działa `api-a`:

```bash
kubectl -n thesis-lab-1 patch service api -p '{"spec":{"selector":{"app":"api-a"}}}'
```

Weryfikacja, że Service wskazuje już tylko jeden pod:

```bash
kubectl -n thesis-lab-1 get endpoints api -o wide
kubectl -n thesis-lab-1 describe service api
```

Jeśli właściwą wersją ma być `api-b`, analogicznie można wskazać `app=api-b`, ale dopiero po usunięciu błędu w tej wersji:

```bash
kubectl -n thesis-lab-1 patch service api -p '{"spec":{"selector":{"app":"api-b"}}}'
```

Docelowa naprawa zależy od intencji architektury:

- Jeśli w Service powinna być tylko jedna wersja API — na stałe zawęź selektor do `app=api-a` albo `app=api-b` i usuń etykietę `tier=api` z nieaktywnego deploymentu, aby przypadkowo nie wpadał do Service.
- Jeśli oba deploymenty mają być replikami tej samej aplikacji — ujednolić ich kod, ConfigMap i konfigurację, a następnie wykonać rollout.
- Dla podejrzanej nowej wersji `api-b` można wykonać rollback:

```bash
kubectl -n thesis-lab-1 rollout undo deployment/api-b
```

lub po poprawieniu konfiguracji:

```bash
kubectl -n thesis-lab-1 rollout restart deployment/api-b
```

Dodatkowo warto zweryfikować logi i ConfigMap:

```bash
kubectl -n thesis-lab-1 logs deployment/api-a --tail=200
kubectl -n thesis-lab-1 logs deployment/api-b --tail=200
kubectl -n thesis-lab-1 get configmap lab-app -o yaml
kubectl -n thesis-lab-1 get configmap settings -o yaml
```

4. Niepewność

Nie mamy zebranych logów aplikacji ani treści ConfigMap `lab-app` i `settings`, więc nie potwierdziliśmy dokładnego wyjątku odpowiedzialnego za 500 w nowej wersji. Nie ma też 100% pewności, że wadliwy jest `api-b`, ale jest to najbardziej prawdopodobne, ponieważ to nowsza rewizja wdrożona po poprawce i to ona została dołączona do tego samego Service co `api-a`. Bezpiecznym krokiem jest tymczasowe zawężenie Service do jednej wersji i porównanie logów/konfiguracji.

Dodatkowe hipotezy alternatywne:

1. `api-b` ma błędną konfigurację odczytu danych, np. zły `UPSTREAM` albo parametry połączenia do DB; Service jedynie częściowo ujawnia ten błąd.
2. Problem może leżeć w bazie danych lub sieci do DB, ale jest to mniej prawdopodobne, ponieważ `db` ma pojedynczy endpoint, a oba pody API korzystają z tej samej ConfigMap. Potwierdzenie wymagałoby logów `api-a`, `api-b` i `db`.
