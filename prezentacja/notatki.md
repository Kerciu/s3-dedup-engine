# Notatki do prezentacji: seminarium dyplomowe

Plan na ok. 17 minut wystąpienia i kilka minut pytań (14 slajdów). Środek ciężkości: architektura i chmura, wyniki tylko w skrócie. Po otwarciu `prezentacja.html` klawisz **S** otwiera widok prelegenta (notatki, zegar, następny slajd), **F** włącza pełny ekran.

---

## 1. Tytuł (ok. 0:40)
- Imię i nazwisko, promotor: dr inż. Łukasz Lepak
- Jedno zdanie o temacie: brama, która przed zapisem do chmury wyłapuje powtarzające się obrazy, także nieidentyczne co do bajtu
- Plan: problem → system i dane → czy działa i czy się opłaca → chmura

## 2. Problem (ok. 1:20)
- S3 rozlicza każdy przechowywany gigabajt i każdy zapis
- Ten sam obraz trafia wiele razy: pełna rozdzielczość, miniatura, konwersja do PNG, ponowny zapis w edytorze
- Funkcja skrótu (SHA-256) widzi trzy różne pliki, bo jeden zmieniony bajt zmienia cały skrót (efekt lawinowy)
- Puenta: płacimy za kilka wersji tego samego zdjęcia

## 3. Cel pracy (ok. 1:00)
- Brama przed S3: rozpoznaje kopie binarne i kopie po przekształceniach, zachowuje lepszą wersję
- P1: jak dobrać próg podobieństwa
- P2 (FinOps): przy jakiej skali i jakim udziale duplikatów to się zwraca
- Trzy elementy projektu: CLI w Go, AI Worker w Pythonie, notatniki ewaluacyjne i model kosztów

## 4. Pomysł (ok. 1:10)
- Najpierw tanio: skrót i jeden odczyt z DynamoDB, model nie startuje
- Potem dokładnie: SSCD zamienia obraz w wektor cech, PostgreSQL szuka najbliższego
- Trzy decyzje: zapis, odrzucenie, podmiana na lepszą wersję
- Jakość: rozdzielczość, ostrość, kontrast (bez wchodzenia we wzór)

## 5. Architektura (ok. 1:40)
- Po lewej lokalnie: użytkownik → brama CLI w Go (plik, katalog, lista; zadania równoległe)
- Brama sama rozmawia z AWS przez SDK: DynamoDB to indeks skrótów, S3 to obrazy i opisy JSON
- gRPC, strumień pliku → AI Worker w Pythonie → decyzja w PostgreSQL z pgvector (jedna transakcja)
- W badaniach AWS emuluje LocalStack, serwisy uruchamia Docker Compose
- Ten sam kod bramy łączy się z prawdziwym AWS po zmianie adresów w zmiennych środowiskowych
- Dwa komponenty: część z modelem można skalować osobno

## 6. Droga pliku (ok. 1:10)
- Krok 1: skrót pierwszego fragmentu, jedno zapytanie do DynamoDB
- Krok 2: pełny skrót tylko przy trafieniu; zgodny oznacza kopię binarną i koniec (do S3 tylko opis)
- Krok 3: AI Worker, krok 4: zapis do S3 (przy podmianie usunięcie poprzednika)
- Przykład z testu (1600 plików): 200 kopii binarnych zatrzymał skrót, 1400 do AI Workera → 1277 nowych, 70 odrzuconych, 53 podmiany

## 7. Decyzja AI Workera (ok. 1:20)
- Najbliższy obraz dalej niż próg → zapis
- W progu i nowa wersja lepsza → podmiana (nowy plik w S3, stary usunięty)
- W progu i nowa wersja nie lepsza → odrzucenie, zapis tylko opisu JSON
- Jedna transakcja z blokadą: równoległe pliki nie podejmą sprzecznych decyzji
- Próg domyślnie 0,60; jak go dobrać, wraca na slajdzie 9

## 8. Gdzie system trzyma dane (ok. 1:30)
- **S3:** `payloads/<plik>` to obraz, tylko gdy nie jest duplikatem; `metadata/<plik>.json` to opis, zawsze (przy duplikacie wskazuje zachowaną wersję)
- **DynamoDB:** `CHUNK#<c> / FULL#<h>`, czyli klucz partycji = skrót fragmentu, klucz sortowania = pełny skrót → kopia binarna w 1–2 odczytach po kluczu
- **DynamoDB:** `FILE#<plik> / META`, rekord pliku, potrzebny przy podmianie do usunięcia wpisów poprzednika
- **PostgreSQL + pgvector:** tabela `image_embeddings`: wektor 512 liczb, ocena jakości, nazwa obrazu; indeks HNSW do szukania najbliższego sąsiada
- Puenta: S3 trzyma bajty, DynamoDB odpowiada po kluczu, PostgreSQL szuka podobnych wektorów

## 9. Czy to działa? (ok. 1:10)
- Test całego systemu: DISC2021 (Meta, konkurs wykrywania kopii); próba = 1600 plików: 1200 bez duplikatu, 200 kopii binarnych, 200 kopii przekształconych (przycięte, nałożone, skompresowane)
- 200 z 200 kopii binarnych zatrzymanych samym skrótem
- 122 z 200 kopii przekształconych wykrytych (61%): 69 odrzuconych, 53 podmiany; tyle samo co sam model, więc potok nic nie gubi
- 1 fałszywy alarm na 1200 plików bez duplikatu
- Ok. 0,6 s na analizę wizualną pliku, laptop bez karty graficznej
- Próg sprawdzony osobno na parach: 0,60 → zero pomyłek na 400 trudnych parach DISC2021; zdjęcia produktów (Near Duplicate Dataset) → lepiej ok. 0,25
- Trzy różne próby, podobny wynik; szczegóły w rozdz. 5

## 10. Czy to się opłaca? (ok. 1:40)
- Zysk: mniej bajtów w S3; koszt: zapytania do DynamoDB, opisy JSON, baza wektorów
- 1000 GB, połowa duplikatów: przechowywanie 24,50 → 12,29 USD miesięcznie
- Zwrot (1000 GB, połowa duplikatów, plik 2,5 MB): PostgreSQL lokalnie ok. 4 dni (bez kosztu maszyny), S3 Vectors ok. 20 dni, Aurora Serverless z automatycznym wstrzymaniem nieco ponad miesiąc
- Baza pracująca stale nie zwraca się przy 1000 GB; RDS dopiero od ok. 1361 GB
- Rozmiar plików decyduje: pliki 0,16 MB → nawet lokalnie prawie 10 miesięcy (15 razy więcej wywołań API na gigabajt)
- Wniosek dla chmury: tylko usługi rozliczane za użycie

## 11. Wnioski i ograniczenia (ok. 1:00)
- Wnioski: kopie binarne bez modelu; oczywiste duplikaty semantyczne (umiarkowane przeróbki) wykrywane przy bardzo rzadkich pomyłkach; próg zależny od danych; opłacalność zależna od rozmiaru plików
- Ograniczenia: pomiary lokalne; brak wspólnej transakcji S3/DynamoDB/PostgreSQL; zależność od kolejności przesyłania; wskaźnik jakości bez kalibracji na ocenach ludzi
- Dalej: chmura (dwa następne slajdy), protokół dwufazowy, lepsza ocena jakości

## 12. Chmura: schemat (ok. 1:40)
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

## 13. Pełna chmura: co zyskujemy i ile to kosztuje (ok. 1:40)
- Zalety: bez własnej maszyny (Docker, AI Worker, baza); płatność za użycie (SageMaker, Lambda, Aurora skalują się do zera); odporność (SQS: szczyty, ponowienia, kolejka błędów); skalowanie (wektory równolegle, w bazie szeregowana tylko decyzja, ok. 0,02 s)
- Tabela, scenariusz z pracy: 1000 GB jednorazowo, połowa duplikatów, plik 2,5 MB
- Bez bramy 24,50 USD miesięcznie, z bramą ok. 12,30 → oszczędność ok. 12 USD miesięcznie na każde 1000 GB
- Lokalnie: jednorazowo 1,46 USD, zwrot ok. 4 dni, po roku +145 USD, ale bez kosztu maszyny; z maszyną za 10 USD/mies. po roku ok. +25 USD
- Pełna chmura: jednorazowo ok. 47 USD (Aurora ok. 14 + obliczenia ok. 34, głównie SageMaker), zwrot ok. 4 miesiące, po roku ok. +98 USD i żadnej maszyny
- Powiedzieć wprost: kolumna chmury to mój szacunek na cenniku AWS, a nie pomiar z pracy
- Przy wdrożeniu: SQS dostarcza co najmniej raz → przetwarzanie idempotentne (warunkowy zapis w DynamoDB po kluczu obiektu i ETag)

## 14. Pytania
- Podziękowanie, zaproszenie do pytań

---

## Możliwe pytania i krótkie odpowiedzi

### O architekturze i chmurze
- **Czy wersja chmurowa jest zbudowana?** Nie. To kierunek dalszych prac, zarys jest w podsumowaniu pracy (zapis do obszaru tymczasowego, powiadomienia S3 kierowane do SQS). Zbudowany i zmierzony jest wariant z bramą CLI, AI Workerem i LocalStackiem.
- **Dlaczego skróty w DynamoDB, a nie w PostgreSQL?** Sprawdzenie kopii binarnej to odczyt po kluczu, a DynamoDB robi to tanio i bez udziału AI Workera. Dzięki temu w chmurze CLI dalej sprawdza kopie binarne przed wysyłką, bez żadnej usługi z modelem.
- **Dlaczego w chmurze osobna Lambda do oceny jakości?** Ocena jakości jest tania i niezależna od modelu, więc można ją zmieniać bez wdrażania nowego punktu końcowego SageMaker. Prostsza alternatywa: liczyć ją w samym orkiestratorze. Trzeba ją wywoływać równolegle z SageMakerem i przekazywać klucz S3, bo synchroniczne wywołanie Lambdy ma limit rozmiaru żądania (ok. 6 MB).
- **Dlaczego nie stały punkt końcowy SageMaker?** Płaci się za każdą godzinę działania instancji, tak jak za stałą instancję RDS w analizie kosztów, która opłaca się dopiero od ok. 1361 GB danych. Tryb bezserwerowy rozlicza tylko wywołania; model działa na CPU, więc brak GPU nie przeszkadza.
- **Dlaczego Aurora, skoro S3 Vectors zwraca się szybciej (ok. 20 dni wobec ok. miesiąca)?** Decyzja opiera się na transakcji z blokadą, która pilnuje, żeby równoległe pliki nie podjęły sprzecznych decyzji. PostgreSQL z pgvector to daje, a S3 Vectors nie ma takich transakcji.
- **Skąd koszt pełnej chmury (ok. 47 USD jednorazowo)?** Dwie części. Aurora z automatycznym wstrzymaniem: ok. 13,56 USD, z modelu kosztów w pracy. Obliczenia: szacunek na cenniku AWS eu-central-1 z 30.11.2026 dla 307 200 plików analizowanych w chmurze (kopie binarne, 102 400, CLI odrzuca przed wysyłką):
  - SageMaker Serverless, 4 GB, 0,00008 USD/s, założona 1 s na plik: ok. 24,60 USD
  - Lambda orkiestrator (0,75 GB-s na plik): ok. 3,90 USD; Lambda jakości (0,5 GB-s): ok. 2,60 USD
  - dodatkowy PUT/COPY w S3 i dwa odczyty obrazu: ok. 1,90 USD; SQS (3 żądania na plik): ok. 0,40 USD; DynamoDB status: ok. 0,30 USD
  - Razem obliczenia ok. 33,70 USD. Lokalnie wektor liczy się w ok. 0,21 s, więc 1 s to założenie ostrożne. Wrażliwość: przy 0,5 s zwrot ok. 2,9 miesiąca i po roku ok. +110 USD, przy 2 s ok. 5,9 miesiąca i ok. +73 USD.
- **Dlaczego chmura, skoro lokalnie wychodzi więcej?** Lokalne +145 USD zakłada maszynę za darmo. Maszyna za 10 USD miesięcznie zjada z tego 120 USD rocznie, a do tego trzeba ją utrzymywać. Chmura płaci tylko za przetworzone pliki i sama się skaluje.
- **Co z kolejnością i duplikatami wiadomości w SQS?** S3 nie wysyła zdarzeń do kolejek FIFO, więc kolejka jest standardowa. Ta sama wiadomość może przyjść dwa razy, dlatego przetwarzanie sprawdza w DynamoDB, czy obiekt o tym kluczu i ETag został już obsłużony. Decyzje i tak szereguje blokada w bazie.
- **Co, jeśli przetwarzanie przerwie się w połowie?** Decyzja w PostgreSQL jest transakcyjna, ale zapisy do S3 i DynamoDB nie są z nią wspólną transakcją. Ponowne przesłanie tego samego pliku naprawia typowy przypadek; pełne rozwiązanie to protokół dwufazowy (dalsze prace).
- **Dlaczego dwa komponenty, Go i Python?** Model i biblioteki do obrazów są w Pythonie (PyTorch), a brama w Go łatwo przetwarza wiele plików równolegle i jest jednym plikiem wykonywalnym. Rozdzielenie pozwala skalować część z modelem osobno, co w chmurze przechodzi w osobne usługi.

### O wynikach (gdyby ktoś dopytał)
- **Na jakich danych testowano?** Near Duplicate Dataset: zdjęcia produktów, 2113 par tego samego produktu i 101 627 par różnych. DISC2021 (Meta): przerabiane kopie i obrazy rozpraszające, 200 par kopii i 400 trudnych par różnych obrazów. Ocena całego systemu: trzy próby po 1600 plików.
- **Ile to jest łącznie?** 400 duplikatów w próbie (200 binarnych + 200 przekształconych), wykryte 322, czyli 80,5%; w trzech próbach 79–81%.
- **Dlaczego tylko 61% kopii przekształconych?** Tyle wykrywa sam model przy progu 0,60. DISC2021 jest celowo trudny: ok. jedna dziesiąta kopii leży dalej od oryginału niż jakakolwiek para różnych obrazów, więc żaden próg ich nie złapie bez fałszywych alarmów. Dla takich danych próg można podnieść: zero pomyłek utrzymuje się do 0,73, przy którym wykrywa się 75% kopii.
- **Jak stroiłeś próg?** Osobny notatnik liczy odległości między parami obrazów na samym modelu, bez bramy. Na DISC2021 (200 par kopii, 400 trudnych par różnych obrazów) próg 0,60 daje zero pomyłek. Na zdjęciach produktów wykrywa 97,8% par tego samego produktu przy 1,2% pomyłek na parach, ale 52,4% zdjęć ma w zasięgu zdjęcie innego produktu, stąd zalecenie ok. 0,25. Walidacja krzyżowa na zdjęciach produktów (reguła: pomyłki na parach ≤ 1%) dała progi 0,54–0,59. 0,60 to domyślny próg bramy, który pomiar potwierdził dla kopii; nie był optymalizowany pod DISC2021.
- **Dlaczego SSCD, a nie skróty percepcyjne?** Na tych samych danych pHash i dHash mają pole pod krzywą ROC 0,83–0,85 na zdjęciach produktów i ok. 0,32 na DISC2021, SSCD odpowiednio 0,998 i 0,856.
- **Dlaczego domyślny próg 0,60, skoro dla produktów zalecane jest 0,25?** 0,60 dobrze oddziela kopie w sensie SSCD (zero fałszywych alarmów na trudnych parach DISC2021). Zdjęcia produktów to różne ujęcia, nie kopie, a zdjęcia różnych produktów bywają bardzo podobne, więc tam trzeba niższego progu. Próg jest parametrem bramy.
- **Gdzie idzie czas?** Analiza wizualna ok. 0,57 s na plik (mediana). Sam AI Worker ok. 0,24 s: wektor SSCD ok. 0,21 s, decyzja w bazie ok. 0,02 s. Reszta to przesłanie pliku i czekanie na wolny wątek (10 zadań bramy, 4 wątki AI Workera). Czasy S3 i DynamoDB pochodzą z LocalStacka, więc są orientacyjne.
- **Czy kolejność przesyłania plików ma znaczenie?** Tak. Decyzja uwzględnia tylko najbliższego sąsiada, a relacja „w progu” nie jest przechodnia, więc wynik może zależeć od kolejności. To opisane ograniczenie.
- **A koszt maszyny z AI Workerem?** Czasy zwrotu wariantu lokalnego pomijają koszt maszyny. Przy 10 USD miesięcznie za maszynę wariant lokalny opłaca się dopiero od ok. 819 GB danych, czyli blisko progu instancji RDS.
- **Jak działa model SSCD?** Nie trzeba wchodzić w budowę sieci: to gotowy model Meta, uczony rozpoznawania kopii obrazów po przekształceniach. Dla obrazu zwraca wektor 512 liczb; podobne obrazy mają bliskie wektory. W pracy model jest używany bez douczania.
