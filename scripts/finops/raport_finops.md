# Raport FinOps: model kosztów, macierz wywołań i próg rentowności deduplikacji przed zapisem do Amazon S3

Raport opisuje model finansowy zaimplementowany w `scripts/finops/finops.py` i jego wyniki. Model porównuje dwa przypadki:

- **baseline** – każdy plik trafia bezpośrednio do Amazon S3 (jedno `PutObject`, pełne przechowywanie),
- **narzędzie** – brama Go (`services/gateway`) z AI Workerem (`services/ai_worker`), indeksem wektorowym, DynamoDB i S3; liczba wywołań wynika z kodu bramy.

**Status liczb.** Wszystkie tabele poniżej są oznaczone jako *scenariusz* (udziały duplikatów przyjęte, nie zmierzone) albo *zmierzone* (udziały z przebiegu `eval_meta.ipynb`, opcja `--from-eval`). W chwili sporządzenia raportu (2026-11-22) przebiegi `eval_meta` nie zostały wykonane, więc raport zawiera wyłącznie scenariusze; sekcja 7 opisuje, jak uzupełnić wartości zmierzone. Region domyślny to **`eu-central-1`** (Frankfurt) – ten sam, który ustawiają brama (`DefaultAWSRegion`) i Docker Compose. Wyniki dla `us-east-1` podano dla porównania z wersją raportu z października 2026 r.

Scenariusz bazowy: X = 0,25 (duplikaty semantyczne odrzucone), Y = 0,25 (duplikaty binarne), Z = 0 (podmiany), średni plik 2,5 MB (409,6 pliku/GB), nazwa pliku 23 znaki, wariant A – 1000 GB jednorazowo, wariant B – 100 GB/mies., brak bezpłatnych 25 GB DynamoDB, odczyty ostatecznie spójne (0,5 RRU).

---

## 1. Cennik (on-demand, AWS Price List API, dostęp 2026-11-22)

Stawki pobrano z AWS Price List API (publikacja cennika 2026-11-20/21, stawki obowiązujące od 2026-11-01). Dla `us-east-1` wszystkie wartości są identyczne z wersją z 2026-10-25.

| Usługa / operacja | `eu-central-1` | `us-east-1` | Jednostka i reguła |
| :--- | ---: | ---: | :--- |
| S3 Standard, pierwsze 50 TB | 0,0245 | 0,023 | USD/GB-mies.; kolejne 450 TB: 0,0235 / 0,022; powyżej 500 TB: 0,0225 / 0,021 |
| S3 `PutObject` (PUT, COPY, POST, LIST) | 0,0054 | 0,005 | USD/1000 żądań |
| S3 `HeadObject` (GET i pozostałe) | 0,00043 | 0,0004 | USD/1000 żądań |
| S3 `DeleteObject` | 0 | 0 | bezpłatne |
| DynamoDB on-demand, zapis | 0,7625 | 0,625 | USD/mln WRU (zapis do 1 KB = 1 WRU) |
| DynamoDB on-demand, odczyt | 0,1525 | 0,125 | USD/mln RRU (odczyt ostatecznie spójny do 4 KB = 0,5 RRU) |
| DynamoDB, przechowywanie | 0,306 | 0,25 | USD/GB-mies. ponad 25 GB bezpłatnych (model domyślnie ich nie odlicza) |
| S3 Vectors, przechowywanie | 0,064 | 0,06 | USD/GB-mies. |
| S3 Vectors, `PutVectors` | 0,214 | 0,20 | USD/GB, minimum 128 KB na wywołanie |
| S3 Vectors, `QueryVectors` | 2,70 | 2,50 | USD/mln zapytań |
| S3 Vectors, dane przetworzone (do 100 tys. / 100 tys.–10 mln / powyżej) | 0,004285 / 0,002143 / 0,000429 | 0,004 / 0,002 / 0,0004 | USD/TB |
| S3 Vectors, pozostałe żądania (np. `DeleteVectors`) | 0,059 | 0,055 | USD/1000 żądań |
| Aurora PostgreSQL Serverless v2 (Standard) | 0,14 | 0,12 | USD/ACU-h |
| Aurora, przechowywanie / I/O | 0,119 / 0,22 | 0,10 / 0,20 | USD/GB-mies. / USD/mln I/O |
| RDS for PostgreSQL `db.t4g.micro`, Single-AZ | 0,019 | 0,016 | USD/h |
| RDS `gp3` | 0,137 | 0,115 | USD/GB-mies., minimum 20 GiB |

Brama w estymacie `estimated_monthly_savings_usd` (`analytics.Collector`) używa stałej 0,023 USD/GB (`S3StandardUSDPerGBMonth`), czyli stawki `us-east-1`. Skrypt liczy według regionu wybranego flagą `--region`.

---

## 2. Rekordy przechowywane na stałe

Brama zapisuje w tabeli DynamoDB (`ticket-hashes`) dwa elementy na każdy zapisany obraz (`DynamoStore.PutFileByName` i `DynamoStore.PutChunkFull` w `storage/dynamo.go`). Skrót całego pliku jest kluczem sortowania, a nie osobnym elementem.

| Rekord | Klucze | Rozmiar (nazwa 23 znaki) |
| :--- | :--- | ---: |
| Metadane pliku | `PK = FILE#<file_name>`, `SK = META` | 248 B + 100 B narzutu = 348 B |
| Indeks zawartości | `PK = CHUNK#<c>`, `SK = FULL#<h>` | 211 B + 100 B narzutu = 311 B |
| JSON w S3, `metadata/<file_name>.json` | `inserted` / `hash_duplicate` / `semantic_duplicate` / `replaced` | 298 / 320 / 344 / 344 B |
| Wektor w S3 Vectors | 512 × float32 + klucz + metadane | 2092 B |
| Wektor w PostgreSQL | wiersz + HNSW + B-tree (szacunek) | 4608 B |

Duplikaty odrzucone (X, Y) nie tworzą rekordów DynamoDB. Przy podmianie (`replaced`) `retireReplaced` usuwa rekordy starego pliku (`DeleteFileByName`, `DeleteChunkFull`) i jego JSON, więc liczba rekordów się nie zmienia.

---

## 3. Macierz wywołań na jeden plik

Każdy plik przechodzi przez `ChunkPipeline.Process` (`Query` dla `PK = CHUNK#<c>`, `Limit = 1`); tylko po trafieniu `FullHashPipeline.Process` liczy pełny skrót i wykonuje `GetItem` dla `CHUNK#<c>/FULL#<h>`. Plik, który nie jest duplikatem binarnym, trafia do AI Workera przez RPC `ProcessImageStream`. Zapis wykonują funkcje `processImage`, `uploadImage` i `retireReplaced` w `cmd/gateway/main.go`.

| Scenariusz (udział) | S3 PUT | S3 HEAD | S3 DELETE | DDB odczyty | DDB zapisy | gRPC | PG | USD/1000 plików `eu-central-1` | USD/1000 plików `us-east-1` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | ---: | ---: |
| Baseline | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0,005400 | 0,005000 |
| `inserted` (1 − X − Y − Z) | 2 (JSON + obraz) | 0 | 0 | 1 | 2 | 1 | 3 | 0,012401 | 0,011313 |
| `hash_duplicate` (Y) | 1 (JSON) | 0 | 0 | 2 | 0 | 0 | 0 | 0,005553 | 0,005125 |
| `semantic_duplicate`, status AI `duplicate_rejected` (X) | 1 (JSON) | 0 | 0 | 1 | 0 | 1 | 3 | 0,005476 | 0,005063 |
| `replaced` (Z) | 2 | 1 (`PayloadBytes`) | 2 | 2 (`Query`, `GetItem FILE#`) | 4 | 1 | 4 | 0,014432 | 0,013025 |

Brama wykonuje ponadto `FileNameMatchPipeline` jako pierwszy etap łańcucha (`main.go`, `dedup.NewDedupChain`): jeden `GetItem` dla `FILE#<file_name>` na plik, zawsze z decyzją `continue`. Domyślny profil modelu go nie liczy (tak jak wersja z października); flaga `--with-name-lookup` dolicza 0,5 RRU na plik, czyli ok. 0,076 USD na milion plików w `eu-central-1`.

Wniosek dla pojedynczego odrzucenia (`eu-central-1`, lokalny pgvector): odrzucenie duplikatu binarnego kosztuje dodatkowo 0,152 µUSD względem baseline (dwa odczyty DynamoDB; zapis JSON zastępuje zapis obrazu), a oszczędza 59,8 µUSD/mies. przechowywania pliku 2,5 MB, czyli zwraca się po 1,86 h; odrzucenie duplikatu semantycznego – po 0,93 h. Głównym kosztem jednorazowym jest narzut na plikach unikalnych: dodatkowy JSON i dwa `PutItem` (+7,0 µUSD na plik).

---

## 4. Model matematyczny

Oznaczenia: N_f = 1024 / s_MB – liczba plików na 1 GB wejścia; U = 1 − X − Y − Z; ρ – stosunek rozmiaru nowej wersji do zastępowanej przy podmianie (`--z-size-ratio`, domyślnie 1; przy `--from-eval` liczony z `size_bytes` i `retire_bytes` zdarzeń `replaced`).

- Udział wolumenu, który nie zajmuje S3: **R_s = X + Y + Z/ρ** (plik podmieniający jest zapisywany, a usuwana jest wersja o rozmiarze s/ρ; przy ρ = 1 daje to X + Y + Z).
- Jednorazowy narzut API na 1 GB: I = N_f · Σ_k udział_k · c_k − N_f · c_put.
- Miesięczna oszczędność netto na 1 GB: S = R_s · C_S3 − K_utrz, gdzie K_utrz obejmuje JSON w S3, rekordy DynamoDB i (dla backendów chmurowych) wektory.
- Wariant A (wsad V, potem bez zapisów, koszt stały F): ΔC_A(V, T) = V · (T · S − I) − T · F; V_min = F / S; T_A = V · I / (V · S − F), dla F = 0: T_A = I / S.
- Wariant B (napływ v GB/mies.): ΔC_B(v, T) = v · [T(T+1)/2 · S − T · I] − T · F.

Dla scenariusza bazowego w `eu-central-1`: I = 0,001457 USD/GB, R_s · C_S3 = 0,012250 USD/GB-mies., K_utrz = 0,000041 USD/GB-mies., S = 0,012209 USD/GB-mies., T_A = 0,119 mies. (ok. 3,6 dnia). Test `test_finops.py` sprawdza zgodność symulacji miesiąc po miesiącu z tymi wzorami.

---

## 5. Porównanie backendów wektorowych (scenariusz, `eu-central-1`)

| Wielkość | lokalny PostgreSQL + pgvector | S3 Vectors (`batch=1`) | S3 Vectors (`batch=60`) | Aurora Serverless v2, min. 0 ACU | RDS `db.t4g.micro` | Aurora Serverless v2, min. 0,5 ACU |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Koszt stały F [USD/mies.] | 0 | 0 | 0 | 0 | 13,87 + 2,74 `gp3` | 51,10 |
| API baseline dla 1000 GB [USD] | 2,2118 | 2,2118 | 2,2118 | 2,2118 | 2,2118 | 2,2118 |
| API bramy (S3 + DynamoDB) dla 1000 GB [USD] | 3,6691 | 3,6691 | 3,6691 | 3,6691 | 3,6691 | 3,6691 |
| Jednorazowy koszt warstwy wektorowej [USD] | 0 | 6,4329 | 1,1721 | 12,1494 | 0 | 6,1761 |
| Utrzymanie po wsadzie 1000 GB [USD/mies.] | 12,29 | 12,32 | 12,32 | 12,40 | 28,90 | 63,50 |
| Baseline S3 dla 1000 GB [USD/mies.] | 24,50 | 24,50 | 24,50 | 24,50 | 24,50 | 24,50 |
| Wariant A: V_min [GB] | każdy | każdy | każdy | każdy | 1360,52 | 4221,74 |
| Wariant A: zwrot dla 1000 GB [mies.] | 0,12 | 0,65 | 0,22 | 1,12 | nie w horyzoncie | nie w horyzoncie |
| Wariant A: bilans po 12 mies. [USD] | +145,05 | +138,31 | +143,57 | +131,64 | −54,27 | −475,59 |
| Wariant B (100 GB/mies.): zwrot [mies.] | 0,12 | 0,63 | 0,20 | 1,62 | 26,44 | 84,70 |
| Wariant B: bilans po 12 mies. [USD] | +93,48 | +85,56 | +91,87 | +78,08 | −105,84 | −527,95 |

Te same wielkości dla `us-east-1` (wersja z października): zwrot w wariancie A 0,11 / 0,64 / 0,21 / 1,03 mies., w wariancie B 0,11 / 0,62 / 0,19 / 1,53 / 23,61 / 77,17 mies.; V_min dla RDS 1219,28 GB i dla Aurory 0,5 ACU 3849,56 GB. Wyższe stawki we Frankfurcie wydłużają zwrot o kilka procent, ale nie zmieniają kolejności backendów.

Minimalny jednorazowy wsad V, który zwraca się po M miesiącach (`eu-central-1`, scenariusz):

| Backend | M = 1 | M = 3 | M = 6 | M = 12 | M = 24 | M = 36 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| lokalny pgvector, S3 Vectors | każdy | każdy | każdy | każdy | każdy | każdy |
| Aurora, min. 0 ACU | – | każdy | każdy | każdy | każdy | każdy |
| Aurora, min. 0,5 ACU | 11 430 | 5345 | 4718 | 4456 | 4336 | 4297 |
| RDS `db.t4g.micro` | 1545 | 1417 | 1388 | 1374 | 1367 | 1365 |

---

## 6. Wrażliwość (scenariusz, `eu-central-1`)

Pliki CSV: `results/finops/eu-central-1/sweep_R_eu-central-1.csv` (R = X + Y + Z od 0,01 do 0,8, X = Y = R/2, Z = 0) i `sweep_local_fixed_eu-central-1.csv`. Wykres W12 (`w12-wolumen-progowy.pdf`) pokazuje wolumen progowy dla zwrotu w 12 miesięcy.

| R | S dla 1000 GB [USD/mies.] | T_A, lokalny pgvector [mies.] | T_A, S3 Vectors [mies.] | V_min dla RDS [GB] |
| ---: | ---: | ---: | ---: | ---: |
| 0,06 | 1,395 | 1,93 | 10,62 | 11 908 |
| 0,10 | 2,378 | 1,09 | 5,88 | 6985 |
| 0,20 | 4,836 | 0,48 | 2,56 | 3435 |
| 0,30 | 7,293 | 0,28 | 1,49 | 2277 |
| 0,50 | 12,209 | 0,12 | 0,65 | 1361 |
| 0,70 | 17,124 | 0,05 | 0,29 | 970 |

Poprzednia wersja raportu liczyła tę tabelę przy stałym narzucie I ze scenariusza bazowego. Narzut zależy jednak od udziału plików unikalnych U = 1 − R (każdy plik unikalny dodaje JSON i dwa `PutItem`), więc przy małym R czasy zwrotu były zaniżone (np. dla R = 0,10 podawano 0,83 mies. zamiast ok. 1,04 mies. w `us-east-1`). Obecne wartości pochodzą z pełnej symulacji.

Od jakiego R zwrot w 12 miesięcy następuje dla dowolnego wolumenu (F = 0): lokalny pgvector od R = 0,02, S3 Vectors od R = 0,06, Aurora z auto-pauzą od R = 0,08.

Koszt stały wariantu lokalnego. Model przyjmuje domyślnie F = 0, czyli pomija koszt maszyny z PostgreSQL i AI Workerem. Wpływ tego założenia (wsad 1000 GB, napływ 100 GB/mies.):

| F [USD/mies.] | T_A [mies.] | T_B [mies.] | V_min [GB] | V_A(12) [GB] |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 0,12 | 0,12 | każdy | każdy |
| 5 | 0,20 | 7,42 | 409,5 | 413,7 |
| 10 | 0,66 | 15,61 | 819,1 | 827,3 |
| 20 | nie w horyzoncie | 32,01 | 1638,2 | 1654,6 |

Wariant lokalny jest więc najtańszy tylko wtedy, gdy maszyna z AI Workerem i PostgreSQL i tak działa w organizacji. Przy osobnej maszynie za 10–20 USD/mies. próg opłacalności zbliża się do progu RDS `db.t4g.micro`.

---

## 7. Wyniki dla udziałów zmierzonych

Opcja `--from-eval` wczytuje `finops_inputs` z jednego lub kilku plików `summary.json` zapisanych przez `eval_meta.ipynb` (tryb A) i ustawia X = udział `semantic_duplicate`, Y = udział `hash_duplicate`, Z = udział `replaced`, średni rozmiar pliku oraz ρ (suma `size_bytes` / suma `retire_bytes` dla podmian). Przy kilku plikach udziały są ważone liczbą plików.

```bash
cd services/ai_worker
uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/finops/finops.py \
    --from-eval ../../results/eval_meta/A/<przebieg_s7>/summary.json ../../results/eval_meta/A/<przebieg_s11>/summary.json ../../results/eval_meta/A/<przebieg_s13>/summary.json \
    --sweep ../../results/finops/eu-central-1-measured --plot ../../results/finops/eu-central-1-measured
```

Udziały zmierzone opisują skład próby testowej DISC2021 (1000 referencji, 200 kopii binarnych, 200 zapytań z odpowiednikiem, 200 obrazów rozpraszających), a nie rzeczywistego strumienia plików; służą do sprawdzenia modelu na danych z bramy, a scenariusze – do oceny opłacalności. Raport terminalowy oznacza źródło parametrów w nagłówku sekcji [1] („scenariusz” albo „zmierzone: …”).

---

## 8. Uruchomienie

```bash
# scenariusz bazowy, region domyślny eu-central-1
python -I scripts/finops/finops.py
# cennik us-east-1 (liczby z wersji z października 2026)
python -I scripts/finops/finops.py --region us-east-1
# S3 Vectors z paczkowaniem 60 wektorów, podmiany z nowymi wersjami o 30% większymi
python -I scripts/finops/finops.py --s3v-batch 60 -x 0.20 -y 0.25 -z 0.05 --z-size-ratio 1.3
# analiza wrażliwości i wykresy W11, W12 (wymaga matplotlib)
uv run --project services/ai_worker --with-requirements scripts/requirements-tune.txt \
    python scripts/finops/finops.py --sweep results/finops/eu-central-1 --plot results/finops/eu-central-1
# testy
python -m pytest scripts/finops/test_finops.py
```

---

## 9. Źródła (data dostępu 2026-11-22)

1. AWS Price List API, usługi `AmazonS3` (S3 Standard, żądania, S3 Vectors), `AmazonDynamoDB`, `AmazonRDS` (Aurora PostgreSQL Serverless v2, RDS for PostgreSQL, `gp3`), regiony `eu-central-1` i `us-east-1`; wersje cennika 20261121172919 (S3), 20261111153612 (DynamoDB), 20261120224619 (RDS).
2. Amazon S3 Pricing: https://aws.amazon.com/s3/pricing/
3. Amazon DynamoDB Pricing: https://aws.amazon.com/dynamodb/pricing/ oraz Item size calculations: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/CapacityUnitCalculations.html
4. Amazon Aurora Pricing: https://aws.amazon.com/rds/aurora/pricing/ oraz Aurora Serverless v2 auto-pause: https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html
5. Amazon RDS for PostgreSQL Pricing: https://aws.amazon.com/rds/postgresql/pricing/
6. Amazon S3 Vectors API (`PutVectors`, `QueryVectors`, `DeleteVectors`): https://docs.aws.amazon.com/AmazonS3/latest/API/API_Operations_Amazon_S3_Vectors.html
