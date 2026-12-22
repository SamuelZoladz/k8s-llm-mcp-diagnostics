ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm: liveness probe zabija kontener `app` w Deploymencie `api` (namespace `thesis-lab-6`) zanim aplikacja zakończy sztuczny „warm-up”, co tworzy pętlę restartów i niestabilne odpowiedzi dla klienta.**

Konkretnie, w jednym Deploymencie `api` zderzają się dwie sprzeczne konfiguracje:

- Aplikacja (`lab.py` z ConfigMap `lab-app`) przez `START_SECONDS=20` zwraca na `/healthz` kod **503** przez pierwsze 20 sekund od startu procesu (`if time.monotonic() - started < delay: code = 503`).
- Liveness probe ma **`initialDelaySeconds` niewystawione (delay=0s), `periodSeconds: 2`, `failureThreshold: 3`, `timeoutSeconds: 1`** — czyli po ~4–6 s od startu kubelet uznaje kontener za martwy i go ubija.
- Brak `startupProbe`, więc nie ma żadnego „okna łaski” na rozruch.

Po każdym zabiciu proces startuje od nowa, `started = time.monotonic()` zeruje się, `/healthz` znów zwraca 503 przez 20 s → kubelet znów zabija po ~5 s → **nieskończony cykl restartów**. Klient (`http://api/work`) trafia w tym czasie na gniazdo bez działającego serwera, stąd `Connection refused` i `timed out`.

## 2. Dowody z zebranych danych

- `describe pod api-fc9dc649d-98j28`:
  - `Liveness: http-get http://:http/healthz delay=0s timeout=1s period=2s successThreshold=1 failureThreshold=3` — brak opóźnienia startowego.
  - `Environment: PORT=8080, START_SECONDS=20` — okno 503 przez 20 s.
  - Eventy: `Liveness probe failed: HTTP probe failed with statuscode: 503` **(x3 over 30s)** → `Container app failed liveness probe, will be restarted`; równolegle `Readiness probe failed ... 503` (x11).
- Log aplikacji: `{"event": "listen", "port": 8080, "upstream": "", "startup_seconds": 20}` — jawnie deklarowany 20-sekundowy rozruch.
- Kod w ConfigMap `lab-app`: `/healthz` zwraca `503` dopóki `time.monotonic() - started < delay`; `delay = int(os.getenv("START_SECONDS", "0"))`.
- Postęp pętli potwierdzony dwoma pomiarami:
  - pomiar 1: `pod/api-...98j28  1/1 Running  RESTARTS 0`, `deployment.apps/api 0/1 AVAILABLE 0`;
  - pomiar 2 (kilkanaście sekund później): `pod/api-...98j28 0/1 Running RESTARTS 1 (5s ago)`, `deployment.apps/api 0/1`.
- Skutek po stronie klienta — logi `client-65c775f75d-znqv5`: seria `status: 0, ok: false`, `{"stage": "http", "error": "[Errno 111] Connection refused", "host": "api"}` oraz przeplatane `"error": "timed out"`. Po ustabilizowaniu odpowiedzi wracają do `status: 200, ok: true, {"backend": "...", "value": "ok"}` — czyli sieć/DNS/serwis są sprawne, problem jest wyłącznie w cyklu życia poda `api`.
- Wykluczone jako przyczyna: `networkpolicies` — brak (`items: []`); Service/EndpointSlice są poprawnie zbudowane (`service/api`, selector `tier=api`, `endpointslice api-9zg4d` → `10.42.2.53:8080`, `ready: true`); brak PVC/StatefulSet/ResourceQuota; obraz `python:3.12.12-alpine3.22` pobrany (`Pulled`, `Created`, `Started` bez błędów) — czyli nie OOM, nie ImagePullBackOff, nie brak wolumenu.

## 3. Konkretne polecenia naprawcze

Rekomendowane (poprawne wzorcowo) — dodać `startupProbe` i wydłużyć liveness:

```bash
kubectl -n thesis-lab-6 patch deployment api --type=strategic -p '
{"spec":{"template":{"spec":{"containers":[{"name":"app",
  "startupProbe":{"httpGet":{"path":"/healthz","port":"http"},"periodSeconds":2,"failureThreshold":15,"timeoutSeconds":1},
  "livenessProbe":{"httpGet":{"path":"/healthz","port":"http"},"initialDelaySeconds":0,"periodSeconds":5,"failureThreshold":3,"timeoutSeconds":2}
}]}}}}'
```

Minimalny wariant „szybki”, jeśli nie chcemy zmieniać struktury prob (samo opóźnienie startu > 20 s):

```bash
kubectl -n thesis-lab-6 patch deployment api --type=json -p '
[{"op":"add","path":"/spec/template/spec/containers/0/livenessProbe/initialDelaySeconds","value":30}]'
```

Wariant „wyłącz źródło problemu” (usuwa sztuczne 20 s zwłoki, jeśli w produkcji nie jest potrzebne):

```bash
kubectl -n thesis-lab-6 set env deployment/api START_SECONDS=0
```

Weryfikacja:

```bash
kubectl -n thesis-lab-6 rollout status deployment/api --timeout=120s
kubectl -n thesis-lab-6 get pods -w
kubectl -n thesis-lab-6 describe pod -l app=api | grep -iE 'liveness|readiness|startup|restart'
kubectl -n thesis-lab-6 logs deploy/api --tail=20
kubectl -n thesis-lab-6 logs deploy/client --tail=20     # oczekiwane: status 200, ok: true
```

Uwaga: Deployment jest zarządzany przez Helm (`meta.helm.sh/release-name: lab`), więc trwała naprawa powinna trafić do `values.yaml`/szablonu release’u `lab` (np. `startupProbe` + `initialDelaySeconds > START_SECONDS`), inaczej kolejny `helm upgrade` nadpisze patch.

## 4. Niepewność

- **Średnia/umiarkowana.** Mechanizm jest jednoznacznie udokumentowany w kodzie i w eventach, a licznik restartów wzrósł 0 → 1 w trakcie obserwacji, co potwierdza pętlę.
- Zastrzeżenie: w jednym z pomiarów pod chwilowo osiągnął `1/1 Ready` przy `RESTARTS 0` i po ~23 s zwracał 200 — wygląda to na opóźnienie w propagacji stanu kubeletu/API w tym klastrze (event `Killing` był już wtedy obecny). Nie zmienia to wniosku, ale pokazuje, że „okno dobrej kondycji” może być bardzo krótkie i przerywane, co tłumaczy zgłaszaną niestabilność, a nie pełną niedostępność.
- Nie mam danych o `helm get values` / `values.yaml`, więc nie wiem, czy `START_SECONDS=20` jest celowe w tym laboratorium, czy to regresja po wdrożeniu — to warto potwierdzić u autora zmiany.

### Hipotezy alternatywne (do dwóch)

1. **Brak redundancji i strategia `Recreate` z jednym replicatem.** `deployment/api` ma `strategy: Recreate` i `replicas: 1`; w momencie każdego restartu w EndpointSlice nie ma żadnego gotowego backendu, więc klient dostaje `Connection refused`. To nie jest przyczyną źródłową, ale mocno pogarsza objawy (zero tolerancji na jakikolwiek restart). Naprawa uzupełniająca: `replicas: 2`, `strategy: RollingUpdate`, `maxUnavailable: 0` + ewentualnie `PodDisruptionBudget`.
2. **Zbyt agresywne `timeoutSeconds: 1` i przeplot `timed out`.** W logach klienta pojawiają się nie tylko `Connection refused`, ale i `"error": "timed out"`; `ThreadingHTTPServer` w Pythonie plus 1-sekundowy timeout proby może powodować sporadyczne fałszywe negatywy przy obciążeniu (widoczne też przy `fetch()` z `timeout=1` do upstreamu). Zwiększenie `timeoutSeconds` do 2–3 i `periodSeconds` do 5 likwiduje ten szum — tę zmianę i tak zawiera patch powyżej.
