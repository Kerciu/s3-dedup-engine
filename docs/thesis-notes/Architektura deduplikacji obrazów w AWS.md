# Dwie funkcje, trzy kolejki, jedna transakcja decyzji

Rekomendowane wdrożenie produkcyjne wygląda tak: obraz trafia do `incoming/` w Amazon S3. Powiadomienie `s3:ObjectCreated:*` z filtrem prefiksu trafia do standardowej kolejki SQS z DLQ. Z kolejki korzysta funkcja Lambda `gateway-fn`, która przejmuje rolę bramy w Go (warstwa binarna w DynamoDB). Pliki bez trafienia binarnego trafiają drugą kolejką do funkcji `ai-worker-fn`, uruchamianej z obrazu kontenera z modelem SSCD i wskaźnikiem InfoGain. Ta funkcja rozstrzyga decyzję w Aurora PostgreSQL Serverless v2 z pgvector przez RDS Data API, w tej samej transakcji z `pg_advisory_xact_lock(74821001)` i `SELECT ... FOR UPDATE`, którą opisują rozdziały 3–4. Status wraca trzecią kolejką do `gateway-fn`, a ta wykonuje zapisy końcowe. Dzięki temu algorytm z pracy nie zmienia się, funkcje Lambda działają poza VPC bez NAT, a koszt bezczynności spada niemal do opłaty za przechowywanie. Aurora wspiera skalowanie do 0 ACU, a Data API nie wymaga sieci VPC po stronie wywołującego ([Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html), [RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html)). Pierwotny pomysł „Lambda orkiestrator → proxy Lambda → SageMaker/Fargate” ma jedno zbędne ogniwo: synchroniczne wywoływanie jednej funkcji Lambda przez drugą AWS opisuje jako antywzorzec ([AWS Compute Blog](https://aws.amazon.com/blogs/compute/operating-lambda-anti-patterns-in-event-driven-architectures-part-3)). Stały endpoint SageMaker albo zadanie Fargate kosztuje natomiast od ok. 36 do 149 USD miesięcznie bez ruchu (stawki us-east-1). Najciekawszy kompromis dotyczy indeksu wektorowego. Amazon S3 Vectors jest tańszy i dostępny w eu-central-1, ale nie ma transakcji ani zapisów warunkowych, więc szeregowanie decyzji trzeba odtworzyć blokadą dzierżawy w DynamoDB albo kolejką FIFO z jedną grupą wiadomości. Szacunkowy koszt zmienny pliku zaakceptowanego wynosi ok. 0,06 USD na tysiąc plików. Dominują w nim obliczenia `ai-worker-fn` i żądania S3, a obszar `incoming/` dokłada jedno żądanie klasy PUT na plik. Liczby te łączą stawki eu-central-1 z rozdziału 5.4 pracy ze stawkami us-east-1, a stawki frankfurckie dla Lambda, SQS i Data API trzeba pobrać przez Price List API.

## Stos Docker Compose zostaje środowiskiem testowym

Praca opisuje dziś bramę CLI w Go i AI Workera w Pythonie, połączonych gRPC i uruchamianych z PostgreSQL oraz LocalStack w Docker Compose. Rozdział 5.3 zaznacza, że czasy operacji S3 i DynamoDB pochodzą z emulacji. Podsumowanie wymienia przeniesienie analizy do chmury jako pierwszy kierunek rozwoju, łącznie z wyborem między analizą przed zapisem a obszarem tymczasowym z powiadomieniami do SQS. Nowy rozdział powinien domknąć ten wątek i powiedzieć wprost, że stos lokalny jest **wyłącznie środowiskiem referencyjnym i testowym**, a wdrożenie produkcyjne ma inną topologię przy tym samym algorytmie decyzji.

Największa zmiana semantyczna dotyczy momentu decyzji. Brama CLI zwraca decyzję dla każdego pliku przed zapisem docelowym. W chmurze klient kończy pracę po udanym `PutObject` do `incoming/`, a decyzja zapada asynchronicznie. Klient widzi ją pośrednio jako `metadata/<file_name>.json` albo obiekt w `payloads/`. S3 dostarcza powiadomienia „co najmniej raz”, zwykle w ciągu sekund, czasem po minucie lub dłużej ([S3 Event Notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html)). Opóźnienie od zapisu do decyzji należy więc opisywać jako rozkład, a nie stałą.

| Środowisko referencyjne (rozdz. 3–4) | Wdrożenie w AWS | Uzasadnienie zmiany |
|---|---|---|
| Brama CLI w Go, `errgroup` z `--workers` (domyślnie 10) | Funkcja `gateway-fn` (Go, pakiet zip) z dwoma mapowaniami źródła zdarzeń SQS | Współbieżność ustala mapowanie źródła zdarzeń (ESM), a nie proces CLI |
| Strumień gRPC `ProcessImageStream` z bramy do AI Workera | Wiadomość SQS z kluczem S3; obraz czytany przez `GetObject` | Limit 6 MB ładunku synchronicznego i 1 MiB wiadomości SQS ([Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html), [SQS quotas](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/quotas-messages.html)) |
| AI Worker (Python, `ThreadPoolExecutor`, 4 wątki) | Funkcja `ai-worker-fn` z obrazu kontenera (SSCD, InfoGain) | Brak kosztu bezczynności, natywna integracja z SQS |
| PostgreSQL `pgvector/pgvector:pg16` w kontenerze | Aurora PostgreSQL Serverless v2, pgvector 0.8.2, min. 0 ACU | Ten sam SQL (`<=>`, HNSW, blokada doradcza) |
| S3 i DynamoDB w LocalStack 3.7 | Amazon S3 i DynamoDB w eu-central-1 | Bez zmian w kluczach `payloads/`, `metadata/`, `CHUNK#`, `FILE#` |
| Synchroniczny wynik w terminalu | Asynchroniczny wynik w `metadata/` | Potok zdarzeniowy z gwarancją „co najmniej raz” |

## Dwie funkcje i trzy kolejki zastępują wywołanie gRPC

### Każdy element ma jedno zadanie

Przepływ pokazują rysunek TikZ i wersja Mermaid poniżej. Obraz zapisany pod `incoming/<file_name>` (krok 1) wywołuje powiadomienie do standardowej kolejki `dedup-incoming` (krok 2). Wzorzec S3 → SQS → Lambda pozwala funkcji pobierać pracę „we własnym tempie”, a AWS dodaje kolejkę właśnie dla odporności na błędy ([AWS Architecture Blog](https://aws.amazon.com/blogs/architecture/get-started-with-amazon-s3-event-driven-design-patterns)). Kolejka musi być standardowa, bo **S3 nie obsługuje kolejek FIFO jako celu powiadomień**, a dotarcie do FIFO wymaga EventBridge ([S3 notification destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)).

`gateway-fn` (krok 3) zakłada rekord idempotencji, czyta obiekt i wykonuje warstwę binarną z rozdziału 3.3: `Query CHUNK#<c>`, a przy trafieniu `GetItem` z pełnym skrótem (kroki 4–5). Duplikat binarny kończy ścieżkę bez modelu. Pozostałe pliki trafiają do kolejki `dedup-semantic` (krok 6), którą konsumuje `ai-worker-fn` (krok 7). Ta funkcja czyta obraz z S3 (krok 8), liczy wektor SSCD i InfoGain, a następnie przez Data API wykonuje transakcję decyzji (krok 9). Status `inserted`, `duplicate_rejected` albo `replaced` razem z `existing_image_key` wysyła do `dedup-results` (krok 10). `gateway-fn` odbiera go drugim mapowaniem (krok 11) i mapuje na `accept_full`, `soft_dedup` albo `accept_full` z `ReplaceExisting`. Potem wykonuje zapisy końcowe: `CopyObject` do `payloads/`, `PutObject` do `metadata/`, rekordy DynamoDB, `retireReplaced` i `DeleteObject` w `incoming/` (krok 12).

Przeniesienie obiektu to w S3 kopia i usunięcie źródła. `CopyObject` jest atomowe do 5 GB i działa po stronie serwera, a **żądania DELETE są bezpłatne** ([S3 copy-object](https://docs.aws.amazon.com/AmazonS3/latest/userguide/copy-object.html), [S3 pricing](https://aws.amazon.com/s3/pricing/)). Od grudnia 2020 r. S3 zapewnia silną spójność odczytu po zapisie, więc funkcja zawsze odczyta obiekt, którego dotyczy powiadomienie ([What's New 2020](https://aws.amazon.com/about-aws/whats-new/2020/12/amazon-s3-now-delivers-strong-read-after-write-consistency-automatically-for-all-applications)).

### Proxy Lambda nie wnosi niczego poza drugim rachunkiem

AWS wymienia w antywzorcach architektur zdarzeniowych dwa przypadki pasujące do pomysłu „orkiestrator → proxy Lambda”. Pierwszy to „Lambda as orchestrator”, czyli logika przepływu w kodzie funkcji. Drugi to funkcje Lambda wywołujące inne funkcje Lambda. Wywołujący płaci wtedy za czas oczekiwania, obsługa błędów jest trudniejsza, dostępność ogranicza najwolniejsza funkcja, a współbieżność obu funkcji trzeba dopasowywać. Zalecane rozwiązanie to kolejka SQS między funkcjami albo Step Functions ([AWS Compute Blog](https://aws.amazon.com/blogs/compute/operating-lambda-anti-patterns-in-event-driven-architectures-part-3)). Jeśli model działa w SageMaker, funkcja pośrednicząca tylko przekazuje `InvokeEndpoint`, co orkiestrator może zrobić sam. Gdyby model działał w samej funkcji pośredniczącej, byłoby to właśnie synchroniczne wywołanie Lambda → Lambda. Przewodnik Lambda dodaje, że przy obciążeniach intensywnie obliczeniowych Lambda „może nie być odpowiednia”, i zaleca wtedy ECS lub Batch ([Lambda + Step Functions](https://docs.aws.amazon.com/lambda/latest/dg/with-step-functions.html)). Przy SSCD (153,8 ms na CPU laptopa) ten argument jest słaby, ale recenzent może go podnieść, więc rozdział powinien na niego odpowiedzieć pomiarem.

Rozważono też połączenie obu ról w jednej funkcji. Odrzucono je z trzech powodów. Warstwa binarna w Go potrzebuje niewiele pamięci, a model ok. 3 GB, więc jedna funkcja płaciłaby za 3 GB także przy duplikatach binarnych. Osobna kolejka `dedup-semantic` pozwala ograniczyć współbieżność etapu, który trzyma blokadę w Aurora, bez spowalniania warstwy binarnej. Podział odpowiada też granicy komponentów z rozdziału 3, więc tekst rozdziałów 3–4 pozostaje aktualny. Kosztem są dwie dodatkowe kolejki i dłuższa ścieżka, co dokłada kilka żądań SQS na plik.

### Step Functions i funkcje trwałe jako opisane alternatywy

Step Functions Standard kosztuje 0,025 USD za tysiąc przejść stanów, a Express 1 USD za milion żądań plus 0,00001667 USD za GB-s ([Step Functions pricing](https://aws.amazon.com/step-functions/pricing)). Przy ok. 8 przejściach na obraz wariant Standard dałby ok. 200 USD na milion obrazów (wyliczenie własne, us-east-1), więc nie opłaca się przy przepływie trwającym poniżej minuty. Funkcje trwałe Lambda (GA 2 grudnia 2025 r.) zapisują punkty kontrolne i odtwarzają przebieg z pominięciem wykonanych kroków. Działają z mapowaniem SQS, ale cała ich egzekucja jest wtedy ograniczona do 15 minut, a środowiska uruchomieniowe to Python 3.13/3.14 i Node.js 22/24 ([What's New](https://aws.amazon.com/about-aws/whats-new/2025/12/lambda-durable-multi-step-applications-ai-workflows), [durable functions + ESM](https://docs.aws.amazon.com/lambda/latest/dg/durable-invoking-esm.html)). Dostępności w eu-central-1 nie potwierdzono, więc w pracy wystarczy jeden akapit o tej alternatywie.

### Diagram architektury (TikZ)

Fragment skompilowano `pdflatex` w klasie `article` (A4, marginesy 2,5 cm). Szerokość rysunku wynosi ok. 14,5 cm. W preambule wystarczy `\usetikzlibrary{positioning, arrows.meta, fit, backgrounds, shapes}`.

```latex
\begin{figure}[htbp]
\centering
\begin{tikzpicture}[
  font=\footnotesize,
  >={Stealth[length=2mm]},
  svc/.style={draw, rounded corners=2pt, align=center, minimum height=10mm,
              text width=20mm, fill=white},
  fn/.style={svc, fill=orange!12, text width=22mm},
  queue/.style={svc, fill=violet!10, text width=23mm},
  store/.style={svc, fill=green!10},
  db/.style={draw, cylinder, shape border rotate=90, aspect=0.18, align=center,
             minimum height=13mm, text width=19mm, fill=blue!8},
  aux/.style={svc, fill=gray!10, dashed},
  num/.style={circle, draw, fill=white, inner sep=0.5pt, minimum size=3.6mm,
              font=\scriptsize\bfseries},
  flow/.style={->, thick},
  side/.style={->, dashed, gray!60!black}
]
% ---------------- wezly ----------------
\node[svc, fill=gray!5, text width=15mm] (client) at (-0.2,-2.6)
  {Klient\\(aplikacja\\lub skrypt)};
\node[store, minimum height=28mm] (s3) at (2.8,-2.6)
  {\textbf{Amazon S3}\\[3pt]\texttt{incoming/}\\\texttt{payloads/}\\\texttt{metadata/}};
\node[queue] (qin) at (5.6,0) {SQS\\\texttt{dedup-incoming}};
\node[aux, text width=12mm, minimum height=6mm] (dlq) at (5.6,1.35) {DLQ};
\node[fn] (gw) at (8.6,0) {Lambda\\\texttt{gateway-fn}\\(Go)};
\node[store, text width=22mm] (ddb) at (12.2,0) {DynamoDB\\\texttt{CHUNK\#}, \texttt{FILE\#},\\\texttt{IDEMP\#}};
\node[queue] (qsem) at (7.3,-2.6) {SQS\\\texttt{dedup-semantic}\\(+ DLQ)};
\node[queue] (qres) at (9.9,-2.6) {SQS\\\texttt{dedup-results}\\(+ DLQ)};
\node[aux, text width=14mm] (sm) at (12.4,-2.6) {Secrets\\Manager};
\node[fn, text width=27mm] (ai) at (8.6,-5.2)
  {Lambda\\\texttt{ai-worker-fn}\\(obraz kontenera,\\SSCD i InfoGain)};
\node[svc, fill=blue!4] (dapi) at (12.2,-5.2) {RDS Data API\\(HTTPS)};
\node[db] (aur) at (12.2,-7.75) {Aurora PostgreSQL\\Serverless v2\\+ pgvector};
\node[aux] (ecr) at (8.6,-7.55) {Amazon ECR\\(obraz funkcji)};
\node[aux, text width=22mm] (cw) at (2.8,-6.9) {CloudWatch\\(logi, metryki,\\alarmy DLQ)};
% ---------------- grupy ----------------
\begin{scope}[on background layer]
  \node[draw, dashed, rounded corners, fill=blue!3, inner xsep=2.5mm, inner ysep=5mm,
        fit=(aur),
        label={[font=\scriptsize, anchor=north west]north west:VPC}] (vpc) {};
  \node[draw, thick, rounded corners, inner sep=3mm, fit=(s3)(dlq)(ddb)(vpc)(cw)(ecr),
        label={[font=\small\bfseries, anchor=south west]north west:Region eu-central-1}]
        (region) {};
\end{scope}
% ---------------- przeplyw ----------------
\coordinate (xa) at (7.6,0);   % strzalka 12
\coordinate (xb) at (7.85,0);  % strzalka 4
\coordinate (xc) at (8.15,0);  % strzalki 6 i 7
\coordinate (xd) at (9.25,0);  % strzalki 10 i 11
% 1: zapis do incoming/
\draw[flow] (client) -- node[num, above=1pt] {1} (s3);
% 2: powiadomienie S3 -> SQS
\draw[flow] (s3.north) |- node[num, pos=0.75, above=1pt] {2} (qin.west);
\draw[side] (qin) -- (dlq);
% 3: ESM -> gateway-fn
\draw[flow] (qin) -- node[num, above=1pt] {3} (gw);
% 4: odczyt obiektu z incoming/
\draw[flow] ([yshift=11mm]s3.east) -- (xb |- {(0,-1.5)})
  node[num, pos=0.5, above=1pt] {4} -- (gw.south -| xb);
% 5: indeks binarny i rekord idempotencji
\draw[flow, <->] (gw) -- node[num, above=1pt] {5} (ddb);
% 6: wiadomosc do etapu semantycznego
\draw[flow] (gw.south -| xc) -- node[num, right=1pt] {6} (qsem.north -| xc);
% 7: ESM -> ai-worker-fn
\draw[flow] (qsem.south -| xc) -- node[num, left=1pt] {7} (ai.north -| xc);
% 8: odczyt obrazu przez ai-worker-fn
\draw[flow] (ai.west) -- (2.8,-5.2) node[num, pos=0.45, above=1pt] {8} -- (s3.south);
% 9: transakcja decyzji
\draw[flow, <->] (ai) -- node[num, above=1pt] {9} (dapi);
\draw[flow, <->] (dapi) -- (aur);
\draw[side] (dapi) -- (sm);
% 10: status decyzji
\draw[flow] (ai.north -| xd) -- node[num, right=1pt] {10} (qres.south -| xd);
% 11: ESM -> gateway-fn (finalizacja)
\draw[flow] (qres.north -| xd) -- node[num, right=1pt] {11} (gw.south -| xd);
% 12: zapisy koncowe
\draw[flow] (gw.south -| xa) -- (xa |- {(0,-1.85)}) -- node[num, pos=0.7, below=1pt] {12}
  ([yshift=7.5mm]s3.east);
\draw[side] (ecr) -- (ai);
\end{tikzpicture}
\caption{Architektura docelowa wdrożenia w regionie eu-central-1. Numery oznaczają
kolejność przepływu: 1 -- zapis obiektu pod prefiksem \texttt{incoming/};
2 -- powiadomienie \texttt{s3:ObjectCreated:*} do kolejki; 3, 7, 11 -- wywołania
funkcji przez mapowanie źródła zdarzeń SQS; 4, 8 -- odczyt obrazu; 5 -- indeks
duplikatów binarnych i rekord idempotencji; 6 -- przekazanie do etapu semantycznego;
9 -- transakcja decyzji z blokadą doradczą; 10 -- status AI Workera; 12 -- zapisy
końcowe w S3 i DynamoDB oraz usunięcie obiektu z \texttt{incoming/}. Klaster
Aurora działa w podsieciach prywatnych VPC w dwóch strefach dostępności, a funkcje
Lambda pozostają poza VPC. Linie przerywane oznaczają zależności pomocnicze. Opracowanie własne.}
\label{fig:aws-architektura}
\end{figure}
```

### Szybki podgląd (Mermaid)

```mermaid
flowchart LR
  C["Klient"]
  subgraph R["Region eu-central-1"]
    S3[("S3: incoming/ payloads/ metadata/")]
    Q1[["SQS dedup-incoming + DLQ"]]
    GW["Lambda gateway-fn (Go)"]
    DDB[("DynamoDB CHUNK# FILE# IDEMP#")]
    Q2[["SQS dedup-semantic + DLQ"]]
    AI["Lambda ai-worker-fn (kontener: SSCD, InfoGain)"]
    Q3[["SQS dedup-results + DLQ"]]
    API["RDS Data API"]
    SM["Secrets Manager"]
    subgraph V["VPC, podsieci prywatne"]
      AUR[("Aurora PostgreSQL Serverless v2 + pgvector")]
    end
  end
  C -->|"1 PUT incoming/"| S3
  S3 -->|"2 ObjectCreated"| Q1
  Q1 -->|"3 ESM"| GW
  S3 -->|"4 GetObject"| GW
  GW <-->|"5 indeks binarny"| DDB
  GW -->|"6 SendMessage"| Q2
  Q2 -->|"7 ESM"| AI
  S3 -->|"8 GetObject"| AI
  AI <-->|"9 transakcja decyzji"| API
  API <--> AUR
  API -.-> SM
  AI -->|"10 status"| Q3
  Q3 -->|"11 ESM"| GW
  GW -->|"12 Copy/Put/Delete + DynamoDB"| S3
```

## Potok „co najmniej raz” potrzebuje klucza z `sequencer`, nie z `messageId`

### Filtr `incoming/` zapobiega pętli

AWS ostrzega, że powiadomienie zapisujące do tego samego zasobnika „może spowodować pętlę wykonania”. Jako zabezpieczenie zaleca dwa zasobniki albo wyzwalacz ograniczony do prefiksu obiektów przychodzących ([S3 Event Notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html)). Konfiguracja `prefix=incoming/` z subskrypcją wyłącznie `ObjectCreated` realizuje ten drugi wariant. Zapisy do `payloads/` i `metadata/` nie wywołują potoku, a usunięcia z `incoming/` nie są subskrybowane. Drugą warstwą ochrony jest wykrywanie pętli rekurencyjnych w Lambda. Łańcuch zostaje zatrzymany po ok. 16 wywołaniach, a S3 jest obsługiwane od października 2024 r. ([Lambda recursion](https://docs.aws.amazon.com/lambda/latest/dg/invocation-recursion.html)). Reguła Lifecycle na `incoming/` usuwa obiekty po wiadomościach, które utknęły w DLQ. Za wygaśnięcie i za czas przechowywania wygasłego obiektu AWS nie pobiera opłat ([S3 Lifecycle](https://docs.aws.amazon.com/AmazonS3/latest/userguide/lifecycle-expire-general-considerations.html)). Okres wygaśnięcia powinien przekraczać retencję DLQ powiększoną o czas na ręczny redrive.

### Parametry kolejek i mapowań

| Parametr | Wartość proponowana | Podstawa |
|---|---|---|
| Typ kolejki `dedup-incoming` | standardowa | S3 nie obsługuje celu FIFO ([S3 destinations](https://docs.aws.amazon.com/AmazonS3/latest/userguide/notification-how-to-event-types-and-destinations.html)) |
| Limit czasu widoczności | ≥ 6 × limit czasu funkcji + `MaximumBatchingWindowInSeconds` | [Lambda SQS ESM](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html) |
| Limit czasu `ai-worker-fn` | ok. 60 s (zimny start + wybudzenie Aurora 15–30 s + wnioskowanie); kolejka ≥ 360 s | [Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html) |
| `maxReceiveCount` | 5 | AWS zaleca co najmniej 5 ([Lambda SQS ESM](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)) |
| Retencja | źródło 4 dni (domyślnie), DLQ 14 dni (maksimum) | DLQ ma mieć dłuższą retencję niż źródło ([SQS DLQ](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html)) |
| Odpowiedź częściowa | `ReportBatchItemFailures` | bez niej błąd jednego obrazu zwraca cały wsad ([SQS error handling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html)) |
| Rozmiar wsadu | 1–10, okno 0–5 s | wsad > 10 wymaga okna ≥ 1 s ([Lambda SQS ESM](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)) |
| Maksymalna współbieżność ESM `dedup-semantic` | 2–5 | zakres 2–1000; współbieżność zastrzeżona ≥ suma maksimów wszystkich ESM funkcji ([SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html)) |

Standardowe mapowanie startuje od 5 równoległych wywołań i dodaje do 300 na minutę, maksymalnie 1250 ([SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html)). To dużo więcej, niż potrzeba. Ustawienie maksymalnej współbieżności chroni więc Aurora, a nie przyspiesza skalowania. `gateway-fn` ma dwa mapowania (`dedup-incoming` i `dedup-results`), więc jej współbieżność zastrzeżona musi pokryć sumę obu maksimów. Przy ESM SQS AWS zaleca też co najmniej 5 współbieżnych wykonań, żeby ograniczyć dławienie ([Lambda SQS ESM](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)).

### Idempotencja na trzech poziomach

S3 może dostarczyć to samo powiadomienie dwukrotnie. Duplikaty mają wtedy ten sam klucz, `versionId`, operację i `sequencer`, a większy `sequencer` dla tego samego klucza oznacza zdarzenie późniejsze ([AWS Storage Blog](https://aws.amazon.com/blogs/storage/manage-event-ordering-and-duplicate-events-with-amazon-s3-event-notifications)). Zduplikowane powiadomienie trafia do SQS jako osobna wiadomość z nowym `messageId`. Kluczem idempotencji musi więc być `bucket/key/sequencer` (albo `versionId` przy włączonym wersjonowaniu), a nie `messageId`, który dokumentacja Powertools podaje jako przykład. Powertools for AWS Lambda trzyma rekordy w DynamoDB ze statusami `INPROGRESS`/`COMPLETE`/`EXPIRED`, domyślnie wygasa je po godzinie i pozwala wskazać klucz wyrażeniem JMESPath. `register_lambda_context` uwalnia rekord `INPROGRESS` po przekroczeniu czasu funkcji ([Powertools Idempotency](https://docs.aws.amazon.com/powertools/python/latest/utilities/idempotency/)). Dla `gateway-fn` w Go trzeba ten mechanizm odtworzyć zapisem warunkowym `IDEMP#`, bo Powertools dotyczy tu Pythona.

Druga warstwa to klucze domenowe. Zapis `CHUNK#<c>/FULL#<h>` z `attribute_not_exists(PK)` jest idempotentny. Rekord musi jednak przechowywać `file_name`, inaczej ponowienie tego samego pliku zostanie uznane za duplikat binarny samego siebie (wniosek własny).

Trzecia warstwa wymaga zmiany projektowej i dotyczy etapu semantycznego. Jeśli `ai-worker-fn` zatwierdzi transakcję, a przed `SendMessage` przekroczy czas, ponowienie znajdzie w indeksie własny wektor w odległości 0. Zależnie od tego, czy zapytanie kNN wyklucza ten sam `image_key`, może wtedy zwrócić `duplicate_rejected` dla pliku, którego obraz nigdy nie trafił do `payloads/`. Rozdział 3.4.2 pracy wspomina, że `INSERT ... ON CONFLICT` nie gwarantuje nowego wiersza przy ponownym użyciu `image_key`, ale nie rozstrzyga tego przypadku. W wersji produkcyjnej status decyzji powinien być zapisywany **w tej samej transakcji PostgreSQL** (np. tabela `decisions(file_name, sequencer, status, existing_image_key)`), a każda transakcja powinna zaczynać się od odczytu tej tabeli. Ponowienie zwraca wtedy pierwotny status bez ponownego rozstrzygania. To wniosek z analizy, a nie zalecenie AWS, i należy go opisać jako element projektu, nie istniejącego kodu.

Kolejność zapisów końcowych realizuje zasadę „jeden punkt zatwierdzenia na końcu”. Najpierw idempotentne `CopyObject` i `PutObject`, potem warunkowe rekordy DynamoDB jako punkt zatwierdzenia, następnie `retireReplaced` i na końcu `DeleteObject` w `incoming/`. Ponowienie po kroku kopiowania powtarza go bez skutków ubocznych. Osierocone obiekty w `payloads/` mogą powstać tylko wtedy, gdy wiadomość skończy w DLQ, i wtedy usuwa je zadanie uzgadniające. Ta kolejność różni się od lokalnej (JSON przed obrazem, rozdz. 3.4.3), co trzeba w rozdziale nazwać wprost.

### Diagram sekwencji jednego zdarzenia (TikZ)

```latex
\begin{figure}[htbp]
\centering
\begin{tikzpicture}[
  font=\scriptsize,
  >={Stealth[length=1.8mm]},
  head/.style={draw, rounded corners=2pt, fill=gray!8, align=center,
               minimum width=21mm, minimum height=8mm, font=\footnotesize},
  life/.style={densely dashed, gray},
  msg/.style={->},
  ret/.style={->, densely dotted},
  frame/.style={draw, gray!70!black},
  tag/.style={draw, fill=white, font=\scriptsize\bfseries, inner sep=1.5pt,
              anchor=north west},
  guard/.style={font=\scriptsize\itshape, anchor=north west, inner sep=1.5pt}
]
% ---- uczestnicy ----
\def\xS{0}     \def\xQ{2.55}  \def\xG{5.1}
\def\xD{7.65}  \def\xA{10.2}  \def\xP{12.75}
\def\yEnd{-14.7}
\foreach \x/\n/\t in {\xS/s3/{Amazon S3},
                      \xQ/sqs/{Amazon SQS\\(3 kolejki)},
                      \xG/gw/{\texttt{gateway-fn}},
                      \xD/ddb/{DynamoDB},
                      \xA/ai/{\texttt{ai-worker-fn}},
                      \xP/db/{Aurora\\(Data API)}} {
  \node[head] (\n) at (\x,0) {\t};
  \draw[life] (\n.south) -- (\x,\yEnd);
}
% ---- komunikat: \m{od}{do}{y}{etykieta}, odpowiedz: \mr{...} ----
\newcommand{\m}[4]{\draw[msg] (#1,#3) -- node[above=0pt, inner sep=1pt] {#4} (#2,#3);}
\newcommand{\mr}[4]{\draw[ret] (#1,#3) -- node[above=0pt, inner sep=1pt] {#4} (#2,#3);}
% etap 1: brama, warstwa binarna
\m{\xS}{\xQ}{-1.0}{ObjectCreated}
\m{\xQ}{\xG}{-1.6}{wsad (ESM)}
\m{\xG}{\xD}{-2.2}{PutItem \texttt{IDEMP\#} (warunkowo)}
\m{\xG}{\xS}{-2.8}{GetObject \texttt{incoming/}}
\m{\xG}{\xD}{-3.4}{Query \texttt{CHUNK\#}, GetItem \texttt{FULL\#}}
\draw[frame] (1.9,-3.75) rectangle (9.7,-4.4);
\node[tag] at (1.9,-3.75) {alt};
\node[guard] at (5.2,-3.75) {[brak duplikatu binarnego]};
\m{\xG}{\xQ}{-4.2}{SendMessage}
% etap 2: AI Worker
\m{\xQ}{\xA}{-4.9}{wsad (ESM) z kolejki \texttt{dedup-semantic}}
\m{\xA}{\xS}{-5.5}{GetObject \texttt{incoming/<file\_name>}}
\draw[msg] (\xA,-5.8) -- ++(0.5,0) -- ++(0,-0.4) -- (\xA,-6.2);
\node[anchor=west, align=left] at (\xA+0.55,-6.0) {SSCD (512 wym.), InfoGain};
\draw[frame] (9.6,-6.5) rectangle (13.75,-9.4);
\node[tag] at (9.6,-6.5) {tx};
\m{\xA}{\xP}{-6.95}{BeginTransaction}
\mr{\xP}{\xA}{-7.4}{\texttt{transactionId}}
\m{\xA}{\xP}{-7.85}{\texttt{pg\_advisory\_xact\_lock}}
\m{\xA}{\xP}{-8.3}{kNN \texttt{<=>}, \texttt{FOR UPDATE}}
\m{\xA}{\xP}{-8.75}{INSERT / UPDATE}
\m{\xA}{\xP}{-9.2}{CommitTransaction}
\m{\xA}{\xQ}{-9.9}{SendMessage: status, \texttt{existing\_image\_key}}
% etap 3: finalizacja w bramie
\m{\xQ}{\xG}{-10.5}{wsad (ESM) z kolejki \texttt{dedup-results}}
\draw[frame] (-0.6,-10.8) rectangle (7.3,-11.45);
\node[tag] at (-0.6,-10.8) {opt};
\node[guard] at (5.2,-10.8) {[\texttt{accept\_full}]};
\m{\xG}{\xS}{-11.25}{CopyObject \texttt{payloads/}}
\m{\xG}{\xS}{-11.85}{PutObject \texttt{metadata/}}
\m{\xG}{\xD}{-12.45}{PutItem \texttt{FILE\#}, \texttt{CHUNK\#}}
\draw[frame] (-0.6,-12.75) rectangle (10.0,-13.4);
\node[tag] at (-0.6,-12.75) {opt};
\node[guard] at (7.75,-12.75) {[\texttt{ReplaceExisting}]};
\m{\xG}{\xS}{-13.2}{DeleteObject (stara wersja)}
\m{\xG}{\xD}{-13.2}{DeleteItem}
\m{\xG}{\xS}{-13.85}{DeleteObject \texttt{incoming/}}
\m{\xG}{\xD}{-14.45}{UpdateItem \texttt{IDEMP\#}}
\end{tikzpicture}
\caption{Sekwencja obsługi jednego zdarzenia w architekturze docelowej. Ramka
\textbf{alt} obejmuje krok pomijany dla duplikatu binarnego (brama przechodzi wtedy od
razu do zapisu \texttt{metadata/}), ramka \textbf{tx} sekcję krytyczną pod blokadą
doradczą wykonaną w jednej transakcji Data API, a ramki \textbf{opt} kroki warunkowe.
Opracowanie własne.}
\label{fig:aws-sekwencja}
\end{figure}
```

Rysunek ma ok. 15 cm wysokości i najlepiej zająć mu osobną stronę (`[p]`). Jego układ (uczestnicy, ramki `opt`) celowo nawiązuje do rysunku 3.3 z pracy, żeby czytelnik mógł porównać sekwencję lokalną z chmurową.

## Lambda z obrazem kontenera jest tańsza od stałego endpointu przy ruchu skokowym

Model SSCD (ResNet-50, ok. 95 MB wag, tylko CPU) mieści się w limitach Lambda z dużym zapasem. Pamięć wynosi od 128 MB do 10 240 MB, przy 1769 MB funkcja ma odpowiednik jednego vCPU, obraz kontenera może mieć 10 GB, a od 2020 r. maksimum to 6 vCPU ([Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html), [What's New 2020](https://aws.amazon.com/about-aws/whats-new/2020/12/aws-lambda-supports-10gb-memory-6-vcpu-cores-lambda-functions)). Model należy umieścić w samym obrazie, bo według AWS daje to najmniejsze opóźnienie w porównaniu z pobieraniem z S3 lub EFS ([AWS Compute Blog](https://aws.amazon.com/blogs/compute/choosing-between-storage-mechanisms-for-ml-inferencing-with-aws-lambda)). Najsłabszym punktem jest zimny start (import PyTorch i ładowanie wag). SnapStart dla obrazów kontenerów obsługuje bazowe obrazy AWS z Pythonem 3.12–3.14 na x86_64 i arm64 i skraca start „z kilku sekund do poniżej sekundy”. Nie łączy się jednak z provisioned concurrency, EFS ani pamięcią tymczasową powyżej 512 MB, a połączenia z bazą trzeba odtwarzać w hookach po przywróceniu ([AWS Compute Blog](https://aws.amazon.com/blogs/compute/get-started-with-aws-lambda-snapstart-for-container-images/)). Data API nie utrzymuje połączeń, więc to ograniczenie przestaje mieć znaczenie (wniosek własny). Daty ogłoszenia SnapStart dla kontenerów się różnią: strona What's New podaje 2 września 2026 r. (ścieżka URL wskazuje lipiec), a wpis na Compute Blog 6 października 2026 r. Funkcja jest dostępna we wszystkich regionach komercyjnych oprócz Nowej Zelandii i Tajpej ([What's New](https://aws.amazon.com/about-aws/whats-new/2026/07/aws-lambda-snapstart-container/)).

| Wariant | Koszt bezczynności | Zimny start / wybudzenie | Ograniczenia istotne dla SSCD | Ocena |
|---|---|---|---|---|
| **Lambda, obraz kontenera (+ opcjonalnie SnapStart)** | 0 USD; cache SnapStart ok. 11,9 USD/mies. przy 3 GB (wyliczenie z [Lambda pricing](https://aws.amazon.com/lambda/pricing/), us-east-1) | sekundy; z SnapStart poniżej sekundy | 6 MB ładunku synchronicznego; obraz przez klucz S3 | **wariant bazowy** |
| Lambda Managed Instances | 3 instancje domyślnie + 15% opłaty (np. 3 × m7g.xlarge ≈ 411 USD/mies., wyliczenie z [Lambda pricing](https://aws.amazon.com/lambda/pricing/)) | brak (instancje stale aktywne) | handler musi być wielowątkowo bezpieczny; od czerwca 2026 r. także we Frankfurcie ([LMI](https://docs.aws.amazon.com/lambda/latest/dg/lambda-managed-instances.html), [What's New 2026-06](https://aws.amazon.com/about-aws/whats-new/2026/06/aws-lambda-managed-instances-region-expansion/)) | dla stałego, dużego ruchu |
| SageMaker Serverless Inference | 0 USD | brak udokumentowanego czasu; metryka `OverheadLatency` | 1–6 GB, brak GPU, **brak konfiguracji VPC**, 4 MB ładunku, 60 s na `/invocations` ([Serverless](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints.html), [Invoke](https://docs.aws.amazon.com/sagemaker/latest/dg/serverless-endpoints-invoke.html)) | dodatkowe wywołanie bez zysku funkcjonalnego |
| SageMaker Asynchronous Inference | 0 USD przy skalowaniu do zera | skalowanie od zera trwa minuty | wejście i wyjście przez S3, SNS, do 1 GB i 1 h ([Async](https://docs.aws.amazon.com/sagemaker/latest/dg/async-inference.html)) | wynik wymaga kolejnego konsumenta |
| SageMaker real-time | ml.c5.xlarge 0,204 USD/h ≈ 149 USD/mies. ([SageMaker pricing](https://aws.amazon.com/sagemaker/ai/pricing/)) | przy skali do zera kilka minut błędów ([scale to zero](https://docs.aws.amazon.com/sagemaker/latest/dg/endpoint-auto-scaling-zero-instances.html)) | standard MLOps (rejestr modeli, warianty) | ścieżka rozwoju, nie wariant bazowy |
| ECS Fargate (CPU) | min. 1 zadanie 1 vCPU/2 GB ≈ 36 USD/mies. x86, ≈ 28,8 USD ARM (wyliczenie z [Fargate pricing](https://aws.amazon.com/fargate/pricing/)) | przy skali do zera: alarm ≥ 1 min + start zadania + pobranie obrazu | brak GPU; skalowanie „backlog per task” wymaga min. 1 zadania ([ECS queue scaling](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/service-autoscaling-queue.html)) | gdy `services/ai_worker` ma działać bez zmian |

Przy ruchu skokowym i niskim średnim decyduje koszt bezczynności. Szacunek dla Lambda: 3072 MB × 0,5 s = 1,5 GB-s × 0,0000166667 USD ≈ 0,025 USD na tysiąc obrazów (us-east-1). Czas 0,5 s jest założeniem, bo pomiar 153,8 ms pochodzi z laptopa. Przy ok. 1,7 vCPU należy spodziewać się kilkuset milisekund. Notatki nie zawierają opublikowanego benchmarku ResNet-50 na Lambda, więc rozdział powinien podać zmierzone `Init Duration` i `Duration` z CloudWatch dla 1769, 3008 i 10 240 MB. Fargate jest uzasadniony w jednym przypadku: gdy kontener `services/ai_worker` ma zostać wdrożony bez zmian jako długotrwały konsument SQS. Wtedy jednak trzeba uruchomić w nim pętlę pobierania wiadomości zamiast serwera gRPC. SageMaker pozostaje drogą rozwoju, gdy dojdzie cykl życia modelu.

## Transakcja PostgreSQL czy blokada dzierżawy: główny kompromis rozdziału

### Aurora zachowuje algorytm bez zmian

Najnowsze wersje podrzędne Aurora PostgreSQL (18.4/18.6, 17.10/17.11, 16.14/16.15) zawierają **pgvector 0.8.2** ([Aurora extensions](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html)), więc HNSW, `vector_cosine_ops` i operator `<=>` przenoszą się bez zmian. Serverless v2 skaluje się do 0 ACU od wersji 16.3/15.7/14.12/13.15. Wybudzenie trwa ok. 15 s, a po przerwie dłuższej niż 24 h 30 s lub więcej. Domyślny czas bezczynności przed wstrzymaniem to 300 s, a każde żądanie Data API budzi instancję. **Każde otwarte połączenie, także bezczynne, oraz podłączony RDS Proxy blokują wstrzymanie**, i to bez komunikatu o błędzie ([Aurora auto-pause](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html)). Stawki us-east-1 to 0,12 USD/ACU-h (Standard) i 0,156 USD/ACU-h (I/O-Optimized). Przechowywanie kosztuje 0,10 i 0,225 USD/GB-mies., a I/O 0,20 USD za milion w wariancie Standard ([Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/)). Minimum 0,5 ACU usuwa opóźnienie wybudzenia za ok. 43,80 USD/mies. (wyliczenie, us-east-1). Ten sam rząd wielkości opisuje tabela 5.6 pracy dla eu-central-1.

### Data API kontra RDS Proxy

RDS Proxy **nie przypina połączenia przy transakcyjnych blokadach doradczych** (`pg_advisory_xact_lock`). Przypina je natomiast przy blokadach sesyjnych, `PREPARE`/`EXECUTE`, `SET` poza `SET LOCAL` w transakcji, `set_config(..., true)`, tabelach tymczasowych i kursorach ([RDS Proxy pinning](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy-pinning.html)). Transakcja z rozdziału 3.5.2 jest więc z proxy zgodna, o ile sterownik Psycopg nie przygotowuje instrukcji po stronie serwera, a ewentualne ustawienie `hnsw.ef_search` odbywa się przez `SET LOCAL`. Oba warunki trzeba sprawdzić w kodzie. Proxy musi jednak działać w VPC bazy i nie może być publicznie dostępne ([RDS Proxy](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/rds-proxy.html)). Wymusza to umieszczenie `ai-worker-fn` w VPC i blokuje automatyczne wstrzymanie klastra. Opis kosztów jednego użytkownika podaje dla Serverless v2 **minimalną opłatę za 8 ACU** i ok. 10 USD dziennie w Tokio ([DEV.to](https://dev.to/aws-builders/caught-in-a-cost-optimization-trap-aurora-serverless-v2-with-rds-proxy-2mng)). To źródło wtórne, a oficjalna strona cennika nie pokazała stawek ([RDS Proxy pricing](https://aws.amazon.com/rds/proxy/pricing/)).

Data API działa przez HTTPS bez trwałego połączenia, korzysta z poświadczeń w Secrets Manager i jest dostępne we Frankfurcie dla Aurora PostgreSQL 16.1+, 17.4+ i 18.3+ ([Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html), [Data API regions](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Concepts.Aurora_Fea_Regions_DB-eng.Feature.Data_API.html)). Działa tylko na instancji zapisującej, nie obsługuje klas T, a odpowiedź ograniczają do 1 MiB ([Data API limitations](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.limitations.html)). Kosztuje 0,35 USD za milion żądań do 32 KB ([Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/)). Typy parametrów Data API nie obejmują `vector`, więc wektor 512-wymiarowy przekazuje się jako tekst `'[...]'` z rzutowaniem `:emb::vector`. Taki parametr ma ok. 5–6 KB i mieści się w jednej jednostce 32 KB. Zapytanie powinno zwracać tylko identyfikatory, ocenę i odległość, bez wektora. To wnioski, bo żaden dokument AWS nie opisuje pgvector przez Data API. Transakcja Data API (`BeginTransaction` → `ExecuteStatement` z `transactionId` → `CommitTransaction`) powinna trzymać blokadę doradczą przez całą sekcję krytyczną, ale **nie znaleziono dokumentu, który to potwierdza**. Każde wywołanie jest osobnym żądaniem HTTPS, więc sekcja krytyczna wydłuża się do ok. 5–6 żądań. Przepustowość decyzji pod globalną blokadą wynosi wtedy co najwyżej 1/T_sekcji. Tego nie zmierzono.

### S3 Vectors: tani magazyn bez transakcji

S3 Vectors jest ogólnie dostępny od 2 grudnia 2025 r. i działa w eu-central-1 (`s3vectors.eu-central-1.api.aws`) ([What's New](https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-s3-vectors-generally-available), [regiony](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-regions-quotas.html)). Obsługuje metryki `cosine` i `euclidean`, typ `float32` i 1–4096 wymiarów ([CreateIndex](https://docs.aws.amazon.com/AmazonS3/latest/API/API_S3VectorBuckets_CreateIndex.html)). Jeden indeks przyjmuje do 1000 żądań zapisu na sekundę, 2500 wektorów/s i 500 wektorów na wywołanie `PutVectors` ([limity](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-limitations.html)). Zapytania „ciepłe” trwają ok. 100 ms, a „zimne” poniżej sekundy ([best practices](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors-best-practices.html)). Zapisy są **silnie spójne**, ale API ogranicza się do `PutVectors`, `GetVectors`, `ListVectors`, `QueryVectors` i `DeleteVectors`, **bez transakcji i zapisów warunkowych** ([S3 Vectors](https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors.html)). AWS Database Blog z maja 2026 r. zaleca pgvector, gdy potrzebna jest silna spójność i ACID, a S3 Vectors przy akceptowalnej spójności ostatecznej. Podaje też pojedyncze milisekundy dla pgvector wobec 100–500 ms dla ścieżki Lambda + S3 Vectors ([AWS Database Blog](https://aws.amazon.com/blogs/database/query-billion-scale-vectors-with-sql-integrating-amazon-s3-vectors-and-aurora-postgresql/)). Cennik us-east-1: PUT 0,20 USD za logiczny GB z **minimum 128 KB na żądanie PUT**, przechowywanie 0,06 USD/GB-mies., zapytania 2,50 USD za milion ([S3 pricing](https://aws.amazon.com/s3/pricing/)). Pojedyncze wstawienie kosztuje więc ok. 0,0000256 USD (128 KB × 0,20 USD/GB). To ponad 10 razy więcej niż sześć żądań Data API, choć nadal są to ułamki centa.

### Dlaczego sama spójność nie wystarcza

Silna spójność odczytu po zapisie pomaga tylko wtedy, gdy wywołanie B odpytuje indeks **po** zakończeniu zapisu A. Weźmy dwa obrazy A i B, d(A,B) < 0,60, przetwarzane równolegle. Oba odpytują indeks przed zapisem drugiego, oba nie znajdują sąsiada i oba dostają `inserted`, więc grupa ma dwóch reprezentantów. Relacja progowa nie jest przechodnia: przy d(A,C) < 0,6, d(B,C) < 0,6 i d(A,B) ≥ 0,6 wynik zależy od kolejności. Szeregowanie czyni go więc deterministycznym dla danej kolejności, ale nie niezależnym od niej. To samo ograniczenie praca opisuje w podsumowaniu, więc rozdział chmurowy powinien do niego odesłać.

### Dwa sposoby szeregowania bez bazy transakcyjnej

**Blokada dzierżawy w DynamoDB** odpowiada bezpośrednio `pg_advisory_xact_lock(74821001)`. Pojedynczy element `LOCK#dedup` jest przejmowany warunkowym `UpdateItem` z `attribute_not_exists(LockID) OR ExpiresAt < :now` i zwalniany z warunkiem `OwnerID = :me` w `finally`. Po awarii posiadacza blokada wygasa po czasie dzierżawy. AWS ostrzega przed rozjazdem zegarów przy krótkich dzierżawach i przed blokowaniem innych procesów do wygaśnięcia ([DynamoDB distributed locking](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/BestPractices_DistributedLocking.html), [DynamoDB lock client](https://aws.amazon.com/blogs/database/building-distributed-locks-with-the-dynamodb-lock-client)). Sekwencja wygląda tak: przejęcie blokady, `QueryVectors` (topK=1, odległość, metadane z oceną InfoGain), porównanie, `PutVectors` (dla `replaced` także `DeleteVectors` starego klucza), rekord decyzji w DynamoDB, zwolnienie. Słabym punktem jest wygaśnięcie dzierżawy w trakcie pracy posiadacza. Token ogrodzeniowy (monotoniczny licznik w elemencie blokady) może chronić końcowy zapis DynamoDB, ale **S3 Vectors nie sprawdzi tokenu**. Praktyczne zabezpieczenie (wniosek własny) to czas dzierżawy dłuższy niż pozostały czas wykonania funkcji z `context`. Lambda kończy wywołanie po przekroczeniu limitu, więc posiadacz nie może już działać, gdy dzierżawa wygasa. Otwarte zostaje jedynie żądanie wysłane tuż przed przerwaniem. Awaria między `PutVectors` a rekordem decyzji zostawia wektor bez `FILE#…/META`, więc ponowienie musi zaczynać od `GetVectors` po kluczu `file_name`. Ten wariant przenosi do kodu aplikacji to, co PostgreSQL daje jedną transakcją, i na tym polega kompromis do opisania.

**Kolejka FIFO z jedną grupą wiadomości** szereguje bez blokad, bo dla danego `MessageGroupId` tylko jedna instancja Lambda przetwarza wiadomości naraz ([SQS FIFO + Lambda](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/fifo-queue-lambda-behavior.html)). W rekomendowanej architekturze kolejkę `dedup-semantic` zasila `gateway-fn` przez `SendMessage`, a nie S3. Można ją więc zmienić na FIFO **bez EventBridge**, którego wymaga tylko bezpośrednie połączenie S3 → FIFO. Ceną jest szeregowanie całego etapu, łącznie z obliczaniem wektora. Przepustowość spada do 1/(t_wektor + t_decyzja), np. ok. 2 obrazów/s przy 0,5 s (wyliczenie). Dla FIFO wsad ma maksymalnie 10 wiadomości, a przy błędzie trzeba przerwać przetwarzanie i zwrócić wszystkie pozostałe ([SQS ESM](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html), [error handling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html)). Ustawienie maksymalnej współbieżności ESM nie zastąpi FIFO, bo jego minimum wynosi 2 ([SQS scaling](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-scaling.html)). Blokada w Aurora szereguje tylko sekcję krytyczną, a wektory nadal liczą się równolegle.

| Kryterium | Aurora + Data API | Aurora + RDS Proxy | S3 Vectors + blokada DynamoDB | S3 Vectors + SQS FIFO |
|---|---|---|---|---|
| Atomowość decyzji | transakcja ACID | transakcja ACID | brak; kompensacja w kodzie | brak; kompensacja w kodzie |
| Co jest szeregowane | sekcja krytyczna | sekcja krytyczna | sekcja krytyczna | cały etap semantyczny |
| Zmiany względem rozdz. 3–4 | brak w SQL; nowy klient Data API | brak (sprawdzić przypinanie) | nowy mechanizm blokady i zapisów | nowy magazyn, prostsze szeregowanie |
| Funkcja w VPC | nie | tak (+ punkty końcowe albo NAT) | nie | nie |
| Koszt bezczynności | przechowywanie (min. 0 ACU) | min. 8 ACU dla proxy (źródło wtórne), brak wstrzymania | ok. 0 | ok. 0 |
| Opóźnienie decyzji | 5–6 żądań HTTPS (niezmierzone) | pojedyncze ms na zapytanie | ok. 100 ms na zapytanie + zapisy DynamoDB | jak obok, plus kolejkowanie |
| Główne ryzyko | zachowanie blokady przez Data API niepotwierdzone; wybudzenie 15–30 s | koszt stały, sieć | wygaśnięcie dzierżawy, wektor bez rekordu | blokada grupy przez wiadomość z błędem |
| Rola w pracy | **rekomendacja** | alternatywa przy dużym ruchu | **opisany kompromis** | wariant uproszczony |

Zanim rozdział stwierdzi, że Data API zachowuje semantykę blokady, trzeba przeprowadzić dwa krótkie eksperymenty w skryptach ewaluacyjnych (nie w kodzie produkcyjnym). Pierwszy: dwie równoległe transakcje Data API wywołują `pg_advisory_xact_lock(74821001)`, a trzecia sesja sprawdza w `pg_locks`, że druga czeka do zatwierdzenia pierwszej. Drugi: dla kilkudziesięciu par z DISC2021 porównać odległość zwracaną przez `QueryVectors` z metryką `cosine` z wartością `<=>` w pgvector, bo dokumentacja nie podaje wzoru. Bez tego próg 0,60 nie przenosi się automatycznie na S3 Vectors.

## Sieć bez NAT, osobne role dla funkcji i alarm na każdej DLQ

Funkcja Lambda musi być w VPC tylko wtedy, gdy mówi protokołem PostgreSQL. Po dołączeniu do VPC widzi wyłącznie zasoby tej sieci, a publiczna podsieć nie daje jej dostępu do internetu. Pierwsze dołączenie tworzy interfejs Hyperplane ENI, co może trwać „kilka minut” ([Lambda VPC](https://docs.aws.amazon.com/lambda/latest/dg/configuration-vpc.html)). W rekomendowanym wariancie wszystkie wywołania (S3, SQS, DynamoDB, Data API, Secrets Manager) to publiczne API HTTPS, więc funkcje zostają poza VPC. W VPC jest tylko klaster Aurora w podsieciach prywatnych dwóch stref. Transfer między Lambda a S3, DynamoDB, SQS i ECR w tym samym regionie jest bezpłatny ([Lambda pricing](https://aws.amazon.com/lambda/pricing/)). Wariant z RDS Proxy wymaga bezpłatnych punktów końcowych typu gateway dla S3 ([VPC pricing](https://aws.amazon.com/vpc/pricing/)) i płatnych punktów interfejsowych dla SQS i Secrets Manager. Przykład z cennika używa 0,01 USD za godzinę na ENI i 0,01 USD/GB ([PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/)), co przy dwóch strefach daje ok. 14,60 USD/mies. na punkt końcowy. NAT Gateway kosztuje 0,045 USD/h i 0,045 USD/GB (przykład dla Ohio, [VPC pricing](https://aws.amazon.com/vpc/pricing/)), a we Frankfurcie 0,052 USD/GB ([AWS Builder Center](https://builder.aws.com/content/3MIiYaqMOBcOh4UvUenCgvqfyJy/four-aws-defaults-that-quietly-inflate-your-bill-priced-for-paris-frankfurt-the-uae-and-bahrain)). To co najmniej ok. 33 USD/mies., więcej niż cały koszt zmienny przetworzenia setek tysięcy obrazów. Dlatego rozdział powinien przyjąć regułę „bez NAT”.

Uprawnienia rozdziela się według funkcji. `gateway-fn` dostaje `sqs:ReceiveMessage/DeleteMessage/GetQueueAttributes` na `dedup-incoming` i `dedup-results`, `sqs:SendMessage` na `dedup-semantic`, `s3:GetObject/DeleteObject` na `incoming/*`, `s3:PutObject` na `payloads/*` i `metadata/*` (oraz `s3:DeleteObject` dla `retireReplaced`), a także `dynamodb:GetItem/Query/PutItem/UpdateItem/DeleteItem` na jednej tabeli. `ai-worker-fn` dostaje `s3:GetObject` na `incoming/*`, `rds-data:BeginTransaction/ExecuteStatement/CommitTransaction/RollbackTransaction` na jednym klastrze, `secretsmanager:GetSecretValue` na jednym sekrecie i `sqs:SendMessage` na `dedup-results`. Data API wymaga uprawnień zarówno do siebie, jak i do Secrets Manager ([Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html)). Sekret kosztuje 0,40 USD miesięcznie ([Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/)). Domyślne szyfrowanie SSE-S3 nic nie kosztuje. SSE-KMS dodaje 1 USD/mies. za klucz klienta i ok. 0,03 USD za 10 tys. żądań ([KMS pricing](https://aws.amazon.com/kms/pricing/)), więc wystarczy uzasadnić wybór jednym zdaniem. Nie zebrano źródeł dla podpisanych adresów URL (presigned URL) i domyślnego szyfrowania S3, dlatego ich szczegóły trzeba zacytować z S3 User Guide przy pisaniu.

Obserwowalność przy tej skali kosztuje grosze. Pozyskanie logów to 0,50 USD/GB, alarm 0,10 USD/mies., a poziom bezpłatny obejmuje 5 GB logów i 10 alarmów. X-Ray jest bezpłatny do 100 tys. śladów miesięcznie ([CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/), us-east-1). Minimalny zestaw to alarmy `ApproximateNumberOfMessagesVisible ≥ 1` na trzech DLQ, `ApproximateAgeOfOldestMessage` na `dedup-semantic`, metryka `RecursiveInvocationsDropped` ([Lambda recursion](https://docs.aws.amazon.com/lambda/latest/dg/invocation-recursion.html)) oraz `Init Duration`/`Duration` dla `ai-worker-fn`. Logi strukturalne JSON z identyfikatorem korelacji `bucket/key/sequencer` w każdej wiadomości pozwalają złożyć przebieg jednego pliku przez trzy funkcje.

## Koszt obrazu: jeden dodatkowy PUT i ułamek sekundy obliczeń

### Składniki kosztu zmiennego

Tabela 5.5 pracy liczy wywołania bramy według stawek eu-central-1 z Price List API (22.11.2026): 0,0054 USD za tysiąc PUT, 0,7625 USD za milion WRU i 0,1525 USD za milion RRU. Wdrożenie chmurowe dodaje trzy grupy kosztów. Pierwsza to obszar `incoming/`: każdy plik jest najpierw zapisywany, potem kopiowany (`CopyObject` liczy się jako żądanie klasy PUT) i usuwany bezpłatnie. Daje to **dokładnie jedno dodatkowe żądanie klasy PUT na plik** względem tabeli 5.5 i dwa odczyty GET. Druga to obliczenia i komunikacja (Lambda, SQS, Data API, logi). Trzecia to koszty stałe. Poniższe zestawienie dotyczy pliku zaakceptowanego (`inserted` → `accept_full`). Kolumna regionu pokazuje, skąd pochodzi każda stawka.

| Składnik | Liczba na plik | Stawka | Region stawki | Źródło | USD / 1000 plików |
|---|---|---|---|---|---|
| S3 PUT/COPY (`incoming/`, `CopyObject`, `metadata/`) | 3 | 0,0054 USD/1000 | eu-central-1 | rozdz. 5.4 pracy; [CloudCostDB](https://cloudcostdb.com/aws/storage/object/standard/) | 0,0162 |
| S3 GET (`gateway-fn`, `ai-worker-fn`) | 2 | 0,00043 USD/1000 | eu-central-1 (zestawienie zewnętrzne) | [CloudCostDB](https://cloudcostdb.com/aws/storage/object/standard/) | 0,0009 |
| S3 DELETE | 1 | 0 | wszystkie | [S3 pricing](https://aws.amazon.com/s3/pricing/) | 0 |
| DynamoDB WRU (2 domenowe + 4 idempotencji, założenie) | 6 | 0,7625 USD/mln | eu-central-1 | rozdz. 5.4 pracy | 0,0046 |
| DynamoDB RRU | 1 | 0,1525 USD/mln | eu-central-1 | rozdz. 5.4 pracy | 0,0002 |
| Lambda `ai-worker-fn` (3 GB × 0,5 s, założenie) | 1,5 GB-s | 0,0000166667 USD/GB-s | us-east-1 | [Lambda pricing](https://aws.amazon.com/lambda/pricing/) | 0,0250 |
| Lambda `gateway-fn` (2 × 0,5 GB × 0,2 s, założenie) | 0,2 GB-s | jw. | us-east-1 | [Lambda pricing](https://aws.amazon.com/lambda/pricing/) | 0,0033 |
| Lambda żądania | 3 | 0,20 USD/mln | us-east-1 | [Lambda pricing](https://aws.amazon.com/lambda/pricing/) | 0,0006 |
| RDS Data API | ok. 6 | 0,35 USD/mln | us-east-1 | [Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/) | 0,0021 |
| SQS (3 kolejki × Send/Receive/Delete, bez wsadów) | 9 | **nieodczytana**; 0,40 USD/mln to wartość niepotwierdzona | — | [SQS pricing](https://aws.amazon.com/sqs/pricing/) | (0,0036) |
| CloudWatch Logs (ok. 1 KB na wywołanie) | 3 KB | 0,50 USD/GB | us-east-1 | [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/) | 0,0015 |
| **Razem (szacunek)** | | | mieszane | | **≈ 0,058** |

Szacunek jest ok. 4,7 raza wyższy niż 0,012401 USD na tysiąc plików `inserted` w tabeli 5.5. Prawie połowę stanowi `ai-worker-fn`, a ok. 30% żądania S3. Duplikaty binarne nie wywołują `ai-worker-fn` ani Data API, więc kosztują wyraźnie mniej. Duplikaty semantyczne (`duplicate_rejected` → `soft_dedup`) pomijają `CopyObject` i zapisy domenowe DynamoDB. Rząd wielkości dla scenariusza z pracy (1000 GB przy średnio 2,5 MB, czyli ok. 400 tys. plików) daje górną granicę ok. 23 USD jednorazowo przy wycenie wszystkich plików jak `inserted`. Miesięczna oszczędność na przechowywaniu w tym scenariuszu to 24,50 − 12,29 = 12,21 USD, więc obliczenia w chmurze wydłużają zwrot z wariantu A o ok. 1–2 miesiące. Ta liczba jest wyliczeniem z przyjętych założeń, a nie wynikiem `finops.py`, i trzeba ją policzyć skryptem po pomiarze `Duration`. Wycena S3 Vectors w tym samym modelu musi uwzględniać minimum 128 KB na `PutVectors` ([S3 pricing](https://aws.amazon.com/s3/pricing/)), czyli ok. 0,0256 USD na tysiąc wstawień, porównywalnie z kosztem `ai-worker-fn`.

### Koszty stałe według wariantu

| Pozycja | Kiedy występuje | USD / mies. | Region | Źródło |
|---|---|---|---|---|
| Aurora, min. 0 ACU w bezczynności | wariant bazowy | przechowywanie 0,10 USD/GB | us-east-1 | [Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/) |
| Aurora, min. 0,5 ACU | bez opóźnienia wybudzenia | ≈ 43,80 | us-east-1 (wyliczenie) | [Aurora pricing](https://aws.amazon.com/rds/aurora/pricing/) |
| RDS Proxy | wariant VPC | min. 8 ACU, ok. 10 USD/dzień w opisanym przypadku | Tokio, źródło wtórne | [DEV.to](https://dev.to/aws-builders/caught-in-a-cost-optimization-trap-aurora-serverless-v2-with-rds-proxy-2mng) |
| Secrets Manager | Data API lub Proxy | 0,40 za sekret | region nieoznaczony | [Secrets Manager pricing](https://aws.amazon.com/secrets-manager/pricing/) |
| Cache SnapStart (3 GB) | opcjonalnie | ≈ 11,9 za opublikowaną wersję | us-east-1 (wyliczenie) | [Lambda pricing](https://aws.amazon.com/lambda/pricing/) |
| NAT Gateway | tylko VPC bez punktów końcowych | ≈ 32,85 + IPv4 3,65 + opłata za GB | Ohio (przykład) | [VPC pricing](https://aws.amazon.com/vpc/pricing/) |
| Punkt końcowy interfejsowy | wariant VPC | ≈ 14,60 za usługę w 2 AZ | przykład z cennika | [PrivateLink pricing](https://aws.amazon.com/privatelink/pricing/) |
| Fargate, 1 zadanie 1 vCPU/2 GB | hosting alternatywny | ≈ 36 (x86), ≈ 28,8 (ARM) | us-east-1 (wyliczenie) | [Fargate pricing](https://aws.amazon.com/fargate/pricing/) |
| SageMaker ml.c5.xlarge | hosting alternatywny | ≈ 149 | prawdopodobnie us-east-1 | [SageMaker pricing](https://aws.amazon.com/sagemaker/ai/pricing/) |
| Alarmy CloudWatch | zawsze | 0,10 za alarm ponad 10 bezpłatnych | us-east-1 | [CloudWatch pricing](https://aws.amazon.com/cloudwatch/pricing/) |
| Klucz KMS klienta | opcjonalnie | 1,00 | — | [KMS pricing](https://aws.amazon.com/kms/pricing/) |
| Przechowywanie obrazu w ECR | zawsze | stawka nieodczytana | — | [ECR pricing](https://aws.amazon.com/ecr/pricing/) |

Od 15 lipca 2025 r. nowe konta dostają do 200 USD kredytów na 6 miesięcy, a stałe limity bezpłatne (1 mln żądań i 400 tys. GB-s Lambda, 1 mln żądań SQS, 25 GB DynamoDB) obowiązują nadal ([AWS Free Tier](https://aws.amazon.com/free/), [Lambda pricing](https://aws.amazon.com/lambda/pricing/), [SQS pricing](https://aws.amazon.com/sqs/pricing/)). Model kosztów powinien liczyć dwie kolumny: bez poziomu bezpłatnego i ze stałymi limitami, z pominięciem kredytów. Odpowiada to założeniu ostrożności z rozdziału 5.4.

### Rozszerzenie `finops.py`

Price List Query API ma punkt końcowy `api.pricing.eu-central-1.amazonaws.com` i zwraca ceny na poziomie SKU. AWS zastrzega, że w razie rozbieżności obowiązuje strona cennika ([Price List API](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html)). Typy użycia dla Frankfurtu mają prefiks `EUC1-` ([Vantage CUR](https://cur.vantage.sh/aws/amazonrds/euc1-aurora:serverlessv2iooptimizedusage)). **Większość stawek w notatkach pochodzi z us-east-1.** We Frankfurcie potwierdzono tylko S3 Standard i NAT za GB, gdzie różnica wynosi ok. 6–16%. Stawki eu-central-1 dla Lambda, SQS, Data API, RDS Proxy, ECR, CloudWatch, Step Functions, Fargate i SageMaker trzeba pobrać skryptem. Pobieranie plików ofertowych w sesji badawczej zablokował serwer pośredniczący, więc nie są to wartości sprawdzone.

| Składnik | Kod usługi (zweryfikować `describe-services`) | Parametr modelu |
|---|---|---|
| Lambda GB-s, żądania, cache i przywracanie SnapStart | `AWSLambda` | `--mem-ai-mb`, `--t-ai-ms`, `--mem-gw-mb`, `--t-gw-ms`, `--snapstart` |
| SQS żądania standardowe/FIFO | `AWSQueueService` | `--sqs-req-per-file` (domyślnie 9) |
| Data API, ACU-h, I/O, RDS Proxy ACU-h | `AmazonRDS` | `--dataapi-req-per-decision` (domyślnie 6), `--proxy` |
| S3 GET i COPY dla `incoming/` | `AmazonS3` | `--staging` (dodaje 1 PUT + 2 GET) |
| S3 Vectors PUT (min. 128 KB), zapytania | `AmazonS3` (typ użycia do ustalenia) | istniejący wariant S3 Vectors |
| DynamoDB zapisy idempotencji | `AmazonDynamoDB` | `--idem-wru-per-file` (domyślnie 4) |
| Logi, alarmy | `AmazonCloudWatch` | `--log-kb-per-file` |
| ECR, Secrets Manager, KMS | `AmazonECR`, `AWSSecretsManager`, `awskms` | koszt stały `F_aws` |
| NAT, punkty końcowe | `AmazonVPC` | `--network {none,endpoints,nat}` |
| Fargate, SageMaker | `AmazonECS`, `AmazonSageMaker` | `--hosting {lambda,fargate,sagemaker}` |

Szkielet pobierania stawki, zgodny z dokumentowanym `GetProducts` (z paginacją przez `NextToken`):

```python
import json
import boto3

pricing = boto3.client("pricing", region_name="eu-central-1")

def on_demand_prices(service_code: str, **attrs) -> list[dict]:
    filters = [{"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in attrs.items()]
    out, token = [], None
    while True:
        kw = {"ServiceCode": service_code, "Filters": filters, "MaxResults": 100}
        if token:
            kw["NextToken"] = token
        resp = pricing.get_products(**kw)
        for raw in resp["PriceList"]:
            item = json.loads(raw)
            usage = item["product"]["attributes"].get("usagetype")
            for term in item["terms"].get("OnDemand", {}).values():
                for dim in term["priceDimensions"].values():
                    out.append({"usagetype": usage, "unit": dim["unit"],
                                "usd": float(dim["pricePerUnit"]["USD"]),
                                "desc": dim["description"]})
        token = resp.get("NextToken")
        if not token:
            return out

# np. on_demand_prices("AWSLambda", regionCode="eu-central-1")
```

Wynik należy filtrować po `usagetype` z prefiksem `EUC1-`, a datę pobrania podawać w podpisach tabel, tak jak w tabeli 5.5.

## Podstruktura nowego rozdziału 5

Nowy rozdział najlepiej wstawić między obecnym rozdziałem 4 a rozdziałem „Ewaluacja, strojenie progów i analiza efektywności (FinOps)”, który staje się rozdziałem 6. Analiza kosztów może wtedy korzystać z architektury opisanej wcześniej. Rozdział nie wymaga nowych wzorów. Wystarczą zależności przepustowości i kosztu zapisane w tekście (np. ≥ 6 × limit czasu, 1/T_sekcji), co pasuje do decyzji o ograniczeniu matematyki.

**5. Projekt wdrożenia produkcyjnego w AWS**

1. **5.1. Środowisko referencyjne a wdrożenie docelowe**
   1. *5.1.1. Rola stosu Docker Compose z LocalStack.* Stos lokalny służy do testów i pomiarów jakości. Czasy S3 i DynamoDB nie opisują chmury, a brama CLI nie jest przeznaczona do pracy produkcyjnej.
   2. *5.1.2. Wymagania wdrożenia.* Region eu-central-1, przetwarzanie zdarzeniowe z gwarancją „co najmniej raz”, skalowanie do zera, niezmieniony algorytm decyzji i progi z podrozdziału 4.4.
   - Tabela 5.1: odwzorowanie komponentów lokalnych na usługi AWS (jak w drugiej sekcji tego raportu).
2. **5.2. Architektura docelowa**
   1. *5.2.1. Przepływ zdarzeń.* Dwanaście kroków od `PutObject` do zapisów końcowych i asynchroniczna widoczność decyzji dla klienta.
   2. *5.2.2. Podział odpowiedzialności między funkcjami.* Uzasadnienie dwóch funkcji i trzech kolejek oraz odrzucenie funkcji pośredniczącej na podstawie antywzorców AWS.
   3. *5.2.3. Alternatywne sposoby orkiestracji.* Step Functions Standard i Express oraz funkcje trwałe Lambda, z kosztem i ograniczeniami.
   - Rysunek 5.1: architektura w eu-central-1 (TikZ powyżej). Tabela 5.2: porównanie orkiestracji (kolejki, wywołanie synchroniczne, Step Functions, funkcje trwałe).
3. **5.3. Potok zdarzeń i idempotencja**
   1. *5.3.1. Powiadomienia S3 i obszar `incoming/`.* Filtr prefiksu, wykrywanie pętli i reguła Lifecycle.
   2. *5.3.2. Konfiguracja kolejek i mapowań.* Limit czasu widoczności, DLQ, odpowiedzi częściowe i ograniczenie współbieżności chroniące Aurora.
   3. *5.3.3. Klucze idempotencji i kolejność zapisów.* Klucz `bucket/key/sequencer`, tabela decyzji w PostgreSQL i jeden punkt zatwierdzenia w DynamoDB.
   - Tabela 5.3: parametry kolejek i ESM. Rysunek 5.2: sekwencja obsługi jednego zdarzenia (TikZ powyżej).
4. **5.4. Hosting modelu SSCD**
   1. *5.4.1. Kryteria wyboru.* Koszt bezczynności, zimny start, limity ładunku i model wywołania.
   2. *5.4.2. Porównanie wariantów.* Lambda, Lambda Managed Instances, SageMaker (Serverless, Async, real-time) i Fargate.
   3. *5.4.3. Funkcja `ai-worker-fn`.* Obraz kontenera z wagami, dobór pamięci, SnapStart i plan pomiaru `Init Duration`/`Duration`.
   - Tabela 5.4: porównanie hostingu. Opcjonalnie rysunek 5.3 (TikZ): oś czasu zimnego startu bez SnapStart i z nim, po wykonaniu pomiarów.
5. **5.5. Indeks wektorowy i szeregowanie decyzji**
   1. *5.5.1. Aurora Serverless v2 z pgvector.* Wersje rozszerzenia, wstrzymywanie, Data API wobec RDS Proxy i przypinanie połączeń.
   2. *5.5.2. Amazon S3 Vectors.* Spójność, limity, koszt, brak transakcji i niepotwierdzony wzór odległości.
   3. *5.5.3. Wyścig „sprawdź, potem wstaw” i mechanizmy szeregowania.* Blokada doradcza, blokada dzierżawy z tokenem i FIFO z jedną grupą.
   4. *5.5.4. Wybór wariantu.* Rekomendacja Aurora z Data API i warunki, przy których S3 Vectors staje się lepszy.
   - Tabela 5.5: Data API a RDS Proxy. Rysunek 5.4 (TikZ): trzy osie czasu dwóch równoległych wywołań (bez szeregowania, z blokadą, z FIFO). Tabela 5.6: zestawienie czterech wariantów.
6. **5.6. Sieć, bezpieczeństwo i obserwowalność**
   1. *5.6.1. Topologia sieci.* Funkcje poza VPC, Aurora w podsieciach prywatnych oraz koszt NAT i punktów końcowych w wariancie z proxy.
   2. *5.6.2. Tożsamość i szyfrowanie.* Role per funkcja, sekret Data API i SSE-S3 wobec SSE-KMS.
   3. *5.6.3. Metryki i alarmy.* Alarmy DLQ, wiek wiadomości, pętle i czasy inicjalizacji.
   - Tabela 5.7: uprawnienia IAM per funkcja. Tabela 5.8: metryki i progi alarmów. Opcjonalnie rysunek 5.5 (TikZ): wariant z RDS Proxy i funkcją w VPC.
7. **5.7. Procedura wdrożenia**
   - Kolejność tworzenia zasobów: VPC i klaster, sekret, kolejki z DLQ, obraz w ECR, funkcje i mapowania, na końcu konfiguracja powiadomień S3. Notatki nie obejmowały narzędzi IaC (CDK, SAM, Terraform), więc wybór trzeba uzasadnić osobno albo pominąć.

W rozdziale 6 (dawniej 5), podrozdział 6.4, należy dodać punkt **6.4.x. Koszt pełnego wdrożenia w AWS** z trzema elementami. Tabela 6.x rozszerza tabelę 5.5 o GET, COPY, GB-s Lambda, żądania Data API i SQS dla czterech wyników. Tabela 6.y zbiera koszty stałe wariantów. Rysunek 6.z to wersja rysunku 5.5 z kosztem obliczeń. Pozostałe zmiany są krótkie. We Wstępie i w podrozdziale 3.1 trzeba wprost nazwać stos lokalny środowiskiem testowym i odesłać do rozdziału 5. W Podsumowaniu pierwszy kierunek rozwoju („przeniesienie analizy do chmury”) zastępuje odesłanie do rozdziału 5 i lista pomiarów do wykonania. Streszczenie zyskuje jedno zdanie o projekcie wdrożenia.

## Luki, których notatki nie zamknęły

| Luka | Konsekwencja | Jak zamknąć |
|---|---|---|
| Stawki eu-central-1 dla Lambda, SQS, Data API, RDS Proxy, ECR, CloudWatch, Fargate, SageMaker, Step Functions | Tabele kosztów łączą regiony | `finops.py` + Price List API (`EUC1-`) |
| Stawka SQS za milion żądań (nawet us-east-1) | Pozycja SQS niepotwierdzona | Price List API, `AWSQueueService` |
| Zachowanie `pg_advisory_xact_lock` w transakcji Data API | Rekomendacja opiera się na wnioskowaniu | Eksperyment z `pg_locks` |
| Odpowiedź Data API podczas wybudzania klastra (czekanie czy błąd) | Dobór liczby ponowień i limitu czasu | Test po wstrzymaniu > 300 s i > 24 h |
| Limity czasu transakcji i żądania Data API | Długość sekcji krytycznej pod blokadą | Dokumentacja Data API, pomiar |
| Wzór odległości `cosine` w S3 Vectors; czy zapytanie jest przybliżone i jaka jest czułość | Próg 0,60 może się nie przenosić | Porównanie z `<=>` na parach DISC2021 |
| Oficjalne minimum 8 ACU i stawka RDS Proxy | Koszt wariantu VPC ze źródła wtórnego | Cennik RDS Proxy, Price List |
| Czas zimnego startu PyTorch na Lambda; czas SSCD przy 1769–10 240 MB | Koszt `ai-worker-fn` jest założeniem | CloudWatch `Init Duration`, `Duration` |
| Dostępność funkcji trwałych Lambda w eu-central-1 | Alternatywa orkiestracji | Strona możliwości wg regionów |
| Zachowanie grupy FIFO przy wiadomości z błędem | Ryzyko zatrzymania etapu | Test z wymuszonym błędem i DLQ |
| Presigned URL, Block Public Access, domyślne SSE-S3 | Brak cytowań w 5.6.2 | S3 User Guide |

## Wnioski

Przejście do chmury nie wymaga zmiany algorytmu, tylko przeniesienia granic: gRPC zastępują kolejki, `errgroup` zastępuje mapowanie źródła zdarzeń, a synchroniczny wynik CLI zastępuje asynchroniczny zapis w `metadata/`. Rekomendacja Aurora z Data API wynika z tego, że jest to jedyny wariant łączący trzy cechy: transakcję decyzji bez zmian w SQL, brak funkcji w VPC i koszt bezczynności bliski zeru. Jej słabym punktem nie jest koszt, tylko dwie niezweryfikowane własności (blokada w transakcji Data API i zachowanie podczas wybudzania). Dlatego rozdział nabierze wagi dopiero z dwoma krótkimi eksperymentami w skryptach ewaluacyjnych.

S3 Vectors nie przegrywa ceną, tylko gwarancjami. Na tym materiale specjalizacja AI może pokazać inżynierską stronę systemów wektorowych: tani magazyn wektorów przenosi koszt poprawności z rachunku AWS do kodu aplikacji (dzierżawa, token ogrodzeniowy, kompensacja wektora bez rekordu). Z modelu kosztów wynika jeszcze jedna obserwacja, nieobecna dziś w pracy. Wariant lokalny zakładał zerowy koszt obliczeń. W chmurze ok. 0,03 USD na tysiąc plików za wnioskowanie i dodatkowe żądanie PUT w obszarze tymczasowym wydłużają zwrot o miesiąc lub dwa. Nie zmienia to kolejności wariantów, ale zmienia argument: deduplikacja w chmurze opłaca się dzięki oszczędności na przechowywaniu, a nie dzięki niskiemu kosztowi przetwarzania.
