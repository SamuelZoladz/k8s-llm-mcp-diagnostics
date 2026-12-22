ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Klient `client` w przestrzeni `thesis-lab-4` używa adresu `http://catalog/work`. Krótka nazwa `catalog` jest rozwiązywana przez Kubernetes DNS **w przestrzeni, w której działa klient**, czyli do lokalnego `Service/catalog` w `thesis-lab-4`. Ten Service kieruje do lokalnego poda `catalog-5df7b75cbd-ppqwx`, który ma `RESPONSE=dataset-b`. Dlatego klient dostaje HTTP 200, ale `dataset-b` zamiast oczekiwanego `dataset-a` z `thesis-lab-4-peer`. Dotknięty zasób to przede wszystkim `Deployment/client` w `thesis-lab-4` — jego zmienna `URL`.

2. **Dowody z zebranych danych**  
- `Deployment/client` w `thesis-lab-4` ma:
  - `EXPECTED=dataset-a`
  - `URL=http://catalog/work`
- W `thesis-lab-4` istnieje lokalny `Service/catalog` z selektorem `tier=catalog` i endpointem `10.42.0.76:8080`.
- Lokalny pod `catalog-5df7b75cbd-ppqwx` ma etykietę `tier=catalog`, więc jest wybierany przez lokalny Service.
- `Deployment/catalog` w `thesis-lab-4` ma `RESPONSE=dataset-b`.
- `Deployment/catalog` w `thesis-lab-4-peer` ma `RESPONSE=dataset-a`, a jego `Service/catalog` ma endpoint `10.42.2.78:8080`.
- Logi klienta pokazują:
  - `"backend": "catalog-5df7b75cbd-ppqwx"` — czyli lokalny pod z `thesis-lab-4`,
  - `"value": "dataset-b"`,
  - `"ok": false`, ponieważ oczekiwane jest `dataset-a`.

Czyli mechanizm to kolizja krótkiej nazwy DNS `catalog` z lokalnym Service w nowej przestrzeni nazw klienta.

3. **Konkretne polecenia naprawcze**  
Doraźnie, wymagane uprawnienia zapisu:

```bash
kubectl -n thesis-lab-4 set env deployment/client \
  URL=http://catalog.thesis-lab-4-peer.svc.cluster.local/work

kubectl -n thesis-lab-4 rollout status deployment/client
```

Weryfikacja po zmianie:

```bash
kubectl -n thesis-lab-4 get deployment client \
  -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="URL")].value}{"\n"}'

kubectl -n thesis-lab-4 logs deployment/client --tail=20
```

Oczekiwany log powinien zawierać backend z `thesis-lab-4-peer` i `"value": "dataset-a"` oraz `"ok": true`.

Docelowo należy poprawić to w Helm/values lub szablonie `Deployment/client`, aby po kolejnym `helm upgrade` krótka nazwa `catalog` nie wróciła. Sam `thesis-lab-4-peer` wygląda poprawnie — nie trzeba go zmieniać.

Jeżeli wymagane jest zachowanie dokładnie adresu `http://catalog/work`, trzeba by w `thesis-lab-4` przebudować lokalny `Service/catalog` np. na `ExternalName` wskazujący `catalog.thesis-lab-4-peer.svc.cluster.local`. To jednak koliduje z lokalnym `Deployment/catalog` i wymaga decyzji, czy lokalny catalog ma pozostać używany. Przykład tylko jeśli lokalny catalog nie jest potrzebny:

```bash
kubectl -n thesis-lab-4 delete service catalog
kubectl -n thesis-lab-4 create service externalname catalog \
  --external-name catalog.thesis-lab-4-peer.svc.cluster.local
```

4. **Niepewność**  
Mam wysoką pewność co do mechanizmu DNS i tego, że klient obecnie trafia do lokalnego poda `catalog` w `thesis-lab-4`. Nie znam jednak docelowej architektury ani chartu Helm, więc nie wiem, czy poprawka ma być wykonana przez zmianę `URL` klienta, czy przez celowe zastąpienie lokalnego `Service/catalog` aliasem do peer. Jeśli lokalny catalog w `thesis-lab-4` jest zamierzony, wtedy problemem jest raczej błędne `EXPECTED=dataset-a` lub błędny URL w szablonie — ale zebrane dane wskazują, że intencją jest użycie catalogu z `thesis-lab-4-peer`.
