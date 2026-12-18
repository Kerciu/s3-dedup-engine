# Raport końcowy: prototyp wdrożenia w AWS i przebudowa pracy (2026-12-18)

Gałąź `thesis/aws-deployment` ma 27 commitów od `c0cdf69` i nie została wypchnięta ani scalona.

**W AWS nie utworzono żadnych zasobów.** Nie uruchomiono `cdk deploy`, `cdk bootstrap` ani `cdk destroy` i nie wykonano żadnego wywołania API AWS. Szablon CDK syntetyzowano wyłącznie w testach (offline). Ceny pobrano z publicznych plików Price List, które nie wymagają poświadczeń.

## Praca

- Liczba stron: 78 przed zmianami, 108 po nich (czysty build z HEAD: `latexmk` exit 0, 0 nierozwiązanych `\ref`/`\cite`).
- Nowe części:
  - podrozdział 2.4 (`sec:bezserwerowe`);
  - rozdział 5 „Architektura i wdrożenie w AWS” (`chap:aws`, `sec:aws-idempotencja`), rysunki 5.1–5.3 w TikZ;
  - Załącznik 3 „Wdrożenie w AWS” (`app:aws`).
- Przebudowane części:
  - rozdział 6 (dawny 5): nowy podrozdział `sec:wyniki-poc` i nowy model kosztów;
  - Wstęp, Streszczenie, Abstract, słowa kluczowe, Podsumowanie, wykaz skrótów, Załączniki 1–2.
- Pomiary w AWS nie istnieją. Praca mówi to wprost i podaje plan pomiarów (6.4.3).
- Usunięte etykiety:
  - w fazie skracania rozdziałów 2–4: 19 × `eq:*`, `fig:infogain-obszar`, `fig:roc`;
  - z rozdziału 6: `tab:finops-koszt-staly`.

  Usunięto też wszystkie odwołania do tych etykiet. Żaden klucz `\cite` nie zginął.
- Bibliografia: 48 nowych pozycji AWS (13 w Fazie 2, 34 w rozdz. 5, 1 dla linii REPORT). Każdy URL pochodzi z notatek w `docs/thesis-notes/research/` i odpowiedział kodem HTTP 200 w dniu 2026-12-18.
- Znaczniki `% TODO` w `tex/`: brak.
- `check_overlap.py`: 0 trafień w nowych tekstach. Zostało jedno 8-wyrazowe powtórzenie między rozdz. 6 a Podsumowaniem, w tekście sprzed tych zmian.

## Kod: nowe pliki
- `services/gateway/cmd/gateway-lambda/`, `internal/lambdafn/` (gateway-fn: etap binarny i zapisy końcowe), `internal/ingest/`, `internal/storage/{incoming,idempotency,lambda_clients}.go`, `internal/dedup/status.go`.
- `services/ai_worker/{lambda_handler,data_api,sql_decisions}.py`, `const/lambda_fn.py`, `Dockerfile.lambda` oraz ich testy.
- `deploy/`: CDK w Pythonie, 31 testów asercji i cdk-nag (AwsSolutions i Serverless, 0 niepotwierdzonych naruszeń).
- `scripts/aws_experiments/race_local.py` (lokalny eksperyment wyścigu) i `scripts/check_overlap.py`.

## Kod: zmiany w istniejącym kodzie (osobno)
- `cmd/gateway/main.go`: funkcje `loadImageRecord`, wypełnianie skrótów, indeksowanie i `retireReplaced` przeniesiono do `internal/ingest`. Ich testy przeniesiono z `main_test.go`.
- `go.mod`/`go.sum`: dodano aws-lambda-go i service/sqs oraz podniesiono rdzeń SDK do v1.51.1.
- `services/ai_worker/db.py`: wydzielono `decide()` i protokół `DecisionOps`. SQL i semantyka się nie zmieniły, a `_to_vector_literal` zostało aliasem.
- `services/ai_worker/imaging.py` i `main.py`: `DECODE_ERRORS` przeniesiono do `imaging.py`.
- `pyproject.toml`/`uv.lock`: boto3 doszło jako dodatek „lambda” i do grupy dev. Wersja torch się nie zmieniła i nie ma pakietów nvidia.
- `scripts/finops/`: nowe warianty indeksu (Aurora min 0 / 0,5 ACU, Aurora + RDS Proxy, S3 Vectors) oraz wywołania Lambda, SQS i Data API. Warianty local i rds_micro usunięto.
- `CLAUDE.md` i `README.md`: nowe ścieżki prototypu oraz `ingest.RetireReplaced`.
- Zachowanie bramy CLI się nie zmieniło. Regresja na LocalStack (16 plików) dała identyczne wyniki przed zmianami, po T1, po T3 i po wszystkich zmianach (`results/poc/localstack_regression/summary.json`).

## Wyniki testów (`results/poc/tests_2026-12-18_final.json`, commit fca2138)
- Go: 86 testów i 8 podtestów, w tym 23 w `internal/lambdafn`. `go vet` bez uwag.
- AI Worker: 223 testy, w tym test_db 28, lambda_handler 17 i data_api 25. ruff i mypy bez uwag.
- CDK: 31. FinOps: 48. race_local: 17.

## Wyniki eksperymentów (lokalnie, nie w AWS)
- **Wyścig decyzji** (200 par DISC2021, ziarno 7, 122 pary w progu 0,60):
  - z blokadą doradczą: 0 naruszeń;
  - bez blokady: 114 naruszeń na 122 pary (93,4%).

  Źródło: `results/poc/race_2026-12-18_01-42-25/summary.json`.
- **Model kosztów** (eu-central-1, scenariusz domyślny, 1000 GB):
  - zwrot dla Aurora min 0 ACU: 2,15 mies.;
  - zwrot dla S3 Vectors: 1,49 mies.;
  - warianty Aurora 0,5 ACU i RDS Proxy nie zwracają się.

  Czasy funkcji to dolna granica z pomiarów lokalnych; analiza wrażliwości obejmuje mnożniki ×2 i ×4.

## Decyzje podjęte bez autora (z uzasadnieniem i kosztem pomyłki)
1. Ścieżka wczytywania obrazu (sprawdzanie limitu pikseli) przeszła do `ingest.LoadImageRecord`, żeby się nie rozjechała. Koszt pomyłki: jedna przeniesiona funkcja.
2. Mapowanie statusów wystawiono w nowym pliku `internal/dedup/status.go`, bez edycji `similarity.go`.
3. Obiekty w `incoming/` wygasają po 15 dniach, a nie po 1: retencja SQS to 4 dni, a DLQ 14 dni. Koszt pomyłki: przechowywanie osieroconych obiektów do 15 dni.
4. Rysunek 5.2 narysowano samodzielnie w TikZ, bo pliku autora nie dostarczono. Ikony AWS pochodzą z pakietu npm aws-icons, a nie z oficjalnego pakietu AWS Architecture Icons; można je podmienić.
5. Termin „wdrożenie weryfikacyjne” zastąpiono terminem „prototyp wdrożenia (PoC)”, bo nic nie wdrożono.
6. Zlecenie przy T3 (po przeglądzie): zwalnianie roszczenia idempotencji przy błędzie i dzierżawa 300 s. Zduplikowane `measureReplaced` usunięto.
7. Trzy problemy opisano w 5.7 jako znane ograniczenia prototypu, bez zmian w kodzie:
   - wiadomości późniejszych etapów mogą przeżyć 15-dniowe wygasanie `incoming/`;
   - dzierżawa 300 s jest krótsza niż okno ponowień etapu semantycznego;
   - po łańcuchu zastąpień zapisy końcowe mogą przyjść w złej kolejności.

   Koszt pomyłki: autor może chcieć poprawek w kodzie, np. przedłużania dzierżawy lub warunkowego wycofywania.
8. Tryb B (skalowanie z liczbą workerów bramy 1–16) nigdy nie został uruchomiony. Jego opis i parametry usunięto z pracy zamiast puszczać pomiar w nocy. Koszt pomyłki: autor uruchamia tryb B i przywraca zdanie oraz wiersz tabeli z gita.
9. Rozdział 6 pisano równolegle z ponownym przeglądem FinOps. Przegląd nie zmienił żadnej liczby.
10. Funkcja gateway-fn straciła nieużywane uprawnienie `s3:GetObject` na `payloads/*`, a zapisy końcowe sprawdzają teraz prefiks `incoming/` w kluczu.

## Do zrobienia przez autora
- **Lokalne ścieżki w historii:** wcześniejsze commity tej gałęzi zawierają ścieżki `C:/Users/...`. HEAD jest już czysty. Przed wypchnięciem warto spłaszczyć historię. Starsze trafienia w `results/eval_meta/A/*/run_meta.json`, `LICENSE`, `prezentacja/` i `tune_threshold.ipynb` pochodzą sprzed tej gałęzi.
- **Pliki budowania LaTeX:** `WUT-Thesis/main.*` (w tym `main.pdf` po buildzie z HEAD) są zmienione i niezatwierdzone. Zostawiam to autorowi.
- **Kontrole wymagające konta AWS** (opisane w 5.7 i 6.4.3):
  - czy Data API przyjmuje wynik `void` z `pg_advisory_xact_lock`;
  - parsowanie `:vector::vector`;
  - czy transakcja Data API zostaje na jednym połączeniu;
  - zimny start, wznawianie Aurory i rzeczywiste koszty.
- **Drobne uwagi odłożone:** lista w ledgerze SDD, m.in. asercja regionu w testach CDK i test liczby wywołań w Go.
