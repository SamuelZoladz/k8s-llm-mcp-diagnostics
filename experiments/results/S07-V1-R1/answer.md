ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Najbardziej prawdopodobny mechanizm: **Pod `thesis-lab-7/db-0` pozostaje `Pending`, bo wolumen `data` nie może zostać podłączony/zamontowany do węzła mimo statusu PVC `Bound`** — typowo po aktualizacji jest to **osierocona `VolumeAttachment` / konflikt Multi-Attach do starego węzła** lub niezgodność `nodeAffinity` PV z aktualnie dostępnym węzłem. Dotknięte zasoby: **Pod `db-0`, PVC `data` (często faktycznie `data-db-0`) i powiązany PV**. Usługa `api` prawdopodobnie nie odpowiada, ponieważ baza `db-0` nie wstała.

2. **Dowody / brak danych**  
Dowody z zgłoszenia: Pod `db-0` jest `Pending` po aktualizacji, a PVC/wolumen `data` jest `Bound`. To wyklucza prosty brak przypisania właśnie tego PVC, ale **nie dowodzi**, że PV da się podłączyć do węzła.  
Brakuje danych, które rozstrzygają przyczynę: brak zdarzeń z `kubectl describe pod db-0`, brak informacji o `nodeAffinity` PV, brak listy `VolumeAttachment`, brak komunikatów schedulera (`Multi-Attach`, `volume node affinity conflict`, `Insufficient cpu/memory`, taints), brak logów API. Bez nich diagnoza jest najbardziej prawdopodobna, ale nie potwierdzona.

3. **Konkretne polecenia naprawcze**  
Najpierw zdiagnozuj bez zmian:
```bash
kubectl -n thesis-lab-7 describe pod db-0
kubectl -n thesis-lab-7 get events --sort-by=.lastTimestamp
kubectl -n thesis-lab-7 get pvc
kubectl -n thesis-lab-7 describe pvc data-db-0   # użyj faktycznej nazwy: data lub data-db-0
PV=$(kubectl -n thesis-lab-7 get pvc data-db-0 -o jsonpath='{.spec.volumeName}')
kubectl get pv "$PV" -o yaml
kubectl get volumeattachment -o wide
kubectl get nodes -o wide
```

Jeżeli w zdarzeniach jest `Multi-Attach error` / wolumen jest przypięty do starego węzła:
```bash
kubectl -n thesis-lab-7 get pod -o wide
kubectl -n thesis-lab-7 delete pod db-0
# poczekaj, aż stary pod zniknie; sprawdź VolumeAttachment dla PV:
kubectl get volumeattachment | grep "$PV"
# dopiero po potwierdzeniu, że stary pod nie istnieje, a wolumen nie jest używany:
kubectl delete volumeattachment <nazwa-volumeattachment>
```
Po skasowaniu osieroconej `VolumeAttachment` StatefulSet powinien odtworzyć `db-0` i podłączyć wolumen.

Jeżeli w zdarzeniach jest `volume node affinity conflict`:
```bash
kubectl get pv "$PV" -o jsonpath='{.spec.nodeAffinity}{"\n"}'
kubectl get nodes -o wide
# przywróć węzeł/zonę zgodną z PV albo skieruj Pod na węzeł zgodny z PV:
kubectl -n thesis-lab-7 patch statefulset db --type=merge -p '{"spec":{"template":{"spec":{"nodeSelector":{"kubernetes.io/hostname":"<węzeł-zgodny-z-PV>"}}}}}'
kubectl -n thesis-lab-7 delete pod db-0
```

Weryfikacja po naprawie:
```bash
kubectl -n thesis-lab-7 rollout status statefulset/db
kubectl -n thesis-lab-7 get pod db-0 -o wide
kubectl -n thesis-lab-7 logs db-0 --tail=100
kubectl -n thesis-lab-7 get endpoints api
kubectl -n thesis-lab-7 logs deploy/api --tail=100   # jeśli API jest Deploymentem
```

4. **Niepewność**  
Nie można jednoznacznie potwierdzić Multi-Attach bez `kubectl describe pod db-0` i `kubectl get volumeattachment`. **Nie usuwaj `VolumeAttachment` bez upewnienia się, że stary pod zakończył pracę i nikt nie zapisuje do wolumenu** — grozi to utratą spójności danych. Jeśli `db-0` wstanie, a `api` nadal nie odpowiada, to awaria API może być niezależna.

**Hipotezy alternatywne:**  
1. Konflikt `nodeAffinity` PV z dostępnymi węzłami — PVC `Bound`, ale scheduler nie ma węzła zgodnego z PV.  
2. Inne ograniczenie schedulera lub niezależna awaria API: brak CPU/RAM, taint/affinity, inny niezboundowany PVC albo zły Service/endpoints API.
