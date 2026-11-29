# Notatki do prezentacji: seminarium dyplomowe

Plan na ok. 18 minut wystąpienia i kilka minut pytań (15 slajdów). Po otwarciu `prezentacja.html` klawisz **S** otwiera widok prelegenta (notatki, zegar, następny slajd), **F** włącza pełny ekran.

---

## 1. Tytuł (ok. 0:40)
- Imię i nazwisko, promotor: dr inż. Łukasz Lepak
- Jedno zdanie o temacie: brama, która przed zapisem do chmury wyłapuje powtarzające się obrazy, także nieidentyczne co do bajtu
- Plan: problem → system → sprawdzenie → opłacalność

## 2. Problem (ok. 1:20)
- S3 rozlicza każdy przechowywany gigabajt i każdy zapis
- Ten sam obraz trafia wiele razy: pełna rozdzielczość, miniatura, konwersja do PNG, ponowny zapis w edytorze
- Funkcja skrótu (SHA-256) widzi trzy różne pliki, bo jeden zmieniony bajt zmienia cały skrót (efekt lawinowy)
- Puenta: płacimy za kilka wersji tego samego zdjęcia

## 3. Cel pracy (ok. 1:10)
- Brama przed S3: rozpoznaje kopie binarne i kopie po przekształceniach, zachowuje lepszą wersję
- P1: jak dobrać próg podobieństwa
- P2 (FinOps): przy jakiej skali i jakim udziale duplikatów to się zwraca
- Trzy elementy projektu: CLI w Go, AI Worker w Pythonie, notatniki ewaluacyjne i model kosztów

## 4. Pomysł (ok. 1:10)
- Najpierw tanio: skrót i jeden odczyt z DynamoDB, model nie startuje
- Potem dokładnie: SSCD zamienia obraz w wektor cech, PostgreSQL szuka najbliższego
- Trzy decyzje: zapis, odrzucenie, podmiana na lepszą wersję
- Jakość: rozdzielczość, ostrość, kontrast (bez wchodzenia we wzór)

## 5. Architektura (ok. 1:30)
- Po lewej lokalnie: użytkownik → brama CLI w Go (plik, katalog, lista; zadania równoległe)
- Brama sama rozmawia z AWS przez SDK: DynamoDB to indeks skrótów, S3 to obrazy i opisy JSON
- gRPC, strumień pliku → AI Worker w Pythonie → decyzja w PostgreSQL z pgvector (jedna transakcja)
- W badaniach AWS emuluje LocalStack, serwisy uruchamia Docker Compose
- Dwa komponenty: część z modelem można skalować osobno

## 6. Droga pliku (ok. 1:20)
- Krok 1: skrót pierwszego fragmentu, jedno zapytanie do DynamoDB
- Krok 2: pełny skrót tylko przy trafieniu; zgodny oznacza kopię binarną i koniec
- Krok 3: AI Worker, krok 4: zapis do S3 (przy podmianie usunięcie poprzednika)
- Liczby z wykresu (1600 plików): 200 kopii binarnych przed modelem, 1400 do modelu, 70 duplikatów wizualnych, 53 podmiany

## 7. Decyzja AI Workera (ok. 1:20)
- Najbliższy obraz dalej niż próg → zapis
- W progu i nowa wersja lepsza → podmiana (nowy plik w S3, stary usunięty)
- W progu i nowa wersja nie lepsza → odrzucenie, zapis tylko opisu JSON
- Jedna transakcja z blokadą: równoległe pliki nie podejmą sprzecznych decyzji
- Próg domyślnie 0,60, zapowiedź następnego slajdu

## 8. Metodologia (ok. 1:20)
- Near Duplicate Dataset: zdjęcia produktów, 2113 par tego samego produktu, 101 627 par różnych
- DISC2021 (Meta): przerabiane kopie i obrazy rozpraszające, 200 par kopii, 400 trudnych par różnych obrazów
- Cztery pomiary: próg na samym modelu, cały potok (3 × 1600 plików), przepustowość (1–16 zadań, 3 powtórzenia), model kosztów (cennik AWS, eu-central-1)
- Zastrzeżenie: lokalnie, laptop bez GPU, LocalStack, więc czasy S3/DynamoDB nie przenoszą się na chmurę

## 9. Wynik 1: próg (ok. 1:20)
- Niebieska linia: wykryte pary, pomarańczowa: pomyłki
- Próg 0,60: 97,8% par zdjęć produktu wykrytych, 1,2% pomyłek; DISC2021: 61% kopii, zero pomyłek na 400 trudnych parach
- Haczyk (zielona linia): 52,4% zdjęć produktów ma w progu inny produkt → dla katalogów produktów próg ok. 0,25
- pHash i dHash: wyraźnie gorzej (liczby w odpowiedziach na pytania, nie na slajdzie)

## 10. Wynik 2: cały potok (ok. 1:20)
- Wykryte duplikaty: 79–81% w trzech próbach
- 1 pomyłka na 1200 plików bez odpowiednika
- Z macierzy: 200 kopii binarnych zatrzymanych skrótem; przekształcone: 69 odrzuconych, 53 podmiany, 78 przepuszczonych
- 61% przekształconych kopii wykrytych, tyle samo co sam model; powtórzenie z tym samym ziarnem dało identyczne etykiety

## 11. Wynik 3: czas (ok. 1:00)
- Analiza wizualna: ok. 0,6 s na plik (mediana 571 ms)
- Sam AI Worker ok. 0,24 s: model ok. 0,2 s, decyzja w bazie ok. 0,02 s
- Reszta: przesłanie pliku i czekanie na wątek (10 zadań bramy, 4 wątki AI Workera)
- Przepustowość: **do uzupełnienia po zakończeniu trybu B**
- Czasy S3 i DynamoDB z LocalStacka: tylko orientacyjnie

## 12. Wynik 4: opłacalność (ok. 1:30)
- Bilans: oszczędność na przechowywaniu kontra operacje API i indeks wektorowy
- Połowa duplikatów, plik 2,5 MB: lokalny indeks zwraca się po ok. 3,6 dnia (bez kosztu maszyny lokalnej)
- Zmierzone 20% duplikatów: ok. 2 tygodnie; pliki 0,16 MB: prawie 10 miesięcy
- Stała instancja RDS: dopiero od ok. 1361 GB danych
- Wniosek: decyduje rozmiar plików, potem udział duplikatów

## 13. Wnioski, ograniczenia, dalsze prace (ok. 1:10)
- Wnioski: kopie binarne bez modelu; 1 pomyłka na 1200; próg zależny od danych; opłacalność zależna od rozmiaru plików
- Ograniczenia: pomiary lokalne; brak wspólnej transakcji S3/DynamoDB/PostgreSQL; zależność od kolejności przesyłania; wskaźnik jakości bez kalibracji na ocenach ludzi
- Dalej: wdrożenie w chmurze (następny slajd), protokół dwufazowy, normalizacja zbiorem tła, miara artefaktów kompresji

## 14. Dalsze prace: architektura w chmurze (ok. 1:30)
- Kroki na schemacie, po kolei:
  1. CLI liczy skrót i pyta DynamoDB; kopia binarna → koniec, plik nie jest wysyłany
  2. pozostałe pliki do S3, prefiks `incoming/`
  3. zdarzenie S3 trafia do kolejki SQS
  4. SQS wybudza Lambdę orkiestrator (paczki wiadomości)
  5. orkiestrator równolegle: SageMaker (SSCD, wektor cech) i druga Lambda (ocena jakości); obie dostają klucz S3, nie bajty obrazu
  6. decyzja jak dziś: jedna transakcja z blokadą, tylko w Aurora Serverless v2 z pgvector
  7. orkiestrator przenosi obiekt do `payloads/` albo go usuwa, zapisuje opis JSON
  8. wynik i status w DynamoDB
  9. CLI odczytuje wynik
- Dlaczego kopie binarne zostają w CLI: analiza po zapisie nie oszczędza transferu ani pierwszego zapisu do S3 (wniosek z pracy)
- SQS: co najmniej raz, bez gwarancji kolejności → idempotencja (np. warunkowy zapis w DynamoDB po kluczu obiektu i ETag), kolejka błędów dla uszkodzonych plików
- Koszt: bez stałych instancji; SageMaker Serverless Inference skaluje się do zera, Aurora z automatycznym wstrzymaniem

## 15. Pytania
- Podziękowanie, zaproszenie do pytań

---

## Możliwe pytania i krótkie odpowiedzi

- **Dlaczego SSCD, a nie skróty percepcyjne?** Na tych samych danych pHash i dHash mają pole pod krzywą ROC 0,83–0,85 na zdjęciach produktów i ok. 0,32 na DISC2021, SSCD odpowiednio 0,998 i 0,856.
- **Dlaczego domyślny próg 0,60, skoro dla produktów zalecane jest 0,25?** 0,60 dobrze oddziela kopie w sensie SSCD (zero fałszywych alarmów na trudnych parach DISC2021). Zdjęcia produktów to różne ujęcia, nie kopie, więc tam trzeba niższego progu. Próg jest parametrem bramy.
- **Czy kolejność przesyłania plików ma znaczenie?** Tak. Decyzja uwzględnia tylko najbliższego sąsiada, a relacja „w progu” nie jest przechodnia, więc wynik może zależeć od kolejności. To opisane ograniczenie.
- **Co, jeśli przetwarzanie przerwie się w połowie?** Decyzja w PostgreSQL jest transakcyjna, ale zapisy do S3 i DynamoDB nie są z nią wspólną transakcją. Ponowne przesłanie tego samego pliku naprawia typowy przypadek; pełne rozwiązanie to protokół dwufazowy (dalsze prace).
- **A koszt maszyny z AI Workerem?** Czasy zwrotu pomijają koszt maszyny lokalnej. Wykres wolumenu progowego pokazuje też wariant z kosztem maszyny 10 USD miesięcznie.
- **Jak działa model SSCD?** Nie trzeba wchodzić w budowę sieci: to gotowy model Meta, uczony rozpoznawania kopii obrazów po przekształceniach. Dla obrazu zwraca wektor 512 liczb; podobne obrazy mają bliskie wektory. W pracy model jest używany bez douczania.
- **Dlaczego w chmurze osobna Lambda do oceny jakości?** Ocena jakości jest tania i niezależna od modelu, więc można ją zmieniać bez wdrażania nowego punktu końcowego SageMaker. Prostsza alternatywa: liczyć ją w samym orkiestratorze. Ważne, żeby wywoływać ją równolegle z SageMakerem i przekazywać klucz S3, bo synchroniczne wywołanie Lambdy ma limit rozmiaru żądania (ok. 6 MB).
- **Dlaczego nie stały punkt końcowy SageMaker?** Płaci się za każdą godzinę działania instancji, tak jak za stałą instancję RDS w analizie kosztów, która opłaca się dopiero od ok. 1361 GB danych. Tryb bezserwerowy rozlicza tylko wywołania; model działa na CPU, więc brak GPU nie przeszkadza.
- **Co z kolejnością i duplikatami wiadomości w SQS?** S3 nie wysyła zdarzeń do kolejek FIFO, więc kolejka jest standardowa. Ta sama wiadomość może przyjść dwa razy, dlatego przetwarzanie sprawdza w DynamoDB, czy obiekt o tym kluczu i ETag został już obsłużony. Decyzje i tak szereguje blokada w bazie.
