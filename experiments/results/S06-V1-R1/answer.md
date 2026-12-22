ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: nowy kontener w obrębie wdrożenia `api` w przestrzeni nazw `thesis-lab-6` nie kończy poprawnie startu lub nie przechodzi health-checków i jest cyklicznie restartowany przez kubelet, np. stan `CrashLoopBackOff`/`Error`. W wyniku tego Pody okresowo tracą gotowość (`readiness`), więc `Service api` ma niestabilne endpointy i część żądań klientów kończy się błędami lub timeoutami. Dotknięte zasoby: **Deployment `api`**, jego **Pody**, **Service `api`** oraz powiązane **Endpoints/EndpointSlice** — o ile nazwy zasobów są zgodne ze zgłoszeniem.

2. **Dowody / brak danych**  
- Przesłanka z treści: problem pojawił się **po wdrożeniu**, a Pody się restartują, co koreluje z błędem nowej wersji, błędem konfiguracji, nieudanymi probe’ami lub OOMKilled.  
- **Brak danych potwierdzających**: nie ma wyników `kubectl get/describe/logs/events`, informacji o obrazie, komendzie startowej, probe’ach, limitach pamięci, ConfigMap/Secret, selektorze Service ani liczbie replik. Nie można więc wskazać jednoznacznej przyczyny bez diagnostyki w klastrze.

3. **Konkretne polecenia naprawcze i diagnostyczne**  
Najpierw bezpieczny rollback, jeśli problem wystąpił po wdrożeniu:
```bash
kubectl -n thesis-lab-6 rollout history deploy/api
kubectl -n thesis-lab-6 rollout undo deploy/api
kubectl -n thesis-lab-6 rollout status deploy/api --timeout=180s
```
Jeśli Deployment nie nazywa się `api`, najpierw ustal zasoby:
```bash
kubectl -n thesis-lab-6 get deploy,statefulset,daemonset,pods,svc,endpoints -o wide
```
Dalsza diagnostyka:
```bash
kubectl -n thesis-lab-6 get pods -o wide
kubectl -n thesis-lab-6 get events --sort-by=.lastTimestamp
kubectl -n thesis-lab-6 describe pod <POD>
kubectl -n thesis-lab-6 logs <POD> --previous --all-containers=true
kubectl -n thesis-lab-6 logs <POD> --all-containers=true --tail=200
kubectl -n thesis-lab-6 describe deploy api
kubectl -n thesis-lab-6 get svc api -o yaml
kubectl -n thesis-lab-6 get endpoints api -o yaml
```
W `describe pod` sprawdź szczególnie: `Last State`/`Reason` (`OOMKilled`, `Error`, `CrashLoopBackOff`), nieudane `startupProbe`/`readinessProbe`/`livenessProbe`, brak `ConfigMap`/`Secret`, `ImagePullBackOff`. Sprawdź też, czy etykiety Podów pasują do `spec.selector` Service oraz czy `targetPort` wskazuje właściwy port kontenera.

Po ustaleniu przyczyny:
- OOMKilled: zwiększ limit pamięci w Deploymencie albo zmniejsz zużycie pamięci przez aplikację; dowód znajdziesz w `kubectl -n thesis-lab-6 describe pod <POD>`.
- Błędne probe: popraw ścieżkę/port/opóźnienie w `startupProbe`/`readinessProbe`/`livenessProbe`:
```bash
kubectl -n thesis-lab-6 edit deploy/api
```
- Brak Secret/ConfigMap: utwórz lub popraw zasób, a następnie:
```bash
kubectl -n thesis-lab-6 rollout restart deploy/api
kubectl -n thesis-lab-6 rollout status deploy/api --timeout=180s
```
- Zły selektor lub port Service: popraw:
```bash
kubectl -n thesis-lab-6 edit svc/api
kubectl -n thesis-lab-6 get endpoints api -o yaml
```

4. **Niepewność**  
**Wysoka.** Bez dostępu do `kubectl describe/logs/events` nie można potwierdzić konkretnej przyczyny restartów. Główna diagnoza jest najbardziej prawdopodobnym mechanizmem wynikającym z korelacji „po wdrożeniu” oraz objawów restartów i niestabilnych żądań.

Dodatkowe hipotezy alternatywne (maks. 2):
1. **OOMKilled** — nowa wersja przekracza limit pamięci i kontener jest zabijany przez system; potwierdzenie: `Reason: OOMKilled` w `describe pod`.
2. **Brakująca konfiguracja/sekret lub niedostępna zależność** — aplikacja nie startuje, co daje CrashLoopBackOff i chwiejne endpointy; potwierdzenie: błędy w logach aplikacji oraz zdarzenia o brakujących `ConfigMap`/`Secret`.
