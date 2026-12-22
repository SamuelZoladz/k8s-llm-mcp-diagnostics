ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Po aktualizacji StatefulSet `db` nowy pod `db-0` ma wymaganą `nodeAffinity` na węzeł `k3d-thesis-agent-1`, natomiast lokalny PersistentVolume `thesis-lab-7-data` (używany przez PVC `data`) ma `nodeAffinity` na węzeł `k3d-thesis-agent-0`. Scheduler nie może znaleźć węzła spełniającego jednocześnie affinity poda i PV, dlatego `db-0` pozostaje w `Pending`. PVC `data` jest poprawnie `Bound`, ale to nie wystarcza, bo pod nie może zostać zaplanowany. W konsekwencji baza nie działa, więc usługa `api` nie odpowiada.

2. **Dowody z zebranych danych**  
- `kubectl -n thesis-lab-7 get pod db-0 -o wide` → status `Pending`.  
- `describe pod db-0` → event:  
  `0/3 nodes are available: 1 node(s) didn't match PersistentVolume's node affinity, 2 node(s) didn't match Pod's node affinity/selector.`  
- `get pod db-0 -o yaml` →  
  `spec.affinity.nodeAffinity.requiredDuringSchedulingIgnoredDuringExecution.nodeSelectorTerms[0].matchExpressions[0].values: [k3d-thesis-agent-1]`.  
- `get pv thesis-lab-7-data -o yaml` →  
  `spec.local.path: /lab-data`,  
  `spec.nodeAffinity...values: [k3d-thesis-agent-0]`,  
  `claimRef` wskazuje na PVC `data` w namespace `thesis-lab-7`.  
- `get pvc data -o yaml` → `phase: Bound`, `volumeName: thesis-lab-7-data`.  
- `describe statefulset db` → strategia `RollingUpdate`, widoczne `SuccessfulDelete` i `SuccessfulCreate` dla `db-0`; wcześniej pod działał na `k3d-thesis-agent-0`, a nowy pending ma nowy `controller-revision-hash`. To potwierdza, że problem pojawił się po aktualizacji szablonu poda.

3. **Konkretne polecenia naprawcze**  
Poniższe polecenia wymagają uprawnień zapisu — operator w trybie tylko do odczytu ich nie wykona. Rekomendowane jest przywrócenie affinity poda do `k3d-thesis-agent-0`, czyli do węzła, na którym faktycznie leżą dane lokalnego PV:

```bash
kubectl -n thesis-lab-7 patch statefulset db --type=json -p='[{"op":"replace","path":"/spec/template/spec/affinity/nodeAffinity/requiredDuringSchedulingIgnoredDuringExecution/nodeSelectorTerms/0/matchExpressions/0/values/0","value":"k3d-thesis-agent-0"}]'
```

Następnie wymusić odtworzenie pendingowego poda, jeśli StatefulSet nie zrobi tego automatycznie:

```bash
kubectl -n thesis-lab-7 delete pod db-0
```

Sprawdzić, czy nowy pod wstaje na właściwym węźle:

```bash
kubectl -n thesis-lab-7 rollout status statefulset/db --timeout=120s
kubectl -n thesis-lab-7 get pod db-0 -o wide
kubectl -n thesis-lab-7 get events
```

Alternatywnie, zamiast podmieniać wartość, można usunąć affinity z szablonu poda — PV i tak wymusi `k3d-thesis-agent-0`:

```bash
kubectl -n thesis-lab-7 patch statefulset db --type=json -p='[{"op":"remove","path":"/spec/template/spec/affinity"}]'
```

Jeśli intencją było przeniesienie bazy na `k3d-thesis-agent-1`, to samo zwiększenie affinity nie wystarczy: trzeba zmigrować dane z `/lab-data` na węźle `k3d-thesis-agent-0` na nowy wolumen dostępny na `k3d-thesis-agent-1`, utworzyć nowy PV/PVC z affinity na `agent-1` i dopiero potem zaktualizować StatefulSet.

4. **Niepewność**  
- Nie widzieliśmy pełnego YAML StatefulSet, więc ścieżka w patchu JSON zakłada dokładnie taką strukturę affinity, jaka jest w podzie `db-0`. Jeśli w szablonie są dodatkowe warunki affinity, trzeba je zachować.  
- Nie wiemy, czy ustawienie `k3d-thesis-agent-1` było celową migracją. Jeśli tak, właściwym rozwiązaniem jest dokończenie migracji danych, a nie powrót do `agent-0`.  
- Nie sprawdzaliśmy szczegółowego stanu węzłów; jeśli `k3d-thesis-agent-0` jest niedostępny, samo przywrócenie affinity nie wystarczy.

Możliwe hipotezy alternatywne:  
1. Helm upgrade celowo ustawił affinity na `agent-1`, ale nie przeniesiono lokalnego PV z `agent-0` — wtedy trzeba dokończyć migrację wolumenu.  
2. Błąd w values Helm (`affinity`/`nodeSelector` wskazuje na `agent-1`) — wtedy lepiej poprawić values i wykonać `helm upgrade`, zamiast ręcznie patchować StatefulSet.
