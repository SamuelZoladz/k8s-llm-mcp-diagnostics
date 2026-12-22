ODPOWIEDŹ KOŃCOWA

1. **Główna diagnoza**  
Klient `client` w przestrzeni `thesis-lab-4` nadal używa krótkiej nazwy usługi `catalog` w adresie `http://catalog/work`. W Kubernetes krótka nazwa `catalog` rozwiązuje się najpierw w bieżącej przestrzeni nazw, czyli do `catalog.thesis-lab-4.svc.cluster.local`. Dlatego ruch trafia do lokalnego `Service/catalog` w `thesis-lab-4`, a nie do `Service/catalog` w `thesis-lab-4-peer`. Lokalny `catalog` zwraca `dataset-b`, podczas gdy oczekiwany `dataset-a` jest w `thesis-lab-4-peer`.

Dotknięty zasób: `Deployment/client` w `thesis-lab-4` — zmienna środowiskowa `URL`; pośrednio także lokalny `Deployment/catalog` w `thesis-lab-4`, który zwraca `dataset-b`.

2. **Dowody z zebranych danych**  
- `Deployment/client` w `thesis-lab-4` ma:
  - `EXPECTED=dataset-a`
  - `URL=http://catalog/work`
- Logi klienta pokazują:
  - `"url": "http://catalog/work", "status": 200, "ok": false`
  - `"backend": "catalog-5df7b75cbd-ns2rm", "value": "dataset-b"`
- Pod `catalog-5df7b75cbd-ns2rm` należy do `Deployment/catalog` w `thesis-lab-4`.
- `Deployment/catalog` w `thesis-lab-4` ma `RESPONSE=dataset-b`.
- `Deployment/catalog` w `thesis-lab-4-peer` ma `RESPONSE=dataset-a`.
- Logi `catalog` w `thesis-lab-4` pokazują obsługę żądań i zwracanie `dataset-b`.
- Logi `catalog` w `thesis-lab-4-peer` pokazują tylko start nasłuchiwania i brak żądań — ruch nie dociera do peer.
- W obu przestrzeniach istnieje `Service/catalog`, a endpointy lokalnego `Service/catalog` wskazują wyłącznie na lokalny pod `catalog-5df7b75cbd-ns2rm` (`10.42.2.77:8080`).

Czyli problemem nie jest brak łączności ani błąd HTTP — lokalna usługa działa poprawnie, tylko klient wybiera niewłaściwą usługę.

3. **Konkretne polecenia naprawcze**  
Do wykonania przez osobę/operatora z uprawnieniami zapisu, poza trybem tylko do odczytu:

```bash
kubectl -n thesis-lab-4 set env deployment/client \
  URL='http://catalog.thesis-lab-4-peer.svc.cluster.local/work'
```

Następnie sprawdzenie rolloutu i logów:

```bash
kubectl -n thesis-lab-4 rollout status deployment/client

kubectl -n thesis-lab-4 get pods -l app=client

kubectl -n thesis-lab-4 logs -l app=client --tail=20
```

Oczekiwany rezultat w logach: `"value": "dataset-a"` oraz `"ok": true`.

Jeżeli architektura wymaga, aby klient nadal używał krótkiej nazwy `http://catalog/work`, to alternatywnie trzeba by usunąć/zmienić lokalny `Service/catalog` w `thesis-lab-4` i zastąpić go usługą typu `ExternalName` wskazującą na `catalog.thesis-lab-4-peer.svc.cluster.local`. To jednak wymaga operacji modyfikujących i jest bardziej inwazyjne; podstawowa i najmniej ryzykowna poprawka to zmiana `URL` w `Deployment/client`.

4. **Niepewność**  
Dowody są spójne i wskazują jednoznacznie na rozwiązywanie krótkiej nazwy `catalog` do lokalnej przestrzeni nazw. Nie wykonaliśmy bezpośredniego testu DNS z wnętrza poda klienta, np. `nslookup catalog`, ponieważ operator miał dostęp tylko do `get`, `describe`, `logs`. Nie sprawdzono też ewentualnych `NetworkPolicy`, ale logi lokalnego `catalog` oraz brak ruchu w peer potwierdzają, że żądania trafiają do lokalnego backendu, a nie są blokowane.

Dodatkowe hipotezy alternatywne, mniej prawdopodobne:
- Klient został przeniesiony bez aktualizacji konfiguracji i nadal zakłada zachowanie sprzed przeniesienia, gdy `catalog` rozwiązywał się w innej przestrzeni.
- Lokalny `Deployment/catalog` w `thesis-lab-4` jest niechcianą kopią lub pozostałością po Helm release i powinien zostać usunięty/wyłączony, jeśli w założeniu klient ma korzystać wyłącznie z `thesis-lab-4-peer`.
