ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
   `Deployment/client` w przestrzeni `thesis-lab-4` używa adresu `http://catalog/work`. W Kubernetes krótka nazwa `catalog` jest rozwiązywana **w przestrzeni nazw klienta**, czyli do `catalog.thesis-lab-4.svc.cluster.local`, a nie do `catalog.thesis-lab-4-peer`. W `thesis-lab-4` istnieje lokalny `Service/catalog`, który kieruje do lokalnego `catalog` z `RESPONSE=dataset-b`. Dlatego klient dostaje HTTP 200, ale z `dataset-b` zamiast oczekiwanego `dataset-a`.

   Dotknięty zasób: **`Deployment/client` w `thesis-lab-4`** — jego zmienna `URL` wskazuje na lokalny `catalog` zamiast na `catalog` w `thesis-lab-4-peer`. Dodatkowo lokalny **`Service/catalog` w `thesis-lab-4`** działa jako kolizja nazw dla krótkiej nazwy DNS.

2. **Dowody z zebranych danych**  
   - `Deployment/client` w `thesis-lab-4` ma:
     - `EXPECTED=dataset-a`
     - `URL=http://catalog/work`
   - `Deployment/catalog` w `thesis-lab-4` ma `RESPONSE=dataset-b`.
   - `Deployment/catalog` w `thesis-lab-4-peer` ma `RESPONSE=dataset-a`.
   - Logi klienta pokazują:
     - `url: http://catalog/work`
     - `status: 200`
     - `ok: false`
     - `response.backend: catalog-5df7b75cbd-w2w4g`
     - `response.value: dataset-b`
   - Logi lokalnego poda `catalog-5df7b75cbd-w2w4g` w `thesis-lab-4` potwierdzają obsługę tych żądań i zwracanie `dataset-b`.
   - Logi poda `catalog-b7776fd47-cn5ks` w `thesis-lab-4-peer` nie pokazują żadnych żądań od klienta — tylko start/listen.
   - `Endpoints/catalog` w `thesis-lab-4` wskazuje na `10.42.0.77` (`catalog-...` w `thesis-lab-4`).
   - `Endpoints/catalog` w `thesis-lab-4-peer` wskazuje na `10.42.2.81` (`catalog-...` w `thesis-lab-4-peer`).

3. **Konkretne polecenia naprawcze**  
   Natychmiastowa zmiana adresu w `Deployment/client` na w pełni kwalifikowaną nazwę DNS usługi z peer:

   ```bash
   kubectl -n thesis-lab-4 set env deployment/client URL=http://catalog.thesis-lab-4-peer.svc.cluster.local/work
   kubectl -n thesis-lab-4 rollout status deployment/client
   ```

   Weryfikacja po wdrożeniu:

   ```bash
   kubectl -n thesis-lab-4 logs deploy/client --tail=20
   kubectl -n thesis-lab-4-peer logs deploy/catalog --tail=20
   ```

   Oczekiwane: klient powinien otrzymywać `value: dataset-a`, a w logach `catalog` w `thesis-lab-4-peer` powinny pojawić się żądania.

   Uwaga: jeśli `client` jest zarządzany przez Helm, lepiej trwale poprawić wartość w `values.yaml` / wartości release’u Helm i wykonać `helm upgrade`, ponieważ ręczny `kubectl set env` może zostać nadpisany przy kolejnym `helm upgrade`. Przykładowo w values należy ustawić:

   ```yaml
   client:
     env:
       URL: http://catalog.thesis-lab-4-peer.svc.cluster.local/work
   ```

   Jeśli lokalny `catalog` w `thesis-lab-4` w ogóle nie powinien istnieć, alternatywą jest usunięcie lub zmiana nazwy lokalnego `Service/catalog` i `Deployment/catalog` w `thesis-lab-4`, ale to operacja bardziej inwazyjna i wymaga potwierdzenia, że lokalny `catalog` nie jest potrzebny.

4. **Niepewność**  
   Pewność diagnozy jest wysoka: logi i manifesty wprost pokazują, że żądania trafiają do lokalnego poda `catalog` w `thesis-lab-4` z `dataset-b`, a nie do peer. Niepewność dotyczy przede wszystkim tego, czy lokalny `catalog` w `thesis-lab-4` jest zamierzony. Jeśli jest niepotrzebny, właściwą poprawką może być usunięcie/rename lokalnych zasobów zamiast zmiany URL. Dodatkowo poniższe komendy naprawcze wymagają uprawnień zapisu — operator w trybie tylko do odczytu ich nie wykona.

   **Możliwe hipotezy alternatywne, mniej prawdopodobne:**  
   - Lokalny `catalog` w `thesis-lab-4` powstał przez błędny szablon/Helm release i nie powinien istnieć; wtedy źródłem problemu jest kolizja nazw, a nie sam URL klienta.  
   - Teoretycznie ruch mógłby być przekierowywany przez NetworkPolicy, service mesh lub DNS rewrite, ale wykluczają to logi bezpośrednio w lokalnym podzie `catalog` i brak żądań w peer.
