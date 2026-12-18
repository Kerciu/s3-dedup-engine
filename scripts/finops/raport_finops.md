# Raport FinOps: model kosztów architektury docelowej s3-dedup-engine w AWS

Raport opisuje model kosztów zaimplementowany w `scripts/finops/finops.py` i jego wyniki z 2026-12-18. Model porównuje dwa przypadki:

- **baseline** – klient zapisuje każdy plik bezpośrednio do Amazon S3 (jedno `PutObject`, pełne przechowywanie),
- **narzędzie** – architektura docelowa zaimplementowana w kodzie (`deploy/`, `services/gateway/cmd/lambda`, `services/ai_worker/lambda_handler.py`): `PutObject` klienta do `incoming/` → powiadomienie S3 → SQS `dedup-incoming` → Lambda `gateway-fn` (etap binarny) → SQS `dedup-semantic` → Lambda `ai-worker-fn` (SSCD, wynik jakości, transakcja na indeksie wektorowym) → SQS `dedup-results` → `gateway-fn` (zapisy końcowe).

Architektura nie została wdrożona na koncie AWS. Liczby wywołań usług pochodzą z kodu handlerów i są sprawdzone na atrapach z testów (sekcja 3). Czasy trwania funkcji Lambda to mediany pomiarów lokalnych (LocalStack i pgvector na laptopie), a nie pomiary w AWS; są dolną granicą czasu w Lambdzie, więc koszt Lambdy jest zaniżony (sekcja 5). Porównania z rzeczywistym zużyciem (Cost Explorer, CloudWatch) nie ma.

Scenariusz bazowy: X = 0,25 (duplikaty semantyczne odrzucone), Y = 0,25 (duplikaty binarne), Z = 0 (podmiany), średni plik 2,5 MB (409,6 pliku/GB), nazwa pliku 23 znaki, wariant A – 1000 GB jednorazowo, wariant B – 100 GB/mies. Region domyślny to `eu-central-1`; wyniki dla `us-east-1` podano dla porównania. Bezpłatne progi (free tier) Lambdy, SQS, DynamoDB, Data API i CloudWatch są pominięte we wszystkich wynikach; jedynie 25 GB przechowywania DynamoDB można włączyć opcją `--ddb-free-tier`.

---

## 1. Cennik (on-demand, AWS Price List API, dostęp 2026-12-18)

Stawki odczytano z plików ofert AWS Price List API (`https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/<usługa>/current/<region>/index.json`). Daty publikacji ofert: `AWSLambda`, `AWSQueueService`, `AmazonDynamoDB`, `AWSSecretsManager`, `AmazonECR` – 2026-12-10; `AmazonS3`, `AmazonVPC` – 2026-12-14; `AmazonCloudWatch`, `AmazonRDS` – 2026-12-17. Kolumna SKU podaje identyfikator produktu w pliku oferty (`eu-central-1` / `us-east-1`), a usageType – typ zużycia w `eu-central-1` (w `us-east-1` bez prefiksu `EUC1-`, chyba że podano inaczej).

| Usługa / operacja | `eu-central-1` | `us-east-1` | Jednostka | SKU (`eu-central-1` / `us-east-1`), usageType |
| :--- | ---: | ---: | :--- | :--- |
| Lambda, czas x86_64 (pierwszy próg) | 0,0000166667 | 0,0000166667 | USD/GB-s | `S4ZKFHQ6B28FBYVW` / `TG3M4CAGBA3NYQBH`, `EUC1-Lambda-GB-Second` |
| Lambda, czas arm64 (pierwszy próg) | 0,0000133334 | 0,0000133334 | USD/GB-s | `6PPNGCBXY95TENXZ` / `72SBSFWPMDTH8S3J`, `EUC1-Lambda-GB-Second-ARM` |
| Lambda, żądania (x86_64 i arm64) | 0,20 | 0,20 | USD/mln | `CKZQ3D25MV9ET243`, `UVYYDZQ83GKQ2K6C` / `GU2ZS9HVP6QTQ7KE`, `K7BX6567RJ67A2KE`, `EUC1-Request`, `EUC1-Request-ARM` |
| SQS standard, żądania (pierwszy próg) | 0,40 | 0,40 | USD/mln żądań do 64 KB | `ZSV7PSV36PVSDE32` / `8RN6B8U4MERHRXP3`, `EUC1-Requests-Tier1` / `Requests-RBP` |
| S3 Standard, pierwsze 50 TB | 0,0245 | 0,023 | USD/GB-mies. | `NRYRNCXF5TWHB476` / `WP9ANXZGBYYSGJEA`, `EUC1-TimedStorage-ByteHrs`; kolejne 450 TB 0,0235 / 0,022, powyżej 0,0225 / 0,021 |
| S3 PUT, COPY, POST, LIST | 0,0054 | 0,005 | USD/1000 | `F5832W93RMW27RD7` / `E9YHNFENF4XQBZR6`, `EUC1-Requests-Tier1` |
| S3 GET, HEAD i pozostałe | 0,00043 | 0,0004 | USD/1000 | `TUSXZSTYY6YJH244` / `ZWQ6Q48CRJXX4FXE`, `EUC1-Requests-Tier2` |
| S3 DELETE | 0 | 0 | – | bezpłatne (strona cennika S3) |
| DynamoDB on-demand, zapis | 0,7625 | 0,625 | USD/mln WRU | `9G7XEGBNEMAXT6EE` / `FGXVD96DKJMUASY3` |
| DynamoDB on-demand, odczyt | 0,1525 | 0,125 | USD/mln RRU | `GA5XQXTMQJ8CBEU4` / `4W4ZMC46EHE8XTTZ` |
| DynamoDB, przechowywanie | 0,306 | 0,25 | USD/GB-mies. | `DC7NMEMXZPW6E4HE` / `F3E2EDSYC6ZNW7XP` |
| Aurora PostgreSQL Serverless v2 (Standard) | 0,14 | 0,12 | USD/ACU-h | `CKUS5WW7VGK5RR9N` / `AVKW7ZJP8D72HNQC`, `EUC1-Aurora:ServerlessV2Usage` |
| Aurora, przechowywanie | 0,119 | 0,10 | USD/GB-mies. | `6Z6GX5BCGKVNE9X7` / `7GYUVAA992PFJPCB` |
| Aurora, I/O | 0,22 | 0,20 | USD/mln I/O | `29F68C5NCDNYPXWJ` / `7JDSZP38DMKT9B86` |
| RDS Data API (PostgreSQL) | 0,42 | 0,35 | USD/mln żądań po 32 KB | `6Q4Y5D7GS8SX9XUA` / `ZAVR6UQK7PVDW43H`, `EUC1-RDS:Data-API-Usage` / `USE1-RDS:Data-API-Usage` |
| RDS Proxy dla Aurora Serverless v2 | 0,018 | 0,015 | USD/ACU-h | `JTB8AHBMU45ECDDD` / `6VA5UEK8VFCNBSTZ`, `EUC1-RDS:Proxy-ASv2-Usage` |
| S3 Vectors, przechowywanie | 0,064 | 0,06 | USD/GB-mies. | `NPN725YSWYPAU9F8` / `2H4CRAVNRTNBDFKV` |
| S3 Vectors, `PutVectors` | 0,214 | 0,20 | USD/GB, min. 128 KB na wywołanie | `6A5A55ZKRUBC4TUQ` / `QU7TVAHJTQAVXC4B` |
| S3 Vectors, `QueryVectors` | 2,70 | 2,50 | USD/mln | `BUG2PPMDF9GYHM8X` / `T87JYVZ5U6YCR6UD`, `EUC1-Vectors-Request-Tier3` |
| S3 Vectors, dane przetworzone (do 100 tys. / do 10 mln / powyżej wektorów) | 0,004285 / 0,002143 / 0,000429 | 0,004 / 0,002 / 0,0004 | USD/TB | `GWZJT9M3FX8WTUFT`, `TSAPJTJDPHBM56SW`, `XRHRKUQA9GNJYV8P` / `XNXW4XVFVS9VEMKN`, `9HC9HMXWZ39RDQ32`, `46DQUKAN4MX4U3Q7` |
| S3 Vectors, pozostałe żądania (`DeleteVectors`) | 0,059 | 0,055 | USD/1000 | `DKGGZA9XTW6UCUBY` / `TH43ZXH75AC5F7PY` |
| Secrets Manager, sekret | 0,40 | 0,40 | USD/sekret-mies. | `N7A3USAT9EUMXNZ4` / `BJ3PQ9BYGU6P632F` |
| Secrets Manager, wywołania API | 0,05 | 0,05 | USD/10 000 | `PCHWRK792Y74NHFN` / `4MDZ5VNEJPMUTG9B` |
| CloudWatch Logs, pozyskanie | 0,63 | 0,50 | USD/GB | `XAE7GPNAZR6AWCQK` / `96K55R2PV3ZZZ3AM`, `EUC1-DataProcessing-Bytes`; pierwszy próg logów dostarczanych przez usługi (`937PEEG5P5VVDPCA` / `GHRXAWYBWDN7X39F`) ma tę samą stawkę |
| CloudWatch Logs, przechowywanie | 0,0324 | 0,03 | USD/GB-mies. | `4V9YKJHUP3C55Q2R` / `JRHJQ2UMPUB5K73A` |
| CloudWatch, alarm standardowy | 0,10 | 0,10 | USD/alarm-mies. | `VJ934U28PCG8EKRA` / `EVETVUGEN3MUTMXM` |
| ECR, przechowywanie obrazów | 0,10 | 0,10 | USD/GB-mies. | `KPPKF422KZMGD8DQ` / `KJC988R4J65BDMTQ`, `EUC1-TimedStorage-ByteHrs` |
| Interfejsowy punkt końcowy VPC, godzina | 0,012 | 0,01 | USD/h na strefę | `DZS88SBJ6FBS328N` / `EN2N5TATXE673A3B`, `EUC1-VpcEndpoint-Hours` |
| Interfejsowy punkt końcowy VPC, dane | 0,01 | 0,01 | USD/GB | `A9KSHYEX6TSFRHTW` / `DQYYEZBCWSW5XS2R` |

Reguły rozliczeń przyjęte w modelu:

- odczyt DynamoDB ostatecznie spójny (do 4 KB) = 0,5 RRU, zapis do 1 KB = 1 WRU, narzut 100 B na element;
- ładunek Data API jest liczony w jednostkach 32 KB na żądanie (żądanie z ładunkiem 35 KB to dwa żądania rozliczeniowe); cennik stosuje tę regułę osobno do danych wysłanych i odebranych, a model liczy tylko ładunek wysyłany, bo odpowiedzi transakcji (identyfikator, odległość, wynik jakości) są o rzędy wielkości mniejsze niż 32 KB;
- progi wolumenowe S3 Vectors (100 tys. i 10 mln wektorów) pochodzą ze strony cennika S3, bo plik oferty podaje tylko stawki.

---

## 2. Rekordy przechowywane

| Rekord | Klucze | Rozmiar (nazwa 23 znaki) |
| :--- | :--- | ---: |
| Metadane pliku (DynamoDB) | `PK = FILE#<nazwa>`, `SK = META` | 248 B + 100 B narzutu |
| Indeks zawartości (DynamoDB) | `PK = CHUNK#<c>`, `SK = FULL#<h>` | 211 B + 100 B narzutu |
| Roszczenie idempotencji po `Complete` (DynamoDB, TTL 14 dni) | `PK = EVENT#<zasobnik>/incoming/<nazwa>/<sequencer>`, `SK = EVENT` | 142 B + 100 B narzutu |
| JSON w S3, `metadata/<nazwa>.json` | `inserted` / `hash_duplicate` / `semantic_duplicate` / `replaced` | 298 / 320 / 344 / 344 B |
| Wektor w S3 Vectors | 512 × float32 + klucz + metadane | 2092 B |
| Wektor w Aurora (wiersz, HNSW, B-tree) | szacunek | 4608 B |
| Wiersz `dedup_decisions` | szacunek | 256 B |

Rekord `EVENT#` powstaje dla każdego pliku, także odrzuconego, i wygasa po `constants.IdempotencyTTL` = 14 dni; model liczy jego przechowywanie przez 14 dni jako koszt jednorazowy. Wiersz `dedup_decisions` powstaje dla każdego pliku, który dotarł do `ai-worker-fn`. Obiekt w `incoming/` jest usuwany po przetworzeniu, więc nie zajmuje miejsca na stałe.

---

## 3. Wywołania na jeden plik: model i kod

Tabela podaje liczby wywołań przyjęte w `build_scenarios()` dla czterech wyników. Kolumna „źródło w kodzie” wskazuje wywołania, z których wynika każda liczba.

| Wywołanie | nowy (`inserted`) | dokładna kopia (`hash_duplicate`) | podobny, odrzucony (`semantic_duplicate`) | podobny, lepszy (`replaced`) | Źródło w kodzie |
| :--- | :---: | :---: | :---: | :---: | :--- |
| S3 `PutObject` | 2 | 2 | 2 | 2 | zapis klienta do `incoming/` + `writeMetadata` (`metadata/<nazwa>.json`) |
| S3 `CopyObject` | 1 | 0 | 0 | 1 | `CopyToPayload` (`incoming/` → `payloads/`), tylko `accept_full` |
| S3 `GetObject` | 2 | 1 | 2 | 2 | `Download` w `gateway-fn` + `download_fileobj` w `ai-worker-fn` |
| S3 `HeadObject` | 1 | 0 | 1 | 1 | `download_fileobj` (s3transfer) sprawdza rozmiar przed pobraniem |
| S3 `DeleteObject` | 1 | 1 | 1 | 3 | `Delete` w `incoming/`; przy podmianie także obraz i JSON zastąpionego pliku (`RetireReplaced`) |
| DynamoDB odczyty | 1 | 2 | 1 | 2 | `QueryChunkCandidates`; `GetByChunkAndFull` po trafieniu fragmentu; `GetFileByName` przy podmianie |
| DynamoDB zapisy | 4 | 2 | 2 | 6 | `Claim` (`PutItem` warunkowy) + `Complete` (`UpdateItem`); `PutFileByName`, `PutChunkFull`; przy podmianie `DeleteFileByName`, `DeleteChunkFull` |
| Wiadomości SQS (incoming / semantic / results) | 1 / 1 / 1 | 1 / 0 / 0 | 1 / 1 / 1 | 1 / 1 / 1 | powiadomienie S3; `SendMessage` w `gateway-fn`; `send_message` w `ai-worker-fn` |
| Wywołania `gateway-fn` / `ai-worker-fn` | 2 / 1 | 1 / 0 | 2 / 1 | 2 / 1 | etap binarny i zapisy końcowe |
| Żądania Data API (w tym z wektorem) | 7 (2) | 0 | 7 (1) | 8 (2) | `resolve_once`: `BeginTransaction`, blokada, odczyt zapisanej decyzji, najbliższy sąsiad, `upsert` albo `FOR UPDATE` (+ `UPDATE` przy podmianie), zapis decyzji, `CommitTransaction` |
| Instrukcje SQL (`ExecuteStatement`) | 5 | 0 | 5 | 6 | jak wyżej, bez `Begin` i `Commit` |
| S3 Vectors: zapytanie / zapis / usunięcie | 1 / 1 / 0 | 0 | 1 / 0 / 0 | 1 / 1 / 1 | wariant S3 Vectors (bez transakcji) |

Sprawdzenie na atrapach: liczby wywołań bramy zliczono w tymczasowym teście pakietu `internal/lambdafn`, który uruchamia `HandleIncoming` i `HandleResults` na atrapach z `internal/storage/storagetest` dla każdego wyniku i odczytuje dziennik wywołań atrap; kod produkcyjny nie został zmieniony. Zapis wyniku: `results/finops/call_counts_lambdafn-aws-2026-12-18.txt`. Wszystkie liczby S3 (bez `HeadObject` i `GetObject` w `ai-worker-fn`), DynamoDB i `SendMessage` z tabeli zgadzają się z tym zapisem. Sekwencje Data API zgadzają się z kolejnością odpowiedzi kolejkowanych w `services/ai_worker/tests/test_data_api.py` (`botocore.stub.Stubber`): wstawienie 7, podmiana 8, odrzucenie 7 wywołań. `HeadObject` w `ai-worker-fn` wynika z biblioteki s3transfer (`download_fileobj` najpierw odczytuje rozmiar obiektu), której testy handlera nie obejmują, bo zastępują klienta S3 atrapą; plik powyżej 8 MiB jest pobierany częściami po 8 MiB (`s3_ai_gets`). Ścieżka Lambdy nie odczytuje rozmiaru zastępowanego pliku przez `HeadObject`; robiła to tylko wcześniejsza ścieżka CLI.

Model bazowy pomija ponowienia: `Release` roszczenia (wywoływane tylko po błędzie), odczyt roszczenia po konflikcie warunku i ponowne dostarczenie wiadomości.

---

## 4. Model

Oznaczenia: N_f = 1024 / s_MB – liczba plików na 1 GB wejścia; udziały wyników U = 1 − X − Y − Z, Y, X, Z; ρ – stosunek rozmiaru nowej wersji do zastępowanej przy podmianie.

**Koszt jednorazowy pliku o wyniku k** to suma kategorii:

- S3: (PUT + COPY) · c_PUT + (GET + HEAD) · c_GET;
- DynamoDB: odczyty · 0,5 · c_RRU + zapisy · c_WRU;
- SQS: wiadomości · (1 + 2 / b), gdzie b – liczba wiadomości na `ReceiveMessage` i `DeleteMessageBatch` (domyślnie 1, czyli `Send`, `Receive` i `Delete` na wiadomość);
- Lambda: GB-s · stawka architektury + wywołania · c_req / m, gdzie m – średnia liczba wiadomości w paczce ESM (domyślnie 1). GB-s = czas [s] · pamięć [MB] / 1024;
  - `gateway-fn` (512 MB, arm64): etap binarny 53,76 ms (+ pełny skrót 267,68 ms po trafieniu fragmentu), zapisy końcowe 188,40 ms (+ 459,95 ms przy podmianie);
  - `ai-worker-fn` (3008 MB, x86_64): 242,30 ms = wynik jakości 6,44 + osadzenie 211,58 + decyzja 24,27 ms;
  - oba czasy są dolną granicą (sekcja 5), a ich wpływ pokazuje przegląd ×1, ×2, ×4 w sekcji 7;
- Data API: żądania · ⌈ładunek / 32 KB⌉ · c_DataAPI. Żądanie z wektorem niesie literał 512 liczb w formacie `%.8f` (do 12 znaków na wymiar) i ok. 1 KB narzutu, razem 7170 B, czyli jedną jednostkę rozliczeniową;
- Aurora I/O: instrukcje SQL · 1 I/O · c_IO;
- Aurora ACU w czasie pracy: (ACU_akt − ACU_min) · 1 / f_h · c_ACU, gdzie ACU_akt = 1 i f_h = 3600 plików/h (założenie: jedna sekunda pracy bazy na plik);
- RDS Proxy (wariant z proxy): ta sama nadwyżka ACU · c_proxy oraz przesył wiadomości przez interfejsowy punkt końcowy SQS (2 KB na plik);
- S3 Vectors: zapytanie + dane przetworzone przy bieżącym rozmiarze indeksu + `PutVectors` (min. 128 KB) + `DeleteVectors`;
- CloudWatch Logs: wywołania · 1 KB · (c_ingest + c_storage · 14 / 30,44);
- rekord `EVENT#`: 242 B · c_DDB-storage · 14 / 30,44.

**Koszty stałe F [USD/mies.]:**

- wszystkie warianty: obraz `ai-worker-fn` w ECR (0,639 GiB, zmierzony rozmiar warstw po kompresji: 685 922 758 B) i trzy alarmy głębokości kolejek DLQ;
- warianty Aurora: sekret bazy w Secrets Manager i minimum ACU · 730 h · c_ACU;
- Aurora z auto-pauzą w miesiącu z napływem: wybudzenia · 300 s · ACU_akt · c_ACU (domyślnie 0 wybudzeń);
- wariant z RDS Proxy: max(ACU_min, minimum proxy) · 730 h · c_proxy oraz 2 interfejsowe punkty końcowe (SQS, Secrets Manager) × 2 strefy × 730 h; punkty końcowe S3 i DynamoDB są bramowe i bezpłatne.

**Przechowywanie:** S3 (obrazy przyjęte i JSON, z progami cenowymi), DynamoDB (rekordy `FILE#` i `CHUNK#` plików nowych), indeks wektorowy (Aurora: 4608 B na wektor + 256 B na decyzję; S3 Vectors: 2092 B na wektor).

**Progi opłacalności** (płaska stawka S3, warianty Aurora, koszt liniowy w wolumenie):

- jednorazowy narzut na 1 GB: I = N_f · Σ_k udział_k · c_k − N_f · c_PUT;
- miesięczna oszczędność netto na 1 GB: S = R_s · C_S3 − K_utrz, R_s = X + Y + Z/ρ, K_utrz – JSON, DynamoDB i indeks;
- wariant A (wsad V): ΔC_A(V, T) = V · (T · S − I) − T · F; V_min = F / S; T_A = V · I / (V · S − F);
- wariant B (napływ v GB/mies.): ΔC_B(v, T) = v · [T(T+1)/2 · S − T · I] − T · F.

Dla S3 Vectors opłata za dane przetworzone rośnie z rozmiarem indeksu, więc koszt nie jest liniowy; progi dla tego wariantu wyznacza symulacja miesiąc po miesiącu (wyszukiwanie na siatce logarytmicznej i bisekcja). Test `test_finops.py` sprawdza zgodność symulacji ze wzorami zamkniętymi dla wariantów Aurora w obu regionach.

---

## 5. Założenia

Wielkości, których nie da się ustalić bez wdrożenia, są parametrami wiersza poleceń. Ich wartości domyślne i wpływ (sekcja 7) podsumowuje tabela.

| Parametr | Wartość domyślna | Uzasadnienie | Opcja |
| :--- | ---: | :--- | :--- |
| Czasy funkcji Lambda | mediany lokalne (dolna granica) | `results/eval_meta/A/tables/stage_times_all_seeds.csv`, `ai_times_all_seeds.csv`; pomiary bramy CLI i serwera gRPC na laptopie | `--ai-ms` |
| Pamięć `gateway-fn` / `ai-worker-fn` | 512 / 3008 MB | `deploy/dedup_stack/config.py` | `--gw-memory-mb`, `--ai-memory-mb` |
| Udział zimnych startów `ai-worker-fn` | 0 (INIT 2820 ms) | INIT emulatora RIE (mediana z trzech startów) | `--cold-start-share` |
| Wiadomości na wywołanie / odbiór SQS | 1 / 1 | ruch rozproszony w czasie; ESM pozwala na paczki do 10 | `--msgs-per-invocation`, `--sqs-msgs-per-receive` |
| Puste odbiory long-pollingu | 0 / mies. | liczba odbiorów bez wiadomości zależy od mechanizmu odpytywania ESM, którego nie da się zmierzyć bez wdrożenia | `--sqs-empty-receives` |
| Logi na wywołanie | 1 KB | jeden wiersz `REPORT` i kilka wierszy zdarzeń | `--log-bytes` |
| Aktywność Aurory | 1 ACU, 3600 plików/h | jedna sekunda pracy bazy na plik | `--aurora-active-acu`, `--ingest-files-per-hour` |
| Wybudzenia Aurory z pauzy | 0 / mies. | wsad przetwarzany w jednym ciągu | `--pause-bursts` |
| Minimum rozliczeniowe RDS Proxy | 0 ACU | cennik nie podaje minimum dla Aurora Serverless v2 | `--proxy-min-acu` |
| Wywołania API Secrets Manager na plik | 0 | Data API korzysta z sekretu wskazanego w żądaniu; odczyty sekretu nie są liczone osobno (założenie) | – |

Czasy funkcji Lambda są dolną granicą, a koszt Lambdy obliczony z nich jest zaniżony. Mediany lokalne pomijają:

- pobranie obrazu z S3 (`GetObject`) w obu funkcjach: brama CLI czytała plik z dysku, a serwer gRPC dostawał bajty w strumieniu RPC;
- dekodowanie obrazu w `ai-worker-fn` w zakresie, w jakim nie mieści się w czasie wyniku jakości i osadzenia;
- opóźnienie sieciowe transakcji Data API: lokalny `resolve_ms` (24,27 ms) to transakcja na jednym połączeniu psycopg, a w Lambdzie ta sama decyzja to 7–8 kolejnych żądań HTTPS (przykładowo przy 15 ms na żądanie ok. 105 ms zamiast 24 ms, czyli ok. 1/3 więcej GB-s `ai-worker-fn`);
- zimny start (parametr osobny, domyślnie 0).

Pełny skrót SHA-256 (`FillHashes`), który ścieżka Lambdy liczy w etapie binarnym dla każdego pliku spoza duplikatów binarnych, w bramie CLI był częścią etapu `upload`, więc mieści się w czasie zapisów końcowych tej samej funkcji `gateway-fn` (ta sama pamięć i architektura); łączny czas bramy go obejmuje, inny jest tylko podział między wywołania. Przegląd w sekcji 7 mnoży czas `ai-worker-fn` i etapu binarnego `gateway-fn` ×2 i ×4.

---

## 6. Wyniki

### 6.1. Koszt jednorazowy na 1000 plików (scenariusz, miesiąc 1 wariantu A)

| Kategoria [USD/1000 plików], `eu-central-1` | Aurora, min. 0 ACU | Aurora, min. 0,5 ACU | Aurora + RDS Proxy | S3 Vectors |
| :--- | ---: | ---: | ---: | ---: |
| S3 (żądania) | 0,014575 | 0,014575 | 0,014575 | 0,014575 |
| DynamoDB (żądania) | 0,002383 | 0,002383 | 0,002383 | 0,002383 |
| SQS | 0,003000 | 0,003000 | 0,003000 | 0,003000 |
| Lambda `gateway-fn` | 0,002097 | 0,002097 | 0,002097 | 0,002097 |
| Lambda `ai-worker-fn` | 0,009047 | 0,009047 | 0,009047 | 0,009047 |
| RDS Data API | 0,002205 | 0,002205 | – | – |
| Aurora I/O | 0,000825 | 0,000825 | 0,000825 | – |
| Aurora ACU (aktywność) | 0,029167 | 0,014583 | 0,014583 | – |
| RDS Proxy (aktywność) | – | – | 0,001875 | – |
| S3 Vectors (żądania) | – | – | – | 0,015705 |
| CloudWatch Logs | 0,001538 | 0,001538 | 0,001538 | 0,001538 |
| pozostałe (punkty końcowe VPC, rekordy `EVENT#`) | 0,000032 | 0,000032 | 0,000046 | 0,000032 |
| **razem narzędzie** | **0,064867** | **0,050284** | **0,049968** | **0,048376** |
| razem narzędzie, `us-east-1` | 0,058435 | 0,045935 | 0,045674 | 0,045507 |
| baseline (1 `PutObject`), `eu-central-1` / `us-east-1` | 0,005400 / 0,005000 | | | |

Koszt na 1000 plików jednego wyniku (Aurora z auto-pauzą): nowy 0,083099, dokładna kopia 0,017097, podobny odrzucony 0,076174, podmiana 0,088406 USD w `eu-central-1` (0,074719 / 0,015834 / 0,068469 / 0,079647 USD w `us-east-1`). Duplikat binarny kończy się w `gateway-fn` i kosztuje ok. 3,2 razy więcej niż sam zapis do S3; plik, który dociera do `ai-worker-fn`, kosztuje 14–16 razy więcej. Największe składniki to aktywność Aurory (w wariancie z auto-pauzą), żądania S3 (dwa `PutObject` i `CopyObject` zamiast jednego `PutObject`) oraz czas `ai-worker-fn`. Rozkład kosztu przedstawia wykres W13 (`w13-koszt-1000-plikow-aws-2026-12-18`).

### 6.2. Koszty stałe [USD/mies.]

| Składnik | Aurora, min. 0 ACU | Aurora, min. 0,5 ACU | Aurora + RDS Proxy | S3 Vectors |
| :--- | ---: | ---: | ---: | ---: |
| ECR (obraz `ai-worker-fn`) | 0,0639 | 0,0639 | 0,0639 | 0,0639 |
| CloudWatch (3 alarmy DLQ) | 0,30 | 0,30 | 0,30 | 0,30 |
| Secrets Manager (sekret) | 0,40 | 0,40 | 0,40 | – |
| Aurora (minimum ACU) | – | 51,10 | 51,10 | – |
| RDS Proxy (minimum) | – | – | 6,57 | – |
| punkty końcowe VPC (godziny) | – | – | 35,04 | – |
| **razem `eu-central-1`** | **0,7639** | **51,8639** | **93,4739** | **0,3639** |
| razem `us-east-1` | 0,7639 | 44,5639 | 79,2389 | 0,3639 |

### 6.3. Progi i czasy zwrotu (scenariusz)

| Wielkość | Aurora, min. 0 ACU | Aurora, min. 0,5 ACU | Aurora + RDS Proxy | S3 Vectors |
| :--- | ---: | ---: | ---: | ---: |
| Wariant A, `eu-central-1`: zwrot dla 1000 GB [mies.] | 2,15 | nie w horyzoncie | nie w horyzoncie | 1,49 |
| Wariant A, `eu-central-1`: V_min [GB] | 63,16 | 4287,94 | 7728,12 | 29,87 |
| Wariant A, `eu-central-1`: V_A(12) [GB] | 76 | 4910 | 8840 | 34 |
| Wariant A, `eu-central-1`: bilans po 12 mies. [USD] | +111,62 | −495,61 | −994,80 | +124,23 |
| Wariant B, `eu-central-1`: zwrot przy 100 GB/mies. [mies.] | 4,59 | 87,80 | nie w horyzoncie (120 mies.) | 2,70 |
| Wariant B, `eu-central-1`: v_B(12) [GB/mies.] | 14,1 | 861,0 | 1548,5 | 5,9 |
| Wariant B, `eu-central-1`: bilans po 12 mies. [USD] | +55,95 | −550,08 | −1049,25 | +69,54 |
| Wariant A, `us-east-1`: zwrot dla 1000 GB [mies.] / V_min [GB] | 2,06 / 67,18 | – / 3919,22 | – / 6968,75 | 1,50 / 31,80 |
| Wariant B, `us-east-1`: zwrot [mies.] | 4,53 | 80,35 | nie w horyzoncie | 2,72 |

Wzory zamknięte dla `eu-central-1`: I = 0,024358 USD/GB (Aurora z auto-pauzą), 0,018384 (min. 0,5 ACU), 0,018255 (RDS Proxy); S = 0,012095 USD/GB-mies.; T_A = V · I / (V · S − F). W `us-east-1`: I = 0,021887 / 0,016767 / 0,016660 USD/GB, S = 0,011371 USD/GB-mies. Niższe stawki w `us-east-1` obniżają zarówno narzut, jak i oszczędność, więc czasy zwrotu różnią się między regionami o kilka procent, a koszty stałe wariantów z minimalną pojemnością – o ok. 14–15%. Kolejność wariantów jest w obu regionach ta sama.

Warianty bez kosztu stałego bazy (Aurora z auto-pauzą, S3 Vectors) zwracają się w ciągu kilku miesięcy już od kilkudziesięciu GB. Wariant z minimum 0,5 ACU wymaga wsadu ok. 4,3 TB, a wariant z RDS Proxy ok. 7,7 TB, bo stały koszt bazy, proxy i punktów końcowych VPC (51,86 i 93,47 USD/mies.) przewyższa oszczędność na przechowywaniu mniejszych zbiorów. Przebieg skumulowanego wyniku przedstawia wykres W11, a wolumen progowy w funkcji R – wykres W12.

### 6.4. Udziały zmierzone (`eu-central-1`, plik 2,5 MB)

Opcja `--from-eval` z trzema przebiegami trybu A (`2026-11-29_01-10-27_s7`, `_01-18-55_s11`, `_01-25-42_s13`) daje X = 4,54%, Y = 12,50%, Z = 3,10%, ρ = 1,290 i R_s = 19,45%. Średni rozmiar pliku ustawiono na 2,5 MB (`--size-mb 2.5`), bo pliki DISC2021 mają średnio 0,16 MB.

| Wielkość | Aurora, min. 0 ACU | Aurora, min. 0,5 ACU | Aurora + RDS Proxy | S3 Vectors |
| :--- | ---: | ---: | ---: | ---: |
| Koszt na 1000 plików [USD] | 0,074699 | 0,057685 | 0,057304 | 0,063922 |
| Wariant A: zwrot dla 1000 GB [mies.] | 7,55 | nie w horyzoncie | nie w horyzoncie | 5,58 |
| Wariant A: V_min [GB] | 168,87 | 11 465,69 | 20 664,53 | 78,09 |
| Wariant A: V_A(12) [GB] | 354 | 18 937 | 33 969 | 135 |
| Wariant B: zwrot przy 100 GB/mies. [mies.] | 14,96 | nie w horyzoncie | nie w horyzoncie | 10,92 |

Przy udziałach zmierzonych 80% plików jest nowych, więc większość plików przechodzi pełną ścieżkę z `ai-worker-fn`, a oszczędność na przechowywaniu jest ok. 2,7 razy mniejsza niż w scenariuszu. W wariancie S3 Vectors koszt na 1000 plików jest wyższy niż dla Aurory z minimum ACU, bo przy 80% nowych plików indeks jest większy, a opłata za dane przetworzone przez `QueryVectors` rośnie z jego rozmiarem. Udziały zmierzone opisują skład próby testowej DISC2021, a nie rzeczywistego strumienia plików.

---

## 7. Wrażliwość (scenariusz, `eu-central-1`)

**Udział duplikatów R = X + Y** (X = Y = R/2, Z = 0; `sweep_R_eu-central-1.csv`, wykres W12):

| R | V_min, Aurora min. 0 ACU [GB] | V_min, S3 Vectors [GB] | V_min, Aurora min. 0,5 ACU [GB] | T_A dla 1000 GB, Aurora min. 0 ACU [mies.] | T_A dla 1000 GB, S3 Vectors [mies.] |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0,10 | 350,6 | 156,0 | 23 805,5 | 21,44 | 12,58 |
| 0,20 | 164,0 | 75,9 | 11 134,8 | 7,41 | 5,18 |
| 0,30 | 107,0 | 50,1 | 7266,9 | 4,29 | 3,07 |
| 0,50 | 63,2 | 29,9 | 4287,9 | 2,15 | 1,49 |
| 0,70 | 44,8 | 21,3 | 3041,2 | 1,31 | 0,84 |

Dla R ≤ 0,11 wariant z auto-pauzą nie zwraca się w 12 miesięcy dla żadnego wolumenu (narzut I przekracza 12 · S); dla R = 0,12 wymaga wsadu ok. 4,4 TB.

**Pamięć `ai-worker-fn`** (czas trwania stały, `sweep_memory_eu-central-1.csv`):

| Pamięć [MB] | Lambda `ai-worker-fn` [USD/1000] | Aurora min. 0 ACU [USD/1000] | S3 Vectors [USD/1000] | T_A Aurora min. 0 ACU [mies.] | T_A S3 Vectors [mies.] |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1769 | 0,005382 | 0,061203 | 0,044711 | 2,02 | 1,36 |
| 3008 | 0,009047 | 0,064867 | 0,048376 | 2,15 | 1,49 |
| 10 240 | 0,030437 | 0,086258 | 0,069766 | 2,92 | 2,23 |

Model trzyma czas stały, więc koszt rośnie liniowo z pamięcią. W AWS Lambda większa pamięć daje proporcjonalnie więcej mocy CPU, więc czas osadzenia SSCD może się skrócić; wartość dla 10 240 MB jest górnym ograniczeniem.

**Założenia nieweryfikowalne bez wdrożenia** (`sweep_assumptions_eu-central-1.csv`, zwrot T_A dla 1000 GB):

| Parametr | Wartości | Skutek |
| :--- | :--- | :--- |
| Minimum rozliczeniowe RDS Proxy | 0 → 8 ACU | koszt stały wariantu z proxy 93,47 → 192,02 USD/mies. |
| Logi na wywołanie | 512 B / 1 KB / 4 KB | 0,0641 / 0,0649 / 0,0695 USD/1000 (Aurora z auto-pauzą); T_A 2,12 / 2,15 / 2,32 mies. |
| Wiadomości na wywołanie Lambdy | 1 → 10 | −0,00045 USD/1000 |
| Wiadomości na odbiór SQS | 1 → 10 | −0,0018 USD/1000; T_A 2,15 → 2,08 mies. |
| Zimne starty `ai-worker-fn` | 0 → 1% | +0,0010 USD/1000 |
| Wybudzenia Aurory z pauzy | 0 → 30 / mies. | +0,35 USD/mies.; T_B 4,59 → 4,92 mies. |
| Czas `ai-worker-fn` (dolna granica ×1 / ×2 / ×4) | 242,3 / 484,6 / 969,2 ms | 0,0649 / 0,0738 / 0,0916 USD/1000 (Aurora z auto-pauzą), 0,0484 / 0,0573 / 0,0751 (S3 Vectors); T_A 2,15 / 2,47 / 3,11 i 1,49 / 1,80 / 2,41 mies. |
| Czas etapu binarnego `gateway-fn` (×1 / ×2 / ×4) | 53,8 / 107,5 / 215,0 ms | 0,0649 / 0,0652 / 0,0659 USD/1000 (Aurora z auto-pauzą); T_A 2,15 / 2,16 / 2,19 mies. |
| Pliki na godzinę pracy Aurory | 1800 / 3600 / 7200 | 0,0940 / 0,0649 / 0,0503 USD/1000 (Aurora z auto-pauzą); T_A 3,20 / 2,15 / 1,62 mies.; S3 Vectors bez zmian |

Żadne z tych założeń nie zmienia kolejności wariantów. Na wynik najmocniej wpływają udział duplikatów R, czas pracy Aurory na plik (`--ingest-files-per-hour`), czas `ai-worker-fn` i koszt stały wariantów z minimalną pojemnością. Czterokrotnie dłuższy czas `ai-worker-fn` wydłuża zwrot wsadu 1000 GB o ok. 45% (Aurora z auto-pauzą) i 62% (S3 Vectors), ale warianty bez kosztu stałego bazy nadal zwracają się w ciągu kilku miesięcy (`us-east-1`: 3,09 i 2,48 mies.; udziały zmierzone: 10,94 i 8,55 mies.).

---

## 8. Pliki wyników

- `results/finops/report_eu-central-1-aws-2026-12-18.txt`, `report_us-east-1-aws-2026-12-18.txt` – raporty terminalowe (scenariusz),
- `results/finops/report_eu-central-1-measured-2.5mb-aws-2026-12-18.txt` – udziały zmierzone,
- `results/finops/<region>-aws-2026-12-18/` i `eu-central-1-measured-2.5mb-aws-2026-12-18/`: `koszt_1000_plikow_<region>.csv`, `sweep_R_<region>.csv`, `sweep_memory_<region>.csv`, `sweep_assumptions_<region>.csv`, `w11_ledger_<region>.csv`, `finops_meta_<region>.json` oraz wykresy W11, W12, W13 (PDF i PNG 300 DPI),
- `results/finops/call_counts_lambdafn-aws-2026-12-18.txt` – liczby wywołań zliczone na atrapach (sekcja 3).

Pliki bez sufiksu `aws-2026-12-18` (`report_eu-central-1.txt`, `results/finops/eu-central-1/` i pokrewne) zawierają wyniki modelu bramy CLI z lokalnym indeksem pgvector według cennika z 2026-11-22.

---

## 9. Uruchomienie

```bash
# scenariusz bazowy, region domyślny eu-central-1 (bez wykresów wystarczy biblioteka standardowa)
python -I scripts/finops/finops.py
python -I scripts/finops/finops.py --region us-east-1
# analizy wrażliwości i wykresy W11–W13 (matplotlib z venv ai_worker)
cd services/ai_worker
uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/finops/finops.py \
    --region eu-central-1 --sweep ../../results/finops/eu-central-1-aws-2026-12-18 --plot ../../results/finops/eu-central-1-aws-2026-12-18
# udziały zmierzone
uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/finops/finops.py \
    --from-eval ../../results/eval_meta/A/2026-11-29_01-10-27_s7/summary.json ../../results/eval_meta/A/2026-11-29_01-18-55_s11/summary.json \
    ../../results/eval_meta/A/2026-11-29_01-25-42_s13/summary.json --size-mb 2.5 \
    --sweep ../../results/finops/eu-central-1-measured-2.5mb-aws-2026-12-18 --plot ../../results/finops/eu-central-1-measured-2.5mb-aws-2026-12-18
# testy
uv run --with-requirements ../../scripts/requirements-tune.txt python -m pytest ../../scripts/finops
```

Pozostałe opcje: `--ai-memory-mb`, `--ai-arch`, `--ai-ms`, `--msgs-per-invocation`, `--sqs-msgs-per-receive`, `--sqs-empty-receives`, `--log-bytes`, `--cold-start-share`, `--proxy-min-acu`, `--pause-bursts`, `--ingest-files-per-hour`, `--aurora-active-acu`, `--s3v-batch`, `--similar-chunk-hit`, `--strong-reads`, `--ddb-free-tier`.

---

## 10. Źródła (data dostępu 2026-12-18)

1. AWS Price List API, pliki ofert `AWSLambda`, `AWSQueueService`, `AmazonS3`, `AmazonDynamoDB`, `AmazonRDS`, `AWSSecretsManager`, `AmazonCloudWatch`, `AmazonECR`, `AmazonVPC` dla regionów `eu-central-1` i `us-east-1`: https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/index.json
2. AWS Lambda Pricing: https://aws.amazon.com/lambda/pricing/
3. Amazon SQS Pricing: https://aws.amazon.com/sqs/pricing/
4. Amazon S3 Pricing (w tym S3 Vectors): https://aws.amazon.com/s3/pricing/
5. Amazon DynamoDB Pricing: https://aws.amazon.com/dynamodb/pricing/ oraz Item size calculations: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/CapacityUnitCalculations.html
6. Amazon Aurora Pricing (Serverless v2, Data API, RDS Proxy): https://aws.amazon.com/rds/aurora/pricing/ oraz Aurora Serverless v2 auto-pause: https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html
7. AWS Secrets Manager Pricing: https://aws.amazon.com/secrets-manager/pricing/
8. Amazon CloudWatch Pricing: https://aws.amazon.com/cloudwatch/pricing/
9. Amazon ECR Pricing: https://aws.amazon.com/ecr/pricing/
10. AWS PrivateLink Pricing: https://aws.amazon.com/privatelink/pricing/
