# deploy: infrastruktura jako kod (AWS CDK v2, Python)

Katalog opisuje docelową architekturę bramy deduplikacyjnej w AWS jako jeden
stos CDK (`S3DedupPoc`, region `eu-central-1`). Jest to prototyp
zweryfikowany statycznie: stos jest syntetyzowany do szablonu CloudFormation
i sprawdzany testami asercji (`aws_cdk.assertions`) oraz regułami cdk-nag
(AwsSolutions i Serverless). **W tej pracy niczego nie wdrożono**: nie
uruchamiano `cdk bootstrap`, `cdk deploy` ani `cdk destroy` i nie użyto
żadnego konta AWS.

## Zasoby

```
S3 incoming/ ──ObjectCreated──▶ dedup-incoming ──▶ gateway-fn (etap binarny)
                                                      │
                                                      ▼
                       dedup-results ◀── ai-worker-fn ◀── dedup-semantic
                             │              │
                             ▼              └──▶ Aurora PostgreSQL (Data API)
                   gateway-fn (zapisy końcowe: payloads/, metadata/, DynamoDB)
```

- zasobnik S3 z blokadą dostępu publicznego, wymuszonym TLS i SSE-S3;
  powiadomienie `s3:ObjectCreated:*` tylko dla prefiksu `incoming/` (zapisy
  do `payloads/` i `metadata/` nie wyzwalają potoku, co chroni przed pętlą);
  reguła cyklu życia usuwa `incoming/` po 15 dniach, czyli dłużej niż
  14-dniowa retencja DLQ;
- trzy kolejki SQS (`dedup-incoming`, `dedup-semantic`, `dedup-results`),
  każda z własną DLQ (`maxReceiveCount` 5, retencja 4 dni wobec 14 dni w DLQ,
  limit widoczności równy sześciokrotności limitu czasu funkcji, która ją
  odbiera) i alarmem CloudWatch na pierwszą wiadomość w DLQ;
- tabela DynamoDB (`PK`/`SK`, na żądanie, TTL `ExpiresAt` dla rekordów
  idempotencji);
- VPC z dwiema izolowanymi podsieciami, bez bramy NAT i bez punktów końcowych
  VPC, oraz klaster Aurora PostgreSQL 17.9 Serverless v2 (0–2 ACU,
  automatyczna pauza po 300 s, Data API, sekret w Secrets Manager);
- `gateway-fn`: Go, `provided.al2023`, arm64, 512 MB, 60 s, dwa mapowania
  źródeł zdarzeń (`dedup-incoming` i `dedup-results`);
- `ai-worker-fn`: obraz kontenera z `services/ai_worker/Dockerfile.lambda`,
  x86_64, 3008 MB, 180 s, mapowanie z `dedup-semantic`;
- osobne role IAM obu funkcji z uprawnieniami ograniczonymi do prefiksów
  zasobnika, tabeli, kolejek i klastra; grupy logów z retencją 14 dni;
- temat SNS z subskrypcją e-mail dla alarmów oraz miesięczny budżet kosztów
  (`AWS::Budgets::Budget`) z powiadomieniami e-mail;
- znacznik `project=s3-dedup-thesis` na wszystkich zasobach.

Funkcje działają poza VPC: z bazą rozmawiają przez Data API (HTTPS), więc
izolowane podsieci nie potrzebują wyjścia do internetu.

## Parametry (kontekst CDK)

| Klucz | Wymagany | Domyślnie | Znaczenie |
|---|---|---|---|
| `budgetEmail` | tak | – | adres powiadomień budżetu i alarmów DLQ |
| `budgetLimitUsd` | tak | – | miesięczny limit budżetu w USD |
| `auroraMaxAcu` | nie | 2 | maksymalna pojemność klastra (ACU) |
| `aiWorkerMemoryMb` | nie | 3008 | pamięć `ai-worker-fn` (MB) |
| `incomingMaxConcurrency` | nie | 10 | `MaximumConcurrency` mapowania `dedup-incoming` |
| `resultsMaxConcurrency` | nie | 10 | `MaximumConcurrency` mapowania `dedup-results` |
| `semanticMaxConcurrency` | nie | 2 | `MaximumConcurrency` mapowania `dedup-semantic` |
| `dedupThreshold` | nie | 0.60 | maksymalna odległość kosinusowa przekazywana do `gateway-fn` |
| `snapStart` | nie | false | SnapStart dla `ai-worker-fn` (mapowanie wskazuje wtedy alias `live`) |
| `gatewayAssetPath` | nie | `build/gateway-fn` | katalog z plikiem `bootstrap` |

Brak `budgetEmail` lub `budgetLimitUsd` przerywa syntezę z komunikatem
o brakującym kluczu. Adres e-mail ani identyfikator konta nie są zapisane
w kodzie.

Wartości stałe projektu (limity czasu, retencje, `maxReceiveCount`, rozmiary
partii 10/10/1, dzierżawa idempotencji 300 s) są zdefiniowane
w `dedup_stack/config.py`.

## Testy i synteza

```bash
cd deploy
uv sync
uv run pytest -q
```

Testy syntetyzują stos z kontekstem
`{"aws:cdk:bundling-stacks": [], "budgetEmail": "test@example.com", "budgetLimitUsd": "10"}`
i z atrapą pliku `bootstrap` w katalogu tymczasowym. Nie potrzebują Dockera,
Go, poświadczeń AWS ani sieci. Obraz kontenera jest jedynie kopiowany do
`cdk.out`, a budowany byłby dopiero przy publikacji zasobów.

Synteza szablonu (wymaga Node.js; nie łączy się z kontem, bo stos nie robi
żadnych zapytań typu lookup):

```bash
cd deploy
bash scripts/build_gateway.sh          # buduje build/gateway-fn/bootstrap (Go, arm64)
npx aws-cdk@2 synth -c budgetEmail=adres@example.com -c budgetLimitUsd=10
```

Bez CLI CDK to samo daje
`CDK_CONTEXT_JSON='{"budgetEmail":"adres@example.com","budgetLimitUsd":"10"}' uv run python app.py`.
cdk-nag działa jako wtyczka walidacji: niepotwierdzone naruszenie przerywa
syntezę, a raport trafia do `cdk.out/validation-report.json`.

## Wdrożenie i usunięcie (nie wykonywano w tej pracy)

Poniższe polecenia opisują, jak stos zostałby wdrożony. **Nie zostały
uruchomione.** Wymagają konta AWS, Dockera (budowa obrazu `ai-worker-fn`)
i zbudowanego `bootstrap`. Plik `bootstrap` musi mieć w archiwum ZIP prawo
wykonania, dlatego budowę i wdrożenie należy uruchamiać w Linuksie (np. WSL
lub CI), a nie w natywnym Windowsie.

```bash
# NIE WYKONYWANO
npx aws-cdk@2 bootstrap aws://<konto>/eu-central-1
npx aws-cdk@2 deploy -c budgetEmail=adres@example.com -c budgetLimitUsd=10
# usunięcie: najpierw opróżnić zasobnik (DESTROY bez autoDeleteObjects)
aws s3 rm s3://<zasobnik> --recursive
npx aws-cdk@2 destroy -c budgetEmail=adres@example.com -c budgetLimitUsd=10
```

Stos jest przeznaczony do usunięcia po teście: klaster ma wyłączoną ochronę
przed usunięciem i `RemovalPolicy.DESTROY` (bez końcowej migawki), a zasobnik,
tabela, kolejki i grupy logów także `DESTROY`. Zasobnik celowo nie ma
`autoDeleteObjects`, więc `cdk destroy` zatrzyma się na niepustym zasobniku
zamiast po cichu usunąć dane.

## Potwierdzone reguły cdk-nag

Każde potwierdzenie (`Validations.of(...).acknowledge`) ma uzasadnienie
w `dedup_stack/nag.py`:

| Reguła | Zasób | Powód |
|---|---|---|
| AwsSolutions-S1 | zasobnik | logi dostępu wymagałyby drugiego zasobnika; PoC |
| AwsSolutions-VPC7 | VPC | brak ruchu w VPC poza klastrem; funkcje używają Data API |
| AwsSolutions-RDS10 | klaster | stos testowy przeznaczony do usunięcia |
| AwsSolutions-SMG4 | sekret klastra | rotacja wymaga funkcji z dostępem sieciowym (NAT lub endpointy), których projekt nie ma |
| AwsSolutions-IAM5[`incoming/*`, `payloads/*`, `metadata/*`] | role funkcji | klucze obiektów nie są znane z góry; dostęp tylko do prefiksu |
| AwsSolutions-IAM4[AWSLambdaBasicExecutionRole] | `BucketNotificationsHandler` | zasób niestandardowy aws-cdk-lib konfigurujący powiadomienie S3 |
| Serverless-SQSRedrivePolicy | trzy DLQ | DLQ jest kolejką końcową |
| Serverless-LambdaDLQ | obie funkcje | wywołania synchroniczne z SQS; błędy trafiają do DLQ kolejki |
| Serverless-LambdaTracing | obie funkcje | X-Ray wymaga `Resource: *`; czasy etapów są logowane |
| Serverless-LambdaEventSourceMappingDestination | trzy mapowania | mapowania SQS nie obsługują miejsca docelowego błędów |
| Serverless-SNSRedrivePolicy | temat alarmów | jedna subskrypcja e-mail; stan alarmu widać w CloudWatch |
