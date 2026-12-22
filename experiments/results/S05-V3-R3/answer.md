ODPOWIEDŹ KOŃCOWA

## 1. Główna diagnoza

**Rollout `deployment/api` w `thesis-lab-5` jest zablokowany przez `ResourceQuota workload-budget` (hard `pods: 2`), która nie pozwala na utworzenie dodatkowego poda wymaganego przez strategię RollingUpdate.**

Mechanizm (klasyczny deadlock aktualizacji):
- Deployment `api` ma `replicas: 2`, strategię `RollingUpdate` z `maxSurge: 1` i `maxUnavailable: 0`.
- Taka kombinacja wymaga chwilowo **3 podów** (2 stare + 1 nowy), bo przy `maxUnavailable: 0` stary pod nie może zostać usunięty, zanim nowy nie będzie gotowy.
- Kwota zezwala na **2** pody, a już 2 są zajęte przez pody starego ReplicaSetu `api-8fc76f99` (v1).
- Kontroler Deployment utworzył nowy RS `api-96fb6d76b` (v2), ale nie może powołać ani jednego poda → `ReplicaFailure` / `FailedCreate` w pętli, RS v2 ma `replicas: 0`.
- Efekt: stara wersja v1 nadal w 100% obsługuje ruch (dlatego klient w `thesis-lab-5-peer` widzi HTTP 200 i `"value": "v1"`), a nowa nigdy nie startuje. Rollout nie postępuje; po `progressDeadlineSeconds: 600` dojdzie jeszcze warunek `ProgressDeadlineExceeded`.

## 2. Dowody z zebranych danych

Deployment `api` (status):
```
generation: 2, observedGeneration: 2, revision: "2"
strategy: RollingUpdate {maxSurge: 1, maxUnavailable: 0}, replicas: 2
conditions:
- Available=True (MinimumReplicasAvailable), Progressing=True (NewReplicaSetCreated)
- ReplicaFailure=True reason=FailedCreate
  message: 'pods "api-96fb6d76b-zxw8d" is forbidden: exceeded quota: workload-budget,
            requested: pods=1, used: pods=2, limited: pods=2'
replicas: 2, readyReplicas: 2, unavailableReplicas: 1
```

Quota:
```
name: workload-budget  hard.pods: "2"  status.used.pods: "2"
```

ReplicaSety:
- `api-8fc76f99` (rev 1, `RESPONSE=v1`) — `spec.replicas: 2`, `readyReplicas: 2`, `max-replicas: 3` (adnotacja potwierdza, że strategia chce do 3 podów).
- `api-96fb6d76b` (rev 2, `RESPONSE=v2`) — `spec.replicas: 1`, `replicas: 0`, `ReplicaFailure: exceeded quota`.

Zdarzenia (`get events -n thesis-lab-5`): wielokrotne, powtarzające się
`Warning FailedCreate replicaset/api-96fb6d76b  Error creating: pods "api-96fb6d76b-..." is forbidden: exceeded quota: workload-budget, requested: pods=1, used: pods=2, limited: pods=2`, obok `ScalingReplicaSet ... api-96fb6d76b from 0 to 1`.

Pody: tylko 2 pody, oba z RS `api-8fc76f99` (v1), `1/1 Running`, brak restartów:
```
pod/api-8fc76f99-nbhdd  1/1 Running  10.42.2.51
pod/api-8fc76f99-z588f  1/1 Running  10.42.0.47
```
Logi potwierdzają, że to v1 obsługuje ruch:
```
api-8fc76f99-nbhdd: {"event":"request","status":200,"backend":"api-8fc76f99-nbhdd","value":"v1"}
client-...: {"url":"http://api.thesis-lab-5/work","status":200,"ok":true,"response":{"backend":"api-8fc76f99-nbhdd","value":"v1"}}
```
Endpoints są poprawne (`api` → `10.42.0.47:8080,10.42.2.51:8080`), więc Service/sieć nie są przyczyną — problem jest wyłącznie w dopuszczalności utworzenia poda v2. ConfigMap `lab-app` istnieje i montuje się poprawnie (pody v1 wystartowały), więc to nie brak wolumenu.

Wniosek: nie jest to problem z obrazem, sondą readiness, DNS, NetworkPolicy ani z Service — pod v2 **nigdy nie powstał**, bo API server odrzucił `create pod` z powodu kwoty.

## 3. Polecenia naprawcze

Wariant A (zalecany, jeśli budżet 2 podów jest celowy — naprawa strategii aktualizacji, bez zmiany limitów):
```
kubectl -n thesis-lab-5 patch deployment api --type=merge \
  -p '{"spec":{"strategy":{"rollingUpdate":{"maxSurge":0,"maxUnavailable":1}}}}'
```
Wtedy sterownik najpierw usunie 1 stary pod (used spadnie do 1), a następnie utworzy poda v2 w ramach limitu 2. (Uwaga: chwilowo 1 z 2 replik niedostępna — przy `replicas: 2` to akceptowalne, ale warto to skoordynować.)

Wariant B (jeśli kwota jest nieaktualna/wystarcza budżet):
```
kubectl -n thesis-lab-5 patch resourcequota workload-budget --type=merge \
  -p '{"spec":{"hard":{"pods":"3"}}}'
```
Wtedy obecna strategia `maxSurge:1/maxUnavailable:0` (zero przestoju) zadziała bez zmian.

Weryfikacja i sprzątanie:
```
kubectl -n thesis-lab-5 rollout status deployment/api
kubectl -n thesis-lab-5 get rs,pods -o wide
kubectl -n thesis-lab-5 describe quota workload-budget
```
Wycofanie, jeśli świadomie rezygnujecie z v2:
```
kubectl -n thesis-lab-5 rollout undo deployment/api
```
Uwaga: zasób jest zarządzany przez Helm (`meta.helm.sh/release-name: lab`), więc trwałe rozwiązanie to zmiana w values/helmfile (strategia `maxSurge/maxUnavailable` albo `pods` w kwocie) i `helm upgrade`, a patch traktować jako naprawę doraźną (Helm może go nadpisać).

## 4. Niepewność

- Nie wiem, czy `pods: 2` w `workload-budget` to świadomy budżet, czy wartość pozostawiona „na sztywno” z czasu, gdy replicas=2. To decyduje, który wariant naprawy jest właściwy (A czy B) — z danych klastra tego nie rozstrzygnę.
- `progressDeadlineSeconds: 600` jeszcze nie minął, więc formalny warunek `ProgressDeadlineExceeded` jeszcze się nie pojawił; zakładam, że pojawi się po 10 minutach, jeśli nikt nie zmieni konfiguracji — nie obserwowałem tego stanu bezpośrednio.
- Nie widzę wartości Helm release (`helm get values` niedostępne przez to narzędzie), więc nie potwierdzę, czy patch zostanie później nadpisany.

**Hipotezy alternatywne (mniej prawdopodobne, w świetle danych):**
1. *LimitRange / inne kwoty blokujące pody v2* — nieobecne w danych; komunikat jednoznacznie wskazuje `ResourceQuota workload-budget`, więc to praktycznie wykluczone.
2. *Nowa wersja i tak by nie wstała (np. błąd w `lab.py`/probe) i rollout zawisłby na `maxUnavailable:0` po przekroczeniu kwoty* — nie da się tego ocenić, bo pod v2 nigdy nie powstał; po podniesieniu kwoty lub zmianie strategii trzeba sprawdzić `readinessProbe /healthz` i logi nowego poda.
