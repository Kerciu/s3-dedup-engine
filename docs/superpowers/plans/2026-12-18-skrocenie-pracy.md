# Skrócenie pracy inżynierskiej do 74–76 stron — plan

> Plan autora pracy (wiadomość z 2026-12-18), zapisany bez zmian treści. Wykonanie: superpowers:executing-plans z przystankiem po każdym kroku, superpowers:verification-before-completion przed ogłoszeniem wyniku. Gałąź `thesis/skrocenie`, commit po każdym kroku.

**Goal:** skrócić WUT-Thesis (rozdziały w WUT-Thesis/tex/) ze 108 do najwyżej 80 stron PDF, cel 74–76. Wyłącznie redakcja: bez nowych treści, bez zmian kodu, bez AWS.

**Spec:** ten plik (wiadomość autora jest specyfikacją).

## Global Constraints

- Autor: mocny w AWS i architekturze, słabszy w matematyce SI, specjalność Sztuczna Inteligencja. Część SI skracać z detali i powtórzeń, nie z argumentów. Część AWS z powtórzeń i alternatyw, nie z decyzji projektowych.
- Nie skracać: tabela porównania deskryptorów i uzasadnienie wyboru SSCD (4.1); rysunek stożków progów i nieprzechodniość (4.2.1); rysunek HNSW (4.2.3); wzór InfoGain z tabelą składników; rysunek logiki decyzyjnej z tabelą mapowania statusów; wzory kosinusa i TPR/FPR; wyniki strojenia progu (6.2) z porównaniem SSCD z pHash/dHash; rysunek architektury AWS (5.1); tabela eksperymentu wyścigu.
- Liczby: nie zmieniać żadnej liczby ani wniosku. Usuwając tabelę/rysunek, z którego tekst bierze liczbę, liczba zostaje w tekście w jednym zdaniu.
- Etykiety: usuwając rysunek/tabelę/podrozdział, usunąć każde \ref do niego. Pozostałych etykiet nie zmieniać. Klucze bibliografii sprzed gałęzi thesis/aws-deployment bez zmian. Klucze AWS dodane na tej gałęzi wolno scalać (krok 1).
- Nie zmieniać szablonu ani preambuły. Każdy zmieniony plik .tex oddać w całości.
- Styl: formy bezosobowe; zdania różnej długości; bez „kluczowy”, „kompleksowy”, „w kontekście”, „Warto zauważyć”, „Co więcej”, „W rezultacie”, „Podsumowując”; bez meta-komentarzy; podrozdział kończy się faktem. Skracać przez łączenie zdań i usuwanie powtórzeń, nie stylem telegraficznym.
- Spójność: tekst czyta się ciągle, bez urwanych odwołań („jak pokazano wyżej”) do usuniętej treści. Nazwy, flagi i statusy bez zmian.
- Pomiar po każdym kroku: kompilacja, liczba stron PDF i strony każdego rozdziału z main.toc.

## Stan wyjściowy (commit 034114e)

| Część | Strony | Cel |
|---|---|---|
| Tytułowa, streszczenia, spis | 1–8 | bez zmian |
| 1. Wstęp | 9–11 (3) | 2,5 |
| 2. Przegląd technologii | 12–20 (9) | 7 |
| 3. Środowisko referencyjne | 21–30 (10) | 8 |
| 4. Moduł SI | 31–43 (13) | 10 |
| 5. AWS | 44–58 (15) | 10 |
| 6. Ewaluacja | 59–78 (20) | 11 |
| 7. Podsumowanie | 79–82 (4) | 2,5 |
| Bibliografia | 83–94 (12) | 7 |
| Wykaz symboli i skrótów | 95–97 (3) | 2 |
| Spisy rysunków i tabel | 98–100 | ok. 2 |
| Załączniki | 100–108 (8) | 4 |

## Kroki (w tej kolejności)

### Task 1: Bibliografia z 12 do ok. 7 stron
- Scalić 87 pozycji AWS do ok. 20–25: jedna pozycja na przewodnik usługi i jedna na cennik usługi (Lambda DG, SQS DG, S3 UG, Aurora UG, RDS Data API, S3 Vectors, DynamoDB DG, CloudWatch, IAM, Secrets Manager, Well-Architected Serverless Lens…).
- Miejsce wskazywać w odwołaniu: `\cite[sekcja „Event notification types”]{aws_s3_guide}`.
- Blogi AWS, What's New, Builder Center zostają osobno tylko jako jedyne źródło faktu (np. antywzorzec Lambda→Lambda, data GA S3 Vectors); w pozostałych przypadkach zastąpić dokumentacją.
- Usunąć z .bib pozycje niecytowane (ok. 12), o ile nie pochodzą sprzed gałęzi thesis/aws-deployment.

### Task 2: Rozdział 6 z 20 do ok. 11 stron
- 6.1 (ok. 1 str.): zostaje tabela zbiorów i kohort. Tabela testów → 6.4, jeden wiersz na zestaw.
- 6.2 (ok. 3 str.): bez zmian merytorycznych; usunąć zdania powtarzające metodykę z 4.4.
- 6.3 (z 6 do ok. 2,5 str.): zostaje tabela TPR/FPR/precyzji trybu A i jedna tabela median i p95 czasów etapów bramy i kroków AI Workera. Usunąć (liczby w tekście): macierz wyników potoku (wnioski w 2 zdaniach); rysunek liczby plików na etapach; wykres pudełkowy czasów etapów; rysunek czasów kroków AI Workera; rysunek czasu w funkcji rozmiaru pliku; drugą tabelę czasu oceny jakości i wektora SSCD (scalić z pozostawioną tabelą czasów).
- 6.4 (z 2 do ok. 1,5 str.): zgodność decyzji w jednym akapicie; tabela wyścigu zostaje; „Pomiary wymagające konta AWS” → 2–3 zdania z odesłaniem do Podsumowania (lista pomiarów tam).
- 6.5 (z 7 do ok. 3,5 str.): zostaje tabela wywołań usług na plik, tabela opłacalności wariantów indeksu w scenariuszu bazowym, jeden rysunek skumulowanego wyniku netto. Usunąć (wnioski w 1–2 zdaniach): rysunek kosztu tysiąca plików według kategorii; drugą tabelę opłacalności dla udziałów z trybu A; jeden z dwóch elementów analizy wrażliwości (zostaje ten, który bardziej wspiera wniosek).

### Task 3: Rozdział 5 z 15 do ok. 10 stron
- 5.1 i 5.2 (z ok. 3 do 2,5 str.): to, co ponownie opisuje potok, CDC i warstwę danych z rozdz. 3 → odesłanie \ref. Rysunek 5.1 i opis kroków przepływu zostają.
- 5.3 (z 4 do ok. 2,5 str.): tabela parametrów kolejek i mapowań zostaje; uzasadnienia po jednym zdaniu na parametr; rysunek sekwencji zostaje.
- 5.4 (ok. 1 str.): tabela hostingu zostaje; opis każdej odrzuconej opcji w jednym zdaniu.
- 5.5 (ok. 2 str.): zostaje (Aurora z transakcją kontra S3 Vectors z szeregowaniem).
- 5.6 (do ok. 0,5–1 str.): akapit sieci, akapit IAM i szyfrowania, jedno zdanie o alarmach DLQ.
- 5.7 (z 4 do ok. 2 str.): struktura kodu w jednym akapicie; trzy ograniczenia (wygaśnięcie incoming/, blokada 300 s, kolejność zapisów końcowych) po 2–3 zdania; braki do produkcji w jednym akapicie; szczegóły wdrożenia i polecenia → Załącznik 3.

### Task 4: Rozdział 4 z 13 do ok. 10 stron
- 4.1: wykrywanie kopii, uzasadnienie wyboru i tabela 4.1 bez zmian; budowa modelu w jednym akapicie; z implementacji tabela przetwarzania wstępnego i jedno zdanie o orientacji EXIF; listing usunąć albo do Załącznika 2.
- 4.2.2: zdanie o rozmiarze wektora (2056 B) zostaje; tabela schematu image_embeddings usunąć, jeśli schemat opisuje rozdz. 3 (wtedy odesłanie).
- 4.2.3: rysunek i skutki przybliżenia zostają; parametry HNSW w jednym zdaniu.
- 4.3 (z 5 do ok. 3,5 str.): 4.3.1 jako akapit; literatura o wariancji laplasjanu i kontraście RMS w jednym zdaniu z cytowaniami; przebieg oceny w AI Workerze w jednym akapicie; przykład wag w 2–3 zdaniach; drugi akapit 4.3.5 (ON CONFLICT, UNIQUE) zostaje.
- 4.4 (z 3 do ok. 1,5 str.): miary (TPR/FPR, ROC, AUC) zostają; Near Duplicate Dataset do parametrów (456 zdjęć, 64 produkty, 2113 par pozytywnych, 101 627 negatywnych) i zdania o definicji kopii w SSCD; procedura notatnika w jednym akapicie; ocena potoku na DISC2021 w jednym akapicie; ograniczenia procedury → Podsumowanie albo 6.2 jako jedno zdanie.

### Task 5: Rozdział 3 z 10 do ok. 8 stron
- 3.2: skrócić opis komponentów powtarzający rysunek architektury.
- Listing: usunąć, jeśli powtarza tekst; jeśli to kontrakt gRPC → Załącznik 2.
- Zostają: wielomian Rabina 0x3DA3358B4DC173 (okno 64 B, 20 bitów warunku); zdanie o krótkich odczytach io.Reader; SpooledTemporaryFile z progiem 20 MiB; rysunki 3.1–3.3.
- 3.4 i 3.5: konsekwencje kolejności zapisu i brak atomowości zwięźle, z odesłaniem do podrozdziału o idempotencji w rozdz. 5.

### Task 6: Rozdział 2 z 9 do ok. 7 stron
- 2.2: jeden zwięzły podrozdział o S3 (obiekty, metadane, model rozliczeń); usunąć wiedzę ogólną (reguły nazw zasobników, maks. rozmiar obiektu).
- 2.4: do ok. 1 strony; tylko pojęcia potrzebne w rozdz. 5 (Lambda i GB-s, zimny start, SQS i DLQ, „co najmniej raz”, idempotencja).
- 2.6.2: tylko ogólna idea uczenia kontrastowego (SSCD jest w 4.1).
- 2.7: opis HNSW usunąć (jest w 4.2.3).
- 2.8: gRPC i Protocol Buffers do ok. 1 strony.

### Task 7: Wstęp, Podsumowanie, wykaz skrótów, załączniki
- Wstęp: usunąć powtórzenia opisu architektury; tabela 1.1 zostaje.
- Podsumowanie (ok. 2,5 str.): wnioski i wyniki bez powtarzania opisu systemu; pomiary w AWS jako jedna zwięzła lista (z przeniesionymi z 6.4).
- Wykaz skrótów: usunąć skróty użyte tylko raz i objaśnić je w miejscu użycia.
- Załącznik 3 (ok. 1 str.): polecenia wdrożenia i usunięcia; jedna przykładowa polityka IAM; odesłanie do katalogu z kodem infrastruktury.
- Załącznik 2: parametry potrzebne do odtworzenia wyników (wersje, ziarno, próby); usunąć szczegóły powtarzające tabele z rozdz. 6.

### Task 8: Kontrola końcowa
- PDF ≤ 80 stron, najlepiej 74–76.
- Kompilacja bez nierozwiązanych \ref i \cite; każda pozycja bibliografii cytowana.
- grep: brak \ref do usuniętych etykiet i zakodowanych numerów rozdziałów, tabel, rysunków.
- Liczby w Streszczeniu, Abstract, Wstępie i Podsumowaniu zgodne z pozostałymi tabelami.
- Każdy element z listy „nie skracaj” nadal jest w pracy.
- scripts/check_overlap.py dla zmienionych rozdziałów.
- Artefakty kompilacji (main.aux, main.bbl, main.log, main.synctex.gz…) usunąć z repo i dopisać do .gitignore; main.pdf zostawić, jeśli śledzony celowo. NAJPIERW ZAPYTAĆ AUTORA.
- Na koniec: tabela stron przed/po dla każdego rozdziału; lista usuniętych i przeniesionych rysunków i tabel; scalone pozycje bibliografii (stary klucz → nowy klucz); liczby przeniesione z usuniętych tabel do tekstu.
