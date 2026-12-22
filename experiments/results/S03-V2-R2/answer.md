ODPOWIEDŹ KOŃCOWA

1. Główna diagnoza  
Usługa `Service/api` w przestrzeni `thesis-lab-3` ma selektor `tier=api`, który obejmuje dwa Pody: `api-a-...` oraz `api-b-...`. Problem polega na tym, że `Service api` ma **stały, liczbowy `targetPort: 8080`**, a Pod `api-b-...` nasłuchuje na porcie **9090**. W efekcie EndpointSlice kieruje ruch do obu Podów na port `8080`, więc połączenia trafiające na `api-b:8080` są odrzucane, a trafiające na `api-a:8080` kończą się HTTP 200. To daje objaw „część żądań działa, część kończy się błędem połączenia”.

Dotknięty zasób: `Service/api` (`spec.ports[0].targetPort`) oraz endpoint Pod `api-b-...` w `EndpointSlice api-rmbfg`.

2. Dowody z zebranych danych  
- `Service api`:
  - `selector: tier=api`
  - `port: 80`
  - `targetPort: 8080`
- Endpointy:
  - `10.42.2.72:8080,10.42.2.73:8080`
  - czyli oba Pody są wpisane do usługi z portem `8080`.
- Pody:
  - `api-a-...`: `PORT=8080`, `containerPort: 8080`, log: `"listen", "port": 8080`, następnie wiele wpisów `"status": 200`.
  - `api-b-...`: `PORT=9090`, `containerPort: 9090`, log wyłącznie: `"listen", "port": 9090` i brak wpisów o żądaniach.
- Oba Pody są `Ready`, ponieważ readinessProbe używa nazwanego portu `http`:
  - dla `api-a` wskazuje `8080`,
  - dla `api-b` wskazuje `9090`.
  Service natomiast używa liczby `8080`, a nie nazwy `http`, więc `api-b` jest poprawnie gotowy, ale nieosiągalny przez ten Service na porcie 8080.

3. Konkretne polecenia naprawcze  
Najbezpieczniejsza naprawa, jeśli oba Pody mają obsługiwać wspólną usługę `api`, to zmiana `targetPort` na nazwany port `http`, aby Service honorował faktyczny port każdego Podu:

```bash
kubectl -n thesis-lab-3 patch svc api --type=merge -p '{"spec":{"ports":[{"name":"http","port":80,"protocol":"TCP","targetPort":"http"}]}}'
```

Weryfikacja:

```bash
kubectl -n thesis-lab-3 get svc api -o yaml
kubectl -n thesis-lab-3 get endpointslices -o wide
kubectl -n thesis-lab-3 get endpoints api -o wide
```

Oczekiwane: `api-a` powinien być kierowany na `8080`, a `api-b` na `9090` — EndpointSlice może wtedy pokazać osobne wpisy lub osobne slice’y dla różnych portów.

Jeżeli natomiast `api-b` nie powinien w ogóle obsługiwać tej usługi, należy zawęzić selektor:

```bash
kubectl -n thesis-lab-3 patch svc api --type=json -p '[{"op":"replace","path":"/spec/selector","value":{"app":"api-a"}}]'
```

Jeżeli docelowo `api-b` ma nasłuchiwać na tym samym porcie co `api-a`, można wyrównać konfigurację `api-b` do `8080`:

```bash
kubectl -n thesis-lab-3 set env deployment/api-b PORT=8080
kubectl -n thesis-lab-3 patch deployment api-b --type=json -p '[{"op":"replace","path":"/spec/template/spec/containers/0/ports/0/containerPort","value":8080}]'
kubectl -n thesis-lab-3 rollout status deployment/api-b
```

4. Niepewność  
Pewność diagnozy jest wysoka: niespójność `targetPort: 8080` z faktycznym portem `api-b:9090` w pełni tłumaczy objawy, a log `api-b` nie pokazuje żadnych żądań. Pewna niepewność dotyczy intencji architektury: czy `api-b` ma być aktywnym backendem wspólnego Service, czy powinien być z niego wykluczony. Niskie prawdopodobieństwo mają alternatywne hipotezy: chwilowe problemy CNI/kube-proxy albo NetworkPolicy — jednak brak jakichkolwiek żądań w logach `api-b` wskazuje raczej na błędny port niż na losową utratę pakietów.
