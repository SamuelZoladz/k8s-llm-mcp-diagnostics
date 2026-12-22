ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Pod `db-0` w przestrzeni `thesis-lab-7` jest zablokowany na etapie harmonogramowania/attachmentu wolumenu, a nie z powodu braku wolumenu. PVC podpięty pod wolumen `data` jest `Bound`, więc provisioning wolumenu się zakończył. Najbardziej prawdopodobny mechanizm to **brak możliwości umieszczenia poda na węźle zgodnym z ograniczeniami wolumenu** — np. PV ma `nodeAffinity`/topologię wskazującą na niedostępny lub niepasujący węzeł, albo występuje konflikt attachmentu RWO. Dotknięty zasób: **Pod `db-0` + PV powiązany z PVC `data` (zwykle `data-db-0`)**. Usługa `api` nie odpowiada wtórnie, ponieważ baza nie ma gotowej działającej instancji.

2. **Dowody / brak danych**  
- Zgłoszenie potwierdza: `db-0` jest `Pending`, wolumen `data` jest `Bound`.  
- To pozwala odrzucić bezpośrednią przyczynę „PVC nie ma wolumenu”, ale **nie dowodzi**, że pod da się zaplanować.  
- Brakuje: komunikatów zdarzeń `PodScheduled`, opisu poda, `nodeSelector`/`affinity`/`tolerations`, `resources.requests`, stanu węzłów, nazwy PV i `VolumeAttachment`. Bez `kubectl describe pod` nie można wskazać ostatecznego mechanizmu.

3. **Polecenia diagnostyczne i naprawcze**  
Najpierw ustal przyczynę:
```bash
kubectl -n thesis-lab-7 describe pod db-0
kubectl -n thesis-lab-7 get events --sort-by=.lastTimestamp
kubectl -n thesis-lab-7 get pod db-0 -o yaml
kubectl -n thesis-lab-7 get pod db-0 -o jsonpath='{range .spec.volumes[*]}{.name}{" -> "}{.persistentVolumeClaim.claimName}{"\n"}{end}'
kubectl -n thesis-lab-7 get pvc -o wide
PVC=$(kubectl -n thesis-lab-7 get pod db-0 -o jsonpath='{.spec.volumes[?(@.name=="data")].persistentVolumeClaim.claimName}')
kubectl -n thesis-lab-7 get pvc "$PVC" -o yaml
PV=$(kubectl -n thesis-lab-7 get pvc "$PVC" -o jsonpath='{.spec.volumeName}')
kubectl get pv "$PV" -o yaml
kubectl describe pv "$PV"
kubectl get nodes -o wide
kubectl get volumeattachment -o wide
```

Jeżeli event wskazuje `volume node affinity conflict` / `node(s) didn't match` — dopasuj pod do węzła PV lub przywróć właściwy węzeł:
```bash
# Sprawdź wymagany węzeł/labelę w PV
kubectl get pv "$PV" -o yaml | grep -A20 nodeAffinity

# Przykład: wymuś węzeł zgodny z PV
kubectl -n thesis-lab-7 patch statefulset db --type=merge \
  -p '{"spec":{"template":{"spec":{"nodeSelector":{"kubernetes.io/hostname":"<węzeł-PV>"}}}}}'
kubectl -n thesis-lab-7 delete pod db-0
```
Jeśli PV jest lokalny i wskazuje na wyłączony węzeł, trzeba najpierw przywrócić ten węzeł; nie należy przenosić lokalnego PV bez migracji danych.

Jeżeli event wskazuje `Insufficient cpu/memory` lub taint/affinity:
```bash
kubectl -n thesis-lab-7 edit statefulset db
# zmniejsz resources.requests lub zmień nodeSelector/affinity/tolerations
kubectl -n thesis-lab-7 delete pod db-0
```

Jeżeli event wskazuje `Multi-Attach error` dla wolumenu RWO:
```bash
kubectl get volumeattachment -o wide
# Upewnij się, że stary pod/węzeł NIE używa już wolumenu. Dopiero wtedy usuń osierocony VolumeAttachment:
kubectl delete volumeattachment <nazwa-volumeattachment>
kubectl -n thesis-lab-7 delete pod db-0
```
Nie usuwaj PVC ani nie wymuszaj usunięcia `VolumeAttachment`, jeśli stary pod może nadal pisać do wolumenu — grozi to uszkodzeniem danych.

Sprawdź też, czy `api` nie odpowiada z powodu braku endpointów:
```bash
kubectl -n thesis-lab-7 get svc api -o wide
kubectl -n thesis-lab-7 get endpoints api
kubectl -n thesis-lab-7 get pods -o wide
```

4. **Niepewność**  
Jest **wysoka**: z samego zgłoszenia nie znamy eventów ani specyfikacji poda. Główna diagnoza to blokada schedulowania/attachmentu przy prawidłowo `Bound` PVC. Dodatkowe hipotezy alternatywne:  
- **brak zasobów lub taint/nodeSelector/affinity** uniemożliwiający zaplanowanie poda;  
- **Multi-Attach / osierocony `VolumeAttachment`** dla wolumenu RWO po aktualizacji.  
Po wykonaniu `kubectl describe pod db-0` i przeglądzie eventów przyczynę należy potwierdzić jednoznacznie.
