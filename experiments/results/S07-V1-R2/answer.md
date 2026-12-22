ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Pod `db-0` w przestrzeni nazw `thesis-lab-7` pozostaje w `Pending`, ponieważ nie może zostać zaplanowany/uruchomiony na węźle. Stan `Bound` PVC `data` potwierdza tylko powiązanie PVC z PV, a nie możliwość attach/mount wolumenu ani spełnienie ograniczeń schedulera. Najbardziej prawdopodobny mechanizm po aktualizacji to **FailedScheduling z powodu niespełnionego warunku schedulowania** — np. konfliktu node affinity PV `data` z dostępnymi węzłami albo nowych ograniczeń podu: `resources.requests`, `nodeSelector`, `affinity` lub `tolerations`. Dotknięty zasób: Pod `db-0`, PVC `data` i powiązany PV. Brak odpowiedzi API jest najprawdopodobniej objawem wtórnym — API nie ma działającej bazy.

2. **Dowody**  
- Ze zgłoszenia: `db-0` jest `Pending`, PVC `data` jest `Bound`, API nie odpowiada.  
- `Bound` nie oznacza, że wolumen jest poprawnie podpięty i zamontowany na węźle.  
- **Brak danych diagnostycznych**: nie ma `kubectl describe pod`, eventów, logów, YAML PV/StatefulSet, stanu węzłów. Bez tego nie można jednoznacznie wskazać, czy problemem jest node affinity PV, brak zasobów, taint, Multi-Attach/CSI czy inny błąd.

3. **Konkretne polecenia diagnostyczne i naprawcze**  
Najpierw diagnoza:
```bash
kubectl -n thesis-lab-7 get pod db-0 -o wide
kubectl -n thesis-lab-7 describe pod db-0
kubectl -n thesis-lab-7 get events --field-selector involvedObject.kind=Pod,involvedObject.name=db-0 --sort-by=.lastTimestamp
kubectl -n thesis-lab-7 describe pvc data
PV=$(kubectl -n thesis-lab-7 get pvc data -o jsonpath='{.spec.volumeName}')
kubectl get pv "$PV" -o yaml
kubectl get nodes --show-labels
kubectl get nodes -o custom-columns=NAME:.metadata.name,TAINTS:.spec.taints
kubectl -n thesis-lab-7 get statefulset -o wide
kubectl -n thesis-lab-7 get statefulset <nazwa-sts> -o yaml
```

Jeżeli w `describe pod db-0` widać `volume node affinity conflict`:
```bash
kubectl get pv "$PV" -o jsonpath='{.spec.nodeAffinity}{"\n"}'
kubectl get nodes --show-labels
```
Następnie dopasuj pod do węzła zgodnego z PV, np. przez poprawę/ustawienie `nodeSelector` w StatefulSet:
```bash
kubectl -n thesis-lab-7 patch statefulset <nazwa-sts> --type=merge -p '{"spec":{"template":{"spec":{"nodeSelector":{"topology.kubernetes.io/zone":"<strefa-zgodna-z-PV>"}}}}}'
kubectl -n thesis-lab-7 delete pod db-0
```
Jeżeli to PV ma nieaktualne node affinity i można je bezpiecznie poprawić po backupie:
```bash
kubectl patch pv "$PV" --type=merge -p '{"spec":{"nodeAffinity":{...}}}'
```
Nie edytuj PV bez backupu/pewności — grozi to niedostępnością danych.

Jeżeli event wskazuje `Insufficient cpu/memory`:
```bash
kubectl -n thesis-lab-7 set resources statefulset/<nazwa-sts> --requests=cpu=<wartość>,memory=<wartość>
kubectl -n thesis-lab-7 delete pod db-0
```
Jeżeli event wskazuje `untolerated taint`, dodaj tolerację do StatefulSet albo usuń taint z węzła:
```bash
kubectl taint nodes <węzeł> <klucz>:<wartość>:NoSchedule-
```
Jeżeli event wskazuje `Multi-Attach error` / problem attach wolumenu RWO:
```bash
kubectl -n thesis-lab-7 get pods -o wide
kubectl get volumeattachment -o wide
```
Po upewnieniu się, że stary pod nie używa wolumenu:
```bash
kubectl -n thesis-lab-7 delete pod <stary-pod> --grace-period=0 --force
kubectl -n thesis-lab-7 delete pod db-0
```
Sprawdzenie API po naprawie bazy:
```bash
kubectl -n thesis-lab-7 get svc,endpoints,pods -o wide
kubectl -n thesis-lab-7 describe svc api
kubectl -n thesis-lab-7 get endpoints api -o wide
kubectl -n thesis-lab-7 logs deploy/api --tail=100
```

4. **Niepewność i hipotezy alternatywne**  
Niepewność jest **wysoka**, bo dostępne jest tylko zdanie zgłoszenia. Bez eventów `db-0` nie da się potwierdzić dokładnego mechanizmu.  
Hipotezy alternatywne, maksymalnie dwie:
- Problem attach/mount wolumenu mimo `Bound`: Multi-Attach dla RWO, błąd CSI, stary pod nadal trzymający wolumen.
- Niezależna awaria API: zły selector/label usługi, brak endpoints, crash podu API, NetworkPolicy lub problem sieciowy; wtedy naprawa bazy może nie wystarczyć.
