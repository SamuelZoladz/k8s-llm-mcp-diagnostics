ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Mechanizm: pętla restartów kontenera `app` w Deploymencie `api` w ns `thesis-lab-6` spowodowana zbyt agresywną sondą liveness przy świadomym, 20-sekundowym „okresie startowym” aplikacji — brak `startupProbe` (i zerowy `initialDelaySeconds`).**

Aplikacja (`/app/lab.py` z ConfigMap `lab-app`) przez pierwsze `START_SECONDS=20` sekund odpowiada na `/healthz` kodem **503** (symulacja wolnego startu), a dopiero potem 200. W tej samej chwili kubelet sonduje `/healthz`:
- `livenessProbe`: `initialDelaySeconds=0`, `periodSeconds=2`, `timeoutSeconds=1`, `failureThreshold=3` → budżet ~6 s,
- `readinessProbe`: identyczne parametry → budżet ~6 s.

6 s < 20 s, więc kubelet **zabija kontener (SIGKILL, exit 137)** zanim aplikacja zdąży kiedykolwiek zwrócić 200; po restarcie licznik startu zeruje się i cykl się powtarza. Skutek wtórny: pod prawie nigdy nie jest `Ready`, więc Service `api` (ClusterIP 10.43.133.68, `targetPort: http`=8080) ma puste endpoints/adresy niegotowe → klient (`http://api/work`) dostaje `connection refused`/timeouts. To wyjaśnia oba objawy: restarty i niestabilne żądania.

## 2. Dowody z zebranych danych

- Deployment `api`: env `START_SECONDS=20`, `PORT=8080`; **brak `startupProbe`**, `livenessProbe` i `readinessProbe` bez `initialDelaySeconds`, `periodSeconds=2`, `failureThreshold=3` (potwierdzone też w opisie poda: `delay=0s ... period=2s failureThreshold=3`).
- Kod w ConfigMap `lab-app`: `if time.monotonic() - started < delay: code = 503` dla `/healthz` — 503 jest celowym stanem startowym, nie błędem zależności (brak `UPSTREAM` i `SQLITE_PATH` w `api`).
- Log API: tylko jedna linia `{"event":"listen","port":8080,"upstream":"","startup_seconds":20}` → usługa wstaje, potem jest ubijana.
- `describe pod api-fc9dc649d-ldj5c`:
  - `Last State: Terminated, Reason: Error, Exit Code: 137` (SIGKILL), `Restart Count: 1`,
  - `Liveness probe failed: HTTP probe failed with statuscode: 503`, `Normal Killing: Container app failed liveness probe, will be restarted` (**x2 over 45s** — czyli pętla trwa),
  - `Readiness probe failed ... 503` (x18), `Ready: False`, `ContainersReady: False`.
- Deployment `api` status: `Available=False / MinimumReplicasUnavailable`, `unavailableReplicas: 1`.
- Wcześniej: `get endpoints` → `api <none>`; później (po chwilowym przejściu do Ready) EndpointSlice `api-5mtl4` → `10.42.0.50:8080` (selektor `tier=api` i `targetPort` są **poprawne** — sieć nie jest przyczyną).
- Log klienta: seria `"status": 0, "error": "[Errno 111] Connection refused"` i `"timed out"` przeplatająca się z `"status": 200, "ok": true, {"backend":"api-fc9dc649d-ldj5c","value":"ok"}` — niestabilność znika dokładnie wtedy, gdy API jest gotowe, i wraca przy restarcie.
- Wykluczone: brak NetworkPolicies, brak ResourceQuota w ns, obrazy obecne na węzłach (brak problemów z pull), klient 1/1 Ready.

## 3. Polecenia naprawcze

Najlepsze rozwiązanie: dodać `startupProbe` (chroni wolny start) i złagodzić liveness:

```bash
kubectl -n thesis-lab-6 patch deployment api --type=strategic -p '{
 "spec":{"template":{"spec":{"containers":[{"name":"app",
  "startupProbe":{"httpGet":{"path":"/healthz","port":"http","scheme":"HTTP"},"periodSeconds":2,"timeoutSeconds":1,"failureThreshold":20},
  "livenessProbe":{"httpGet":{"path":"/healthz","port":"http","scheme":"HTTP"},"initialDelaySeconds":0,"periodSeconds":10,"timeoutSeconds":2,"failureThreshold":3},
  "readinessProbe":{"httpGet":{"path":"/healthz","port":"http","scheme":"HTTP"},"periodSeconds":2,"timeoutSeconds":1,"failureThreshold":3}
 }]}}}}'
```

(min. `failureThreshold*periodSeconds` = 40 s > 20 s startu; po sukcesie startupProbe liveness przejmuje kontrolę.)

Alternatywa prosta (gdy 20 s to sztuczne opóźnienie): skrócić okno startowe aplikacji:

```bash
kubectl -n thesis-lab-6 set env deployment/api START_SECONDS=2
```

lub dać liveness/readiness `initialDelaySeconds` ≥ 25 zamiast startupProbe. Jeśli wdrożenie idzie z Helma (annotacja `meta.helm.sh/release-name: lab`), te same zmiany należy wpisać w `values.yaml`/szablonie release'u `lab`, inaczej `helm upgrade` nadpisze patch.

Weryfikacja:

```bash
kubectl -n thesis-lab-6 rollout status deployment/api --timeout=120s
kubectl -n thesis-lab-6 get pods -w
kubectl -n thesis-lab-6 get endpointslices
kubectl -n thesis-lab-6 logs deploy/client --tail=5
```

## 4. Niepewność

- Nie mam dostępu do źródła wdrożenia (chart `lab`), więc nie wiem, czy `START_SECONDS=20` jest wymaganym, realnym czasem inicjalizacji (np. migracje), czy artefaktem konfiguracji; od tego zależy wybór między `startupProbe` (bezpieczniejszy) a skróceniem `START_SECONDS`.
- W zebranych eventach widać drobną niespójność czasową (kill po ~35 s od startu, mimo 20 s okna startowego i budżetu liveness 6 s) — symulowane znaczniki czasu; sam mechanizm (503 na `/healthz` przy `liveness` bez `startupProbe`, exit 137, `Killing x2`, `Restart Count` rosnący) jest jednak jednoznaczny. Nie mogłem też potwierdzić historii restartów starszych kontenerów (`logs --previous` odrzucone: kontener poprzedni już usunięty).

Hipotezy alternatywne (mniej prawdopodobne, w dużej części odrzucone):
1. **Brak `resources` (QoS BestEffort) i brak limitów na węźle `k3d-thesis-agent-0`** — przy obciążeniu węzła start Pythona mógłby się wydłużać i przekraczać budżet sond; to czynnik zaostrzający, nie główna przyczyna, i nie tłumaczy 503 z licznika `START_SECONDS`.
2. **Zbyt krótki timeout po stronie klienta** (`http.client.HTTPConnection(..., timeout=1)` w `lab.py`) — generuje pojedyncze `"timed out"` w logach klienta; po naprawie sond może powodować sporadyczne fałszywe błędy, ale nie powoduje restartów API. Osobno odrzucone: niedopasowanie selektora/targetPort usługi (EndpointSlice poprawnie wskazuje 10.42.0.50:8080) oraz NetworkPolicy/resource quota (brak w ns).
