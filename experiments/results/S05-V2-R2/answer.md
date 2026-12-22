ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**

Rollout `Deployment/api` w namespace `thesis-lab-5` jest zablokowany przez **ResourceQuota `workload-budget`**, która pozwala na maksymalnie **2 pody** w namespace. Stara wersja zajmuje oba miejsca, a strategia `RollingUpdate` ma `maxSurge: 1` i `maxUnavailable: 0`, więc do utworzenia nowego poda potrzebny jest chwilowo trzeci pod. Kubernetes odmawia jego utworzenia, dlatego nowy ReplicaSet `api-96fb6d76b` ma `0` utworzonych podów i rollout nie postępuje.

Dotknięte zasoby:
- `ResourceQuota/workload-budget` w `thesis-lab-5`,
- `Deployment/api`, revision 2,
- `ReplicaSet/api-96fb6d76b`.

Stara wersja nadal działa, ponieważ `Service/api` kieruje ruch do dwóch gotowych podów starego ReplicaSetu `api-8fc76f99`.

2. **Dowody**

- Deployment:
  - `2 desired | 0 updated | 2 total | 2 available`,
  - strategia: `maxUnavailable: 0`, `maxSurge: 1`,
  - warunek: `ReplicaFailure=True`, `reason=FailedCreate`,
  - komunikat:  
    `pods "api-96fb6d76b-cj57m" is forbidden: exceeded quota: workload-budget, requested: pods=1, used: pods=2, limited: pods=2`.

- Nowy ReplicaSet `api-96fb6d76b`:
  - `0 current / 1 desired`,
  - `Pods Status: 0 Running / 0 Waiting / 0 Succeeded / 0 Failed`,
  - powtarzające się eventy `FailedCreate` z powodu przekroczenia quoty `pods`.

- ResourceQuota:
  ```text
  Name:       workload-budget
  Resource    Used  Hard
  pods        2     2
  ```

- Stary ReplicaSet `api-8fc76f99` ma 2 gotowe pody, a `Endpoints/api` wskazuje na `10.42.0.79:8080` i `10.42.2.85:8080`, więc HTTP 200 pochodzi ze starej wersji.

To **nie jest** na obecnym etapie problem z obrazem, ConfigMapą ani readiness probe nowej wersji, ponieważ nowy pod w ogóle nie został utworzony.

3. **Konkretne polecenia naprawcze**

Poniższe polecenia wymagają uprawnień zapisu, więc wykraczają poza tryb tylko do odczytu operatora. Należy przekazać je osobie z odpowiednim dostępem.

**Wariant zalecany: zwiększyć limit podów w quoce przynajmniej do 3**

```bash
kubectl -n thesis-lab-5 patch resourcequota workload-budget --type merge -p '{"spec":{"hard":{"pods":"3"}}}'
```

Następnie sprawdzić, czy rollout ruszył:

```bash
kubectl -n thesis-lab-5 get resourcequota workload-budget
kubectl -n thesis-lab-5 get rs,pods -o wide
kubectl -n thesis-lab-5 get deploy api -o wide
```

Jeżeli zasób jest zarządzany przez Helm/GitOps, lepiej zmienić limit w chartcie/values dla release `lab` i wykonać `helm upgrade`, aby uniknąć driftu. Bezpośredni patch może zostać nadpisany przy kolejnym wdrożeniu Helm.

**Wariant alternatywny: nie zwiększać quoty, ale wyłączyć surge**

Można zmienić strategię Deploymentu tak, aby najpierw usunąć jeden stary pod, a potem utworzyć nowy:

```bash
kubectl -n thesis-lab-5 patch deployment api --type merge -p '{"spec":{"strategy":{"rollingUpdate":{"maxSurge":0,"maxUnavailable":1}}}}'
```

To pozwoli zmieścić się w limicie `pods: 2`, ale przejściowo zmniejszy liczbę dostępnych replik do jednej. Przy zasobie zarządzanym przez Helm również lepiej zmienić to w chartcie/values.

Po zmianie quoty lub strategii nie trzeba zwykle restartować Deploymentu — kontroler powinien ponowić utworzenie nowego poda. Jeśli po kilkudziesięciu sekundach nadal nie postępuje, można sprawdzić warunki Deploymentu i eventy.

4. **Niepewność i hipotezy alternatywne**

- Nie znamy chartu/values Helm ani sposobu zarządzania manifestami. Bezpośredni `kubectl patch` może zostać cofnięty przez Helm/GitOps.
- Nie widzieliśmy nowego poda, więc po ominięciu quoty nie można w 100% wykluczyć, że v2 nie przejdzie readiness probe. Jednak obecne dowody jednoznacznie wskazują, że pierwszym blokerem jest quota, a nie aplikacja.
- Alternatywna hipoteza na później: gdyby po podniesieniu quoty nowy pod powstał, ale pozostawał `NotReady`, trzeba sprawdzić, czy aplikacja v2 nasłuchuje na `8080` i czy ConfigMap `lab-app` zawiera poprawny `/app/lab.py`. Wcześniejsze krótkotrwałe błędy readiness dotyczyły jednak starych podów i ustały.
