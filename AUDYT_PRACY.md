# Audyt pracy inżynierskiej i repozytorium s3-dedup-engine

Data: 28.11.2026. Gałąź `thesis/eval-and-revisions`, HEAD `4cf984e`, z niezacommitowanymi zmianami w `main.tex` i rozdziałach 2–4. Audyt łączy tryb A (tekst) i tryb B (kod i eksperymenty). Przeprowadziły go trzy równoległe subagenty: tekst i styl, bibliografia i linki, kod i eksperymenty. Żaden plik repozytorium nie został zmieniony.

**Zmiana założeń względem instrukcji w `.claude/`.** Autor odwołał zamrożenie `services/`. Zmiany w kodzie produkcyjnym (identyfikatory K…) są więc dozwolone. Pozostałe reguły instrukcji obowiązują: etykiety i klucze `\cite` zostają, a `bibliografia.bib` tylko się dopisuje. Wyjątkiem jest usunięcie zdublowanego bloku, które wymaga decyzji autora (pkt 6 listy poniżej).

**Weryfikacja.** Następujące ustalenia sprawdziłem ponownie, niezależnie od subagentów:
- wiersze 615–1225 pliku `bibliografia.bib` są identyczne z wierszami 2–612 (165 rekordów, 73 zdublowane klucze);
- w `crystal_pairs.csv` 239 z 456 zdjęć (52,4%) ma zdjęcie innej grupy w odległości ≤ 0,60, a przy 0,57 jest to 211 (46,3%);
- pola `ExistingS3Key` i `NameMatched` są tylko zapisywane i nikt ich nie czyta;
- `retireReplaced` (`main.go:439`) korzysta z `GetFileByName`, więc rekord `FILE#<nazwa>/META` musi zostać.

**Oznaczenia identyfikatorów:**
- E, T, F, L, R, S: zadania z instrukcji;
- K: nowe zmiany w kodzie;
- X: nowe eksperymenty;
- G: poprawki istniejących wykresów;
- W1–W12: wykresy rozdziału 5.

---

## 0. Podsumowanie wykonawcze

**Stan ogólny.**
- Rozdziały 2–4 są technicznie rzetelne i zgodne z kodem w niemal każdym szczególe: model SSCD, odległość kosinusowa, HNSW, InfoGain, mapowanie statusów, flagi CLI. W tekście nie ma CLIP, BRISQUE ani progu 0,10.
- Liczby obecne w rozdziale 5 zgadzają się z plikami w `results/`.
- Nie ma niezdefiniowanych `\ref` ani `\cite`.
- Wszystkie testy przechodzą: Go (analytics) 4, AI Worker 131, `scripts` 57. `ruff`, `mypy` i `go vet` nie zgłaszają uwag.

**Co blokuje oddanie pracy.**
1. **Brak głównej ewaluacji systemu.** Tryby A i B notatnika `eval_meta.ipynb` nie zostały uruchomione, więc brakuje wykresów W5–W7, W9 i W10 oraz zmierzonych udziałów X/Y/Z dla FinOps. Rozdział 6 obiecuje je jako „przyszłą pracę”, a to rdzeń pracy.
2. **Wskaźnik jakości z pomiaru na parach nie oddaje decyzji bramy.** Streszczenie podaje „1,2% fałszywych alarmów”. Brama porównuje jednak z *najbliższym* sąsiadem. W zbiorze Near Duplicate 52% zdjęć ma przy progu 0,60 w zasięgu zdjęcie innego produktu, czyli w potoku zostałyby błędnie odrzucone albo podmienione.
3. **Środowisko pomiarów różni się od środowiska systemu.** Progi i czasy policzono na hoście (torch 2.14.1 z `uv.lock`), a AI Worker w Dockerze ma torch 2.9.1 i niezablokowane zależności.

**Ryzyka formalne i redakcyjne:**
- ryzyko JSA 4/10: rozdz. 3 i 4 są w porządku, ale rozdz. 1, 5, 6 i streszczenie mają średnio 23–25 słów w zdaniu, a 27–40% zdań ma co najmniej 30 słów;
- 36 angielskich wtrąceń w nawiasach, w tym w tytule i w nagłówkach;
- zdublowana bibliografia;
- 1 martwy link w cytowanej pozycji;
- 9 pozycji bez `urldate`;
- 41 miejsc bez cytowania, z czego 14 o wysokim priorytecie;
- zapowiedzi pomiarów, których praca nie zawiera.

**Ocena łączna.** Praca jest bliska standardu inżynierskiego PW w warstwie opisu i implementacji. Nie spełnia go jeszcze w warstwie ewaluacji systemu, bo wyniki potoku są niekompletne, a rekomendacja progu opiera się na niewłaściwej metryce. Ścieżka krytyczna:

K1 → K5/K7/K11 → budowa obrazu → X4 → `eval_meta` A+B → `finops --from-eval` → rozdz. 5 → streszczenie i Podsumowanie.

Szacunek: ok. 6–8 h kodu, 2–2,5 h przebiegów z Dockerem i 1–2 dni redakcji.

## 0.1. Dziesięć poprawek do zrobienia w pierwszej kolejności

| # | Poprawka | ID | Gdzie (szczegóły) |
|---|---|---|---|
| 1 | **Usunąć `FileNameMatchPipeline`.** Usunąć `name.go`, linię `main.go:105`, `pipeline.go:52-53`, pola `NameMatched` i `ExistingS3Key` (`image.go:21,25`, `hash.go:57-59`), flagę `--with-name-lookup` w `finops.py` i akapit `raport_finops.md:69`. Rekord `FILE#/META` i `GetFileByName` **zostają**, bo korzysta z nich `retireReplaced`. Poprawić README (lista etapów, próg `0.10` → `--threshold`, domyślnie 0.60) i `CLAUDE.md:56-62`. Tekst pracy już opisuje potok 3-etapowy, więc się nie zmienia. Liczby FinOps też nie, bo domyślnie `name_lookup=False`. | K1 | cz. III §1, §2.3 |
| 2 | **Uruchomić `eval_meta` w trybach A i B** (po K1, K5, K7, K11). Uzupełnić W5–W7, W9, W10 i W8 w wersji kontenerowej z `resolve_ms`, dalej `finops.py --from-eval`, punkt zmierzonego R na W12, placeholdery `5:103-112`, `5:146-152`, `5:233-236` oraz zdanie z wynikiem potoku w streszczeniu i Podsumowaniu. | E6–E9, F2, F5, L1.1, L1.4, L5 | cz. III §6, §7.3 |
| 3 | **Zmienić metrykę błędów na poziom najbliższego sąsiada.** Dodać do `evalkit` „odsetek obrazów z sąsiadem innej grupy w progu” z bootstrapem po grupach (X1), wybierać próg walidacją krzyżową po grupach (X2) i przeformułować rekomendację 0,57. W streszczeniu (`main.tex:66`, `:78`) zamienić „system uznał” na „model przy progu 0,60”. W `5:66` dopisać „w próbie 1000 referencji”. | X1, X2, T, L1.1 | cz. III §5.2 |
| 4 | **Ujednolicić środowisko.** Budować Dockerfile AI Workera z `uv.lock` (torch CPU 2.14.1), przypiąć `revision` wag z HF i sprawdzać SHA-256 (K6), ustawić `torch.set_num_threads` (K11). Eksperymentem X4 potwierdzić zgodność wektorów host ↔ kontener. Poprawić `3:33` i `main.tex:212`. | K5, K6, K11, X4 | cz. III §2.1 #2, #17, #21 |
| 5 | **Naprawić spójność S3/DynamoDB/PostgreSQL.** Po nieudanym zapisie do S3 ponowna próba jest odrzucana jako duplikat samej siebie, więc pliku nie da się już zapisać (K4: idempotencja tego samego klucza w `resolve`). Kolizja nazw między przebiegami zostawia nieaktualny `CHUNK#` (K2: `PutItem` z `ALL_OLD`). Odpowiednio przepisać `3:298` i `3:300`. | K2, K4 | cz. III §1.5, §2.1 #11, #13 |
| 6 | **Bibliografia: usunąć zdublowany blok** (`bibliografia.bib`, w. 615–1225; to wyjątek od reguły „tylko dopisywanie” i wymaga zgody autora). Naprawić martwy `aws_pricing_how_it_works` (404, cytowany w 2:21), dodać `urldate` w 9 pozycjach rozdz. 2 i zaktualizować 3 przekierowania. Przebudować `main.bbl` i `main.log`, które są nieaktualne. | L (bib) | cz. II §2–3 |
| 7 | **Uzupełnić cytowania wysokiego priorytetu.** Chodzi o: przedziały Wilsona (4:423, 5:80, 5:86), PyTorch i TorchScript (3:33, 3:72), MixUp, CutMix i InfoNCE (2:180, 2:183), HNSW w rozdz. 2 (2:227), S3 Vectors, Aurorę z 0 ACU i darmowe 25 GB DynamoDB (rozdz. 5) oraz SQS, Lambdę, EC2 i Aurorę w 6:11. Poprawić cytowania niepasujące do treści: MD5 (2:110) → `wang2005md5` i `rfc6151`, 4:5 (`pizzi2022sscd`), 2:64 i 2:68 (`aws_s3_pricing`), 2:17 (AWS mówi o trzech strefach, nie „co najmniej dwóch”). 35 gotowych wpisów biblatex jest w cz. II §6. | L1.4, L2.4, L2.5, L3.12 | cz. II §4.3, §5, §6 |
| 8 | **Usunąć 36 angielskich wtrąceń w nawiasach**, w tym „(ang. embedding)” w `main.tex:63`, 23 w rozdz. 2 i nagłówki „(Threshold Tuning)” ×2, „(Pipeline Performance)”, „(Embeddings)”, „(Self-Supervised Descriptor)”. CDC rozwinąć raz, a HNSW i SSCD rozwinąć po polsku przy pierwszym użyciu. „(Gateway)” w **tytule** ruszać tylko wtedy, gdy temat w USOS można zmienić; to trzeba uzgodnić z promotorem lub dziekanatem. | S, SKILL §1.1 | cz. I §2 |
| 9 | **Usunąć zapowiedzi bez pokrycia i meta-komentarze.** Zapowiedzi pomiarów, których nie ma w rozdz. 5: 3:28 (przepustowość, zasoby), 3:33 (opóźnienia S3/DynamoDB), 3:290 (wpływ `--workers`), 1:24, 5:144 oraz obietnica trybów A/B w 6:11. Pokryć je wynikami z pkt 2 albo przeformułować (gotowe warianty w cz. I §8.7). Usunąć meta-komentarze o „wcześniejszej wersji notatnika” (4:450, 5:40). | S2, L1.4, L5 | cz. I §3.3, §6.2–6.3 |
| 10 | **Rozbić długie zdania w streszczeniu i rozdz. 1, 5, 6.** Cel to średnio ok. 18 słów, ≥15% zdań krótkich i mniej zdań ≥30 słów. Przepisać akapity o najniższej zmienności (4:458, 1:5, 1:34) oraz 2:146–148, gdzie są „świetnie”, „niezawodnie” i „stanowi”/„Dzięki temu”/„pozwala” po 4 razy. Zamienić 8 list z pogrubionym nagłówkiem na prozę. Gotowe fragmenty są w cz. I §8. | S1, S4, S5, S7 | cz. I §1, §3, §8 |

**Następne w kolejce (P2/P3):**
- K7: z `docker-compose.yml` usunąć `redis` i `gateway`; AI Worker przez `depends_on` wymaga redisa, którego nikt nie czyta.
- K8: PNG z przezroczystością zamienia się w czerń, a 16-bitowy PNG saturuje do 255. Dodać limit pikseli w bramie i mapowanie `DecompressionBombError` na `INVALID_ARGUMENT`.
- K13: pakiety Go `dedup`, `cmd/gateway`, `storage` i `grpcclient` nie mają testów; ok. 50 nazwanych testów jest w cz. III §3.3.
- X3: punkt odniesienia pHash/dHash dla tezy z 2.4.4.
- X5: przepustowość bez bramy.
- G1–G6: poprawki wykresów W2, W3, W8, W11, W12.
- `tex/3-code-listings.tex` z `\lipsum` nie trafia do PDF, ale psuje kryterium grep z §12.1.
- Sześć numerowanych równań `align` w rozdz. 2 nie ma etykiet.
- Trzy podpisy rysunków (2:13, 2:31, 2:82) mają zwykłą spację przed `\cite` zamiast `~`.
- `estimated_monthly_savings_usd` w bramie liczy według stawki us-east-1 (K15).

## 0.2. Mapa wniosków na identyfikatory

| Obszar | Identyfikatory | Główne miejsca w raporcie |
|---|---|---|
| Kod bramy i AI Workera | K1–K15 (nowe) | cz. III §1, §2, §4, §7.1 |
| Notatnik `eval_meta` (tryby A/B) | E6–E9 | cz. III §6, §7.3 |
| Notatnik `tune_threshold` (metryka, walidacja) | T + X1, X2 | cz. III §5.2, §7.2 |
| FinOps | F2, F5, F7 | cz. III §1.3, §7.3 |
| Wykresy | R, G1–G6, W1–W12 | cz. III §5.1; cz. I §5 |
| Tekst, streszczenie, Podsumowanie | L1.1, L1.4, L1.5, L5 | cz. I §6–8; cz. III §7.4 |
| Bibliografia i cytowania | L2.4, L2.5, L3.12 | cz. II w całości |
| Styl i JSA | S1–S7 | cz. I §1–4, §8 |

---

## Część I: Tekst, LaTeX i styl (JSA)

Zakres: `WUT-Thesis/main.tex` (treść, bez „Wykazu symboli i skrótów”, w. 115–145) oraz `WUT-Thesis/tex/1-wstep.tex`, `2-tech-stack-overview.tex`, `3-architecture.tex`, `4-ai-module.tex`, `5-experiments-finops.tex`, `6-podsumowanie.tex`. Plik `tex/3-code-listings.tex` nie jest włączany do pracy (uwagi w p. 5 i 6). Numery linii odnoszą się do stanu roboczego gałęzi `thesis/eval-and-revisions` z 28.11.2026 (pliki niezacommitowane). Repozytorium nie było modyfikowane; kompilację kontrolną wykonano na kopii w katalogu tymczasowym.

Oznaczenia: **[W]** — wysoki priorytet (merytoryka / wymóg formalny), **[Ś]** — średni, **[N]** — niski (kosmetyka). Identyfikatory zadań z instrukcji: L…, R…, S….

---

### 1. Statystyki stylu (style_stats) i ryzyko JSA (ocena 1–10 z uzasadnieniem)

#### 1.1. Wynik `python -I scripts/style_stats.py WUT-Thesis/tex/*.tex`

| plik | zdań | śr. słów | ≤10 słów | „, a nie” | „nie jest to / nie oznacza” | „Jest to” |
|---|---:|---:|---:|---:|---:|---:|
| 1-wstep.tex | 22 | 23,5 | 9% | 0 | 0 | 0 |
| 2-tech-stack-overview.tex | 137 | 18,0 | 21% | 2 | 0 | 0 |
| 3-architecture.tex | 138 | 18,5 | 14% | 3 | 0 | 0 |
| 3-code-listings.tex | 1 | 5,0 | 100% | 0 | 0 | 0 |
| 4-ai-module.tex | 199 | 18,6 | 15% | 2 | 1 | 1 |
| 5-experiments-finops.tex | 61 | 23,3 | 13% | 3 | 0 | 0 |
| 6-podsumowanie.tex | 20 | 25,1 | 10% | 0 | 0 | 0 |

#### 1.2. Pomiar uzupełniający (własny skrypt na tych samych funkcjach `clean()`/`sentences()`; liczy też akapity w listach)

| plik | zdań | śr. | odch. std. | CV | ≤10 słów | 11–17 | ≥30 słów | mediana |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| main.tex (tylko streszczenie PL, w. 60–66) | 18 | 23,0 | 12,8 | 0,56 | 17% | 22% | 28% | 20 |
| 1-wstep | 22 | 23,5 | 9,6 | 0,41 | 9% | 18% | 27% | 22 |
| 2 | 140 | 17,6 | 7,8 | 0,44 | 21% | 29% | 7% | 17 |
| 3 | 147 | 17,7 | 8,0 | 0,45 | 20% | 30% | 7% | 18 |
| 4 | 209 | 17,7 | 8,3 | 0,47 | 19% | 30% | 7% | 18 |
| 5 | 61 | 23,3 | 11,5 | 0,49 | 13% | 25% | 30% | 21 |
| 6-podsumowanie | 20 | 25,1 | 9,9 | 0,40 | 10% | 15% | 40% | 27 |

#### 1.3. Interpretacja

- **Rozdziały 3 i 4 spełniają cele z sekcji 11 instrukcji (S1–S3):** średnio 18,5 i 18,6 słowa (cel 16–20), 14–15% zdań ≤10 słów (cel ≤25%), 3 i 2 konstrukcje „…, a nie …” (cel ≤5). W stosunku do pomiaru wyjściowego (12,7 / 13,0 słowa, 38% / 37% krótkich zdań) to pełna realizacja S1.
- **Rozdział 2** jest w normie (18,0; 21%), ale ma największe zagęszczenie słów-wytrychów (p. 3) i list z pogrubionym nagłówkiem.
- **Ryzyko odwrotne w rozdz. 1, 5, 6 i w streszczeniu:** średnia 23–25 słów, mediana 21–27, a 27–40% zdań ma ≥30 słów. Tekst jest jednostajnie „gęsty”: długie zdania złożone łączone „, a…”, „, więc…”, „, natomiast…” jedno po drugim. Zbyt mało krótkich zdań (9–13%) daje niską zmienność rytmu, którą stylometria też wykrywa. Najgorszy jest Podsumowanie (40% zdań ≥30 słów, CV 0,40).
- **Konstrukcje zastrzegające:** „…, a nie …” — 10 w całej pracy (2:88, 2:220, 3:127, 3:129, 3:216, 4:316, 4:431, 5:66, 5:144, 5:215); z nich 2:220, 3:216 i 4:431 to zastrzeżenia dozwolone przez S3 (próg jako odległość; Near Duplicate ≠ kopie SSCD). „Nie jest to” — 1 (4:234, dozwolone: InfoGain nie jest miarą teorioinformacyjną). „Jest to” — 1 (4:281).

#### 1.4. Akapity o najniższej zmienności długości zdań (≥4 zdania)

| miejsce | długości zdań [słowa] | CV | uwaga |
|---|---|---:|---|
| 4-ai-module.tex:458 | 18, 17, 20, 18 | 0,06 | opis DISC2021 — przepisany w p. 8.6 |
| 1-wstep.tex:5 | 23, 28, 27, 28 | 0,08 | otwarcie pracy, cztery długie zdania — p. 8.3 |
| 1-wstep.tex:34 | 19, 16, 21, 15, 18 | 0,12 | układ pracy, pięć razy „Rozdział X …” — p. 8.4 |
| 4-ai-module.tex:318 | 10, 14, 11, 10 | 0,15 | lista testów (dopuszczalne w liście) |
| 2-tech-stack-overview.tex:141 | 13, 15, 20, 15 | 0,16 | CDC/Rabin |
| 3-architecture.tex:33 | 14, 25, 18, 19, 17, 23 | 0,19 | konfiguracja badań |
| 4-ai-module.tex:429 | 18, 14, 25, 20 | 0,21 | opis Near Duplicate |
| 5-experiments-finops.tex:40 | 13, 23, 22, 23 | 0,21 | rozkłady odległości |

#### 1.5. Ocena ryzyka JSA: **4/10** (umiarkowanie niskie)

Uzasadnienie:
- (+) Statystyki zdań w rozdz. 2–4 są „ludzkie” (CV 0,44–0,47, rozrzut 5–40 słów); brak typowych kalek („Warto zauważyć”, „Co więcej”, „W rezultacie”, „Podsumowując” — 0 wystąpień); brak 1. osoby i sztucznego „my”.
- (−) Rozdz. 1, 5, 6 i streszczenie: monotonnie długie zdania (p. 1.3) i powtarzalny szablon „zdanie główne, a/więc/natomiast zdanie podrzędne”.
- (−) 8 list z pogrubionym nagłówkiem i dwukropkiem/myślnikiem (2:42–45, 2:52–55, 2:65–69, 3:11–26, 3:42–50, 3:56–64, 3:220–233, 4:550–568) — typowy artefakt LLM (SKILL §2.2).
- (−) Powtarzalne formuły odsyłające: „…przedstawiono/opisano/omówiono w podrozdziale~\ref{…}” — 6× w rozdz. 2, 5× w rozdz. 3, 6× w rozdz. 4; „wykorzyst*” 8× w rozdz. 2 i 7× w rozdz. 3.
- (−) Gęsty styl asekuracyjny („bez gwarancji…”, „nie obejmuje…”, „czego nie należy utożsamiać…”) — merytorycznie poprawny, ale statystycznie przewidywalny.

---

### 2. Angielskie wtrącenia w nawiasach (tabela, kompletna)

Sprawdzono grepem (`\(ang\.`, `\([A-Za-z…]\)`, `\textit{…}`, `\emph{…}`) i ręcznym czytaniem każdego pliku. Pominięto wykaz skrótów (main.tex:115–145) oraz streszczenie angielskie (main.tex:74–79 — tekst angielski, „(embedding)” jest tam poprawne).

#### 2.1. Wtrącenia w nawiasach (do usunięcia) — SKILL §1.1

| plik:linia | cytat | gotowa zamiana |
|---|---|---|
| main.tex:40 | „Projekt inteligentnej bramy (Gateway) oraz narzędzia CLI do semantycznej deduplikacji danych w systemach Cloud Storage” | Tytuł zatwierdzony przez dziekanat — zmieniać tylko za zgodą promotora. Wersja bez wtrąceń: „Projekt inteligentnej bramy oraz narzędzia CLI do semantycznej deduplikacji danych w chmurowych magazynach obiektowych” |
| main.tex:63 | „przekształca każdy obraz w wielowymiarowy wektor (ang. \emph{embedding}) za pomocą modelu SSCD” | „przekształca każdy obraz modelem SSCD w embedding, czyli wielowymiarowy wektor cech,” |
| 2-tech-stack-overview.tex:43 | „\textbf{Zasobniki (ang. \textit{Buckets})}” | „Zasobniki” (najlepiej w prozie zamiast listy z pogrubieniem) |
| 2-tech-stack-overview.tex:44 | „\textbf{Obiekty (ang. \textit{Objects})}” | „Obiekty” |
| 2-tech-stack-overview.tex:44 | „unikalny klucz (ang. \textit{Key})” | „unikalny klucz” |
| 2-tech-stack-overview.tex:67 | „\textbf{Transfer (Data Egress)}” | „Transfer wychodzący” |
| 2-tech-stack-overview.tex:86 | „klucz główny (ang. \textit{primary key})” | „klucz główny” |
| 2-tech-stack-overview.tex:86 | „klucza partycji (ang. \textit{partition key})” | „klucza partycji” |
| 2-tech-stack-overview.tex:86 | „klucz sortowania (ang. \textit{sort key})” | „klucz sortowania” |
| 2-tech-stack-overview.tex:101 | „kryptograficznych funkcji skrótu (ang. \textit{hashing algorithms})” | „kryptograficznych funkcji skrótu” (angielski odpowiednik i tak jest nieścisły: „hashing algorithms” ≠ „cryptographic hash functions”) |
| 2-tech-stack-overview.tex:107 | „\subsubsection{Algorytm MD5 (\textit{Message-Digest Algorithm 5})}” | „\subsubsection{Algorytm MD5}” |
| 2-tech-stack-overview.tex:124 | „Funkcja $\mathrm{Ch}$ (ang. \textit{choose})” | „Funkcja wyboru $\mathrm{Ch}$” |
| 2-tech-stack-overview.tex:124 | „$\mathrm{Maj}$ (ang. \textit{majority})” | „funkcja większości $\mathrm{Maj}$” |
| 2-tech-stack-overview.tex:139 | „Porcjowanie zależne od treści (ang. \textit{Content-Defined Chunking}, CDC)” | „Porcjowanie zależne od treści (CDC)” — skrót wprowadzono już w 1-wstep.tex:9 |
| 2-tech-stack-overview.tex:146 | „identycznych plików binarnych (\textit{bit-to-bit})” | „plików identycznych bajt po bajcie” |
| 2-tech-stack-overview.tex:148 | „skróty percepcyjne (ang. \textit{perceptual hashing}, np. pHash)” | „skróty percepcyjne, np. pHash,” |
| 2-tech-stack-overview.tex:151 | „\subsection{Reprezentacja semantyczna i wektoryzacja obrazów (Embeddings)}” | „\subsection{Reprezentacja semantyczna i wektoryzacja obrazów}” |
| 2-tech-stack-overview.tex:154 | „w systemach wizji komputerowej (ang. \textit{Computer Vision})” | „w systemach widzenia komputerowego” („wizja komputerowa” to kalka) |
| 2-tech-stack-overview.tex:160 | „konwolucyjne sieci neuronowe (ang. \textit{Convolutional Neural Networks}, CNN)” | „konwolucyjne sieci neuronowe (CNN)” |
| 2-tech-stack-overview.tex:163 | „gęsty wektor (ang. \textit{dense vector})” | „gęsty wektor” |
| 2-tech-stack-overview.tex:166 | „uśrednianie wartości każdego kanału (ang. \textit{Average Pooling})” | „uśrednianie wartości każdego kanału” |
| 2-tech-stack-overview.tex:166 | „uogólnione uśrednianie potęgowe (ang. \textit{Generalized Mean Pooling}, GeM)” | „uogólnione uśrednianie potęgowe (GeM)” |
| 2-tech-stack-overview.tex:171 | „wyboru wartości maksymalnej (ang. \textit{Max Pooling})” | „wyboru wartości maksymalnej” |
| 2-tech-stack-overview.tex:177 | „uczenie samonadzorowane (ang. \textit{self-supervised learning})” | „uczenie samonadzorowane” |
| 2-tech-stack-overview.tex:180 | „pobiera partię (ang. \textit{batch}) $N$ obrazów” | „pobiera partię $N$ obrazów” |
| 2-tech-stack-overview.tex:180 | „dwie losowo zmodyfikowane wersje (ang. \textit{augmentations})” | „dwie augmentacje, czyli losowo zmodyfikowane wersje,” |
| 2-tech-stack-overview.tex:190 | „wykorzystującym spadek gradientu (ang. \textit{Stochastic Gradient Descent})” | „opartym na stochastycznym spadku gradientu” (polski termin w nawiasie był też niepełny — brakowało „stochastyczny”) |
| 3-architecture.tex:127 | „Porcjowanie zależne od treści (ang. \textit{Content-Defined Chunking}, CDC)” | „Porcjowanie CDC” — trzecie rozwinięcie tego samego skrótu (po 1:9 i 2:139) |
| 4-ai-module.tex:8 | „\subsection{Ekstrakcja cech i model SSCD (Self-Supervised Descriptor)}” | „\subsection{Ekstrakcja cech i model SSCD}”; skrót rozwinąć raz po polsku przy pierwszym użyciu w tekście ciągłym (2:163): „model SSCD (samonadzorowany deskryptor do wykrywania kopii)”. Uwaga: angielskie rozwinięcie w tytule jest też niepełne (brak „for Copy Detection”) |
| 4-ai-module.tex:34 | „SSCD (DISC, adv.+mixup)” (tabela) | „SSCD (DISC, rozszerzone przekształcenia i mixup)” |
| 4-ai-module.tex:55 | „zestaw rozszerzony (ang. \textit{advanced augmentations})” | „rozszerzony zestaw przekształceń” |
| 4-ai-module.tex:192 | „HNSW (ang. \textit{Hierarchical Navigable Small World})” | „HNSW”; rozwinięcie po polsku przenieść do pierwszego użycia w tekście ciągłym, 2-tech-stack-overview.tex:225: „Indeksy przybliżone, w tym hierarchiczny graf nawigowalnego małego świata (HNSW), …” |
| 4-ai-module.tex:409 | „\subsection{Ewaluacja i strojenie progów podobieństwa (Threshold Tuning)}” | „\subsection{Metoda strojenia progu podobieństwa}” (rozróżnia też tytuł 4.4 od 5.2 — dziś prawie identyczne) |
| 5-experiments-finops.tex:37 | „\subsection{Strojenie progów podobieństwa (Threshold Tuning)}” | „\subsection{Wyniki strojenia progu podobieństwa}” |
| 5-experiments-finops.tex:115 | „\subsection{Wydajność potoku deduplikacyjnego (Pipeline Performance)}” | „\subsection{Czas przetwarzania w AI Workerze}” (tytuł zgodny z tym, co sekcja faktycznie mierzy — por. p. 7.4) albo „\subsection{Wydajność potoku deduplikacyjnego}” po wykonaniu trybu B |

Pozostałe nawiasy z łacińskimi literami są poprawne: nazwy własne (`(FinOps)`, `(SimCLR i SSCD)`, `(techniki MixUp i CutMix)`, `(InfoGain)`), polskie rozwinięcia skrótów (`(CDC)` w 1:9, `(EiTI)`, `(PW)`, `(AUC)`, `(WRU)`, `(RRU)`), oznaczenia matematyczne i kohorty. `(BLOB)` w 2:35 to skrót z wykazu — dopuszczalny.

#### 2.2. Angielskie glosy i anglicyzmy bez nawiasu (do rozważenia)

| plik:linia | cytat | zamiana |
|---|---|---|
| main.tex:61 | „w serwisach e-commerce” | „w sklepach internetowych” |
| main.tex:40, 67 | „Cloud Storage” (tytuł, słowa kluczowe) | tytuł — jw.; w słowach kluczowych można zostawić |
| 2-tech-stack-overview.tex:35 | „usługa typu \textit{Object Storage}” | „magazyn obiektowy” |
| 2-tech-stack-overview.tex:64 | „modelem płatności \textit{Pay-As-You-Go}” | dopuszczalne (nazwa modelu); ujednolicić kursywę — w main.tex:61, 2:21 bez kursywy |
| 2-tech-stack-overview.tex:86 | „niską latencję dostępu” | „małe opóźnienie dostępu” |
| 3-architecture.tex:70 (2×) | „obsługi I/O”, „podczas I/O” | „operacji wejścia-wyjścia” |
| 3-architecture.tex:70, 122 | „goroutines” (angielska liczba mnoga w polskim zdaniu) | „gorutyny” albo konsekwentnie `\texttt{goroutine}` z polską odmianą |
| 3-architecture.tex:159 | „haszowany fragment” | „fragment, z którego liczono skrót” |

---

### 3. AI-slop i sztuczne konstrukcje (tabela + liczniki per plik)

#### 3.1. Liczniki (bez komentarzy LaTeX i wykazu skrótów)

| plik | słowa z listy SKILL §2.1 i S7 | „stanowi” | „pozwala/pozwalają (na)” | „umożliwia” | „Dzięki temu/czemu” | „Z tego powodu” | „Ponadto” | listy z pogrubionym nagłówkiem | „przedstawiono/opisano/omówiono” | „wykorzyst*” |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| main.tex (streszczenie, załączniki) | 0 | 0 | 1 („pozwalają na”) | 1 | 1 | 0 | 0 | 0 | 1 | 1 |
| 1-wstep | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| 2 | 1 („niezawodnie”) + „świetnie” | 4 | 4 | 2 | 4 | 1 | 0 | 3 | 6 | 8 |
| 3 | 0 | 2 | 4 | 1 | 0 | 0 | 1 | 4 | 5 | 7 |
| 4 | 0 | 1 | 1 | 0 | 2 | 1 | 1 | 1 | 6 | 1 |
| 5 | 1 („istotne”) | 0 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| 6-podsumowanie | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

Kalki „Warto zauważyć”, „Należy podkreślić”, „Co więcej”, „W rezultacie”, „Podsumowując”, „Z jednej strony…”, „kluczowy”, „fundamentalny”, „kompleksowy”, „holistyczny”, „dynamiczny”, „bezproblemowy”, „solidny”, „zaawansowany”, „nowoczesny”, „szeroki wachlarz”, „w dobie”, „W kontekście” — **0 wystąpień**. Pierwsza osoba l.p. i „my” — **0 wystąpień**.

#### 3.2. Konkretne miejsca i zamienniki (S7, S4, S5)

| plik:linia | cytat | zamiennik |
|---|---|---|
| main.tex:61 | „pozwalają na niemal nieograniczoną skalowalność przechowywania danych” | „skalują się praktycznie bez ograniczeń” |
| main.tex:61 | „utrzymywanie redundantnych danych generuje wysokie koszty” | „każda zbędna kopia kosztuje proporcjonalnie do zajętego miejsca” |
| main.tex:61 | „okazuje się w takiej sytuacji niewystarczające. Ze względu na tzw. efekt lawinowy…” | „tu zawodzi. Wskutek efektu lawinowego…” |
| main.tex:63 | „która wykorzystuje modele sztucznej inteligencji do analizy semantycznej” | „która analizuje treść obrazów modelem sieci neuronowej” |
| main.tex:63 | „Dzięki temu duplikaty gorszej jakości są odrzucane” | „Duplikat gorszej jakości jest odrzucany, a lepszy zastępuje zapisaną wersję.” |
| main.tex:65 | „umożliwiającym wydajne wyszukiwanie najbliższych sąsiadów” | „z indeksem HNSW do przybliżonego wyszukiwania najbliższego sąsiada” |
| main.tex:65 | „przynosi wymierne korzyści finansowe” | „obniża łączny koszt” |
| 2:5 | „Rozdział uzasadnia ten wybór: pokazuje, …” (S5) | zacząć od tezy: „Koszt przechowywania w AWS rośnie z każdą kopią, skróty kryptograficzne wykrywają tylko kopie identyczne, a model SSCD z odległością kosinusową w PostgreSQL zamyka tę lukę.” |
| 2:17 | „stanowi zbiór usług chmurowych” | „to zbiór ponad dwustu usług chmurowych” |
| 2:21 | „Zależność ta stanowi bezpośrednią motywację dla deduplikacji” | „Z tej zależności wynika sens deduplikacji” (też błąd: „motywacja dla” → „motywacja do”) |
| 2:35 | „ułatwia rozpraszanie danych, zapewniając wysoką dostępność i łatwość skalowania” | „ułatwia rozpraszanie danych między węzłami i skalowanie bez reorganizacji drzewa katalogów” |
| 2:43–44, 2:53–54, 2:66–68 | listy `\item \textbf{X} -- …` | zamienić na 2–3 zdania prozy (SKILL §2.2) |
| 2:86 | „zapewniająca stałą, niską latencję dostępu przy dużych wolumenach zapisu i odczytu” | „o czasie odczytu po kluczu niezależnym od rozmiaru tabeli” (+ liczba z dokumentacji, jeśli jest w `aws_dynamodb_docs`) |
| 2:92 | „Dzięki temu dokładne duplikaty są odrzucane przed uruchomieniem modelu…” (akapit jednozdaniowy) | dołączyć do 2:90: „Duplikat binarny kończy więc przetwarzanie przed wywołaniem modelu, co zmniejsza liczbę inferencji i czas odpowiedzi.” |
| 2:104 | „W rozwiązaniach produkcyjnych najczęściej opiera się to na algorytmach MD5…” | „W praktyce stosuje się najczęściej MD5 lub funkcje z rodziny SHA-2.” |
| 2:146 | „funkcje skrótu świetnie sprawdzają się przy wykrywaniu…” | „funkcje skrótu dobrze wykrywają…” (p. 8.5) |
| 2:148 | „Z tego powodu ani algorytmy…, ani proste skróty percepcyjne nie pozwalają niezawodnie powiązać…, co wymusza zastosowanie mechanizmów analizy semantycznej” | „Ani SHA-256, ani proste skróty percepcyjne nie wiążą więc dwóch wersji obrazu odpornie na przekształcenia; system porównuje dlatego wektory cech.” (p. 8.5) |
| 2:160 | „Podstawą większości współczesnych modeli wizyjnych są…” | „Wiele modeli wizyjnych, w tym ResNet-50, opiera się na…” |
| 2:163 | „Popularna architektura ResNet-50” | „Architektura ResNet-50” |
| 2:177 | „wymaga uprzedniego zebrania rozległego zbioru treningowego” | „wymaga dużego zbioru treningowego” |
| 2:195 | „Dzięki temu model lepiej odróżnia rzeczywiste kopie…” | „Regularyzacja pomaga odróżnić rzeczywiste kopie…” |
| 2:201 | „Dzięki temu pliki takie jak…” | „Oryginał w PNG i jego pomniejszona kopia JPEG dają więc wektory…” |
| 2:212 | „Wartość ta stanowi punkt wyjścia do doboru progu” | „Od tej wartości zaczyna się dobór progu” |
| 2:225 | „pozwalają przyspieszyć wyszukiwanie” | „przyspieszają wyszukiwanie” |
| 2:232 | „gRPC umożliwia wywoływanie metod zdalnej usługi” | „W gRPC klient wywołuje metody zdalnej usługi” |
| 2:234 | „Umożliwia to przesyłanie obrazu we fragmentach” | „Obraz można więc przesłać we fragmentach” |
| 3:5 | „…a w tym rozdziale uwzględniono jedynie ich miejsce w potoku.” (S2/S5) | usunąć zdanie — odsyłacz wystarcza |
| 3:9–26 | lista 5 wymagań `\textbf{…:}` | zostawić listę (wymagania to naturalna lista), ale bez pogrubień i dwukropków, albo tabela wymagań funkcjonalnych i niefunkcjonalnych (lepiej dla recenzenta PW) |
| 3:19 | „umożliwienie podmiany podobnego obrazu” | „podmiana podobnego obrazu na wersję o wyższej jakości” |
| 3:42–50, 3:56–64 | listy dwuelementowe z pogrubieniem | proza: „Brama w Go obsługuje…, a AI Worker w Pythonie…” |
| 3:52 | „Rozdzielenie tych zadań wykorzystuje odpowiednio model obiektowy, odczyty według klucza i operacje na wektorach” | „Każdy magazyn obsługuje typ dostępu, do którego go zaprojektowano: S3 — obiekty, DynamoDB — odczyt po kluczu, pgvector — wyszukiwanie wektorowe” |
| 3:72 | „Rozdzielenie usług pozwala zmieniać przygotowanie obrazu…” | „Przygotowanie obrazu i inferencję można więc zmieniać bez…” |
| 3:122 | „…; nie zbudowano oddzielnych grup goroutines połączonych kanałami…” (S3, L3.4) | „…; etapy nie są osobnymi grupami gorutyn połączonymi kanałami, jak w klasycznym wzorcu potoków Go~\cite{go_pipelines}.” albo usunąć drugą część |
| 3:255 | „…czego nie należy jednak utożsamiać z gwarancją konfiguracji każdego środowiska, do którego zostanie podłączona brama” (S3) | „Skrypt inicjalizacyjny nie włącza wersjonowania zasobnika; w innym środowisku może ono być włączone.” |
| 3:271 | „…; ponadto S3 rozlicza zachowane wersje…” | „. S3 rozlicza też zachowane wersje…” |
| 3:290 | „Próg buforowania 20 MiB dotyczy pojedynczego strumienia…” — powtórzenie 3:209 (S4) | usunąć |
| 4:5 | „…a ten rozdział obejmuje elementy potrzebne do zrozumienia decyzji podejmowanej przez AI Workera.” (L4.1, S5) | usunąć |
| 4:15 | „Z tego powodu sieci wytrenowane z nadzorem…” | „Sieci wytrenowane z nadzorem… nie nadają się więc do tego zadania” |
| 4:133 | „Dla wektorów jednostkowych zachodzi ponadto:” | „Dla wektorów jednostkowych zachodzi też:” |
| 4:281 | „Jest to globalny kontrast RMS. Peli wskazuje…” | „Tak zdefiniowany składnik to globalny kontrast RMS; Peli wskazuje…” |
| 4:548–568 | „Przy interpretacji wyników należy uwzględnić następujące ograniczenia:” + lista 5× `\textbf{X.}` | proza w 2–3 akapitach albo lista bez pogrubionych nagłówków |
| 4:570 | „Strojenie progu wymaga więc dwóch pomiarów: …” (zamknięcie-streszczenie, S5) | usunąć albo skrócić do jednego zdania odsyłającego do 5.2 |
| 5:142 | „korelacja … wynosi zaledwie 0,06, choć obrazy DISC2021 mają co najwyżej…” | „współczynnik Spearmana … wynosi 0,06, przy czym obrazy DISC2021 mają co najwyżej…” („choć” wprowadza fałszywą przeciwstawność) |
| 5:215 | „Model ma trzy istotne założenia.” | „Wynik modelu zależy od trzech założeń.” |

#### 3.3. Meta-komentarze o pochodzeniu tekstu / historii prac (S2)

| plik:linia | cytat | zamiana |
|---|---|---|
| 4:450–451 | „Powtórzenie wcześniejszego wariantu z 200 losowymi parami każdej klasy (ziarno 7) w celu porównania z poprzednią wersją pomiaru.” | „Wyznaczenie tych samych statystyk na losowej próbie 200 par każdej klasy (ziarno 7), aby ocenić wpływ liczności próby.” |
| 5:40 | „Wariant z 200 losowymi parami każdej klasy, liczony z tym samym ziarnem co wcześniejsza wersja notatnika, odtwarza dawne statystyki z dokładnością do \(4\cdot10^{-5}\).” | „Na próbie 200 par każdej klasy statystyki różnią się od wartości dla wszystkich par o mniej niż 0,01 (tabela~\ref{tab:tune-threshold}).” — czytelnik nie zna „wcześniejszej wersji notatnika” |
| 1:26 | „Tekst złożono w systemie \LaTeX{}~\cite{goossens93} z użyciem szablonu…, a rysunki schematów przygotowano w pakiecie TikZ.” | dopuszczalne (autor chce zachować `goossens93`), ale to wypełniacz (S4); można skrócić do jednego zdania w ostatnim akapicie Wstępu |

---

### 4. Literówki, gramatyka, typografia

#### 4.1. Gramatyka i poprawność

| plik:linia | problem | poprawka |
|---|---|---|
| 2:21 | „motywację dla deduplikacji” — błędny rząd | „motywację do deduplikacji” / „uzasadnia deduplikację” |
| 2:38 | „Architektura danych: Zasobniki i Obiekty” — wielkie litery w środku tytułu | „Architektura danych: zasobniki i obiekty” |
| 2:104 | „najczęściej opiera się to o/na algorytmach” — „to” bez odniesienia | p. 3.2 |
| 2:146 | „zmiana nawet jednego bajtu (np. ponowna kompresja JPEG, zmiana rozdzielczości, …)” — przykłady nie są zmianą jednego bajtu (błąd logiczny) | p. 8.5 |
| 2:177 | „zbioru DISC21” | „zbioru DISC2021” (w pracy 29× DISC2021) |
| 2:234 | „W bramie Go i AI Workerze Python” — brak odmiany i przyimka | „W bramie napisanej w Go i w AI Workerze napisanym w Pythonie” |
| 3:218 | „pierwsza wskazuje kandydata, druga rozstrzyga decyzję, i obie wykonuje AI Worker” — pleonazm „rozstrzyga decyzję”, zbędny przecinek przed „i” | „pierwsza wskazuje kandydata, druga podejmuje decyzję; obie wykonuje AI Worker…” |
| 3:222, 3:229 | „Przyjmowany jest zapis obrazu.” — nienaturalna strona bierna | „Brama zapisuje obraz.” |
| 3:286 | „przy minimum jednego zadania” | „przy czym najmniejsza dopuszczalna wartość to 1” |
| 5:5, 5:101 | „przepuszcza 1,2% par różnych przedmiotów” / „przepuszcza 1254 … par” — dwuznaczne („przepuszcza” = nie zatrzymuje?) | „uznaje za duplikaty 1,2% par różnych przedmiotów” |
| 6:7 | „lokalny indeks wektorowy zwraca dodatkowe operacje API po około 3,6 dnia” — błąd znaczeniowy | „koszt dodatkowych operacji API i indeksu wektorowego zwraca się po około 3,6 dnia” |
| main.tex:180 | „Bramę uruchamia się z katalogu \texttt{services/gateway}, np. dla katalogu zdjęć.” — urwana konstrukcja | „Bramę uruchamia się z katalogu \texttt{services/gateway}; poniższe polecenie przetwarza katalog zdjęć.” |
| 2:6 (komentarz) | „wogole” | „w ogóle” (tylko komentarz, nie trafia do PDF) |

#### 4.2. Myślniki i łączniki

- Nie znaleziono błędnego „ - ” (dywiz ze spacjami) w tekście ciągłym. Pauza ` -- ` ze spacjami i półpauza bez spacji w zakresach (`1--16`, `\eqref{…}--\eqref{…}`) są użyte poprawnie. `---` występuje tylko w komentarzach-separatorach.
- „klucz--wartość” (półpauza) — konsekwentnie w main.tex:65, 2:5, 2:51, 2:86; dopuszczalne. Tak samo „precyzja--czułość” (4:15), „zapytanie--referencja” (4:458, 5:25).
- Flagi CLI wszędzie jako `\texttt{-{}-…}` (L2.7, L3.10) — brak `\texttt{--`. ✔

#### 4.3. Spacje nierozdzielające i jednostki

| plik:linia | problem | poprawka |
|---|---|---|
| 2:13 | „Wikimedia Commons \cite{commons_wikimedia_aws}” | `Commons~\cite{…}` |
| 2:31 | „AWS Architecture Icons \cite{aws_architecture_icons}” | `Icons~\cite{…}` |
| 2:82 | jw. | `Icons~\cite{…}` |
| 4:21–22 | „Opracowanie własne na podstawie↵\cite{pizzi2022sscd}” (złamanie wiersza = spacja łamliwa) | `na podstawie~\cite{pizzi2022sscd}` |
| 2:44 | „do 50 TB” | `do 50~TB` |
| 1:19 (tabela) | `\ref{chap:przeglad-technologii}, \ref{sec:architektura-systemu}` | dopuszczalne w tabeli |

Pozostałe odwołania mają `~` (sprawdzono skryptem wszystkie `\cite`, `\ref`, `\eqref`). Liczby: przecinek dziesiętny konsekwentnie (`0{,}60`, `97,8\%`, `0,0245~USD`), separatory tysięcy `\,` (`101\,627`, `8\,294\,400`, `10\,000`) ✔; kropka dziesiętna tylko w identyfikatorach i wersjach (Go 1.26, LocalStack 3.7, CC BY-NC 4.0, `--threshold 0.60` w kodzie) ✔. Drobna niekonsekwencja: liczba 1395 bez separatora, a 10\,000 z separatorem — zgodne z normą (separator od 5 cyfr), OK.

#### 4.4. Niespójna terminologia (S6)

| termin | wystąpienia | zalecenie |
|---|---|---|
| „duplikat binarny” vs „dokładny duplikat” | binarny: ch1, ch3, ch4, ch6 (12×); dokładny: main.tex:65, 2:19, 2:88, 2:92 (4×) | jeden termin: „duplikat binarny” |
| „duplikat percepcyjny” vs „semantyczny” vs „kopia po przekształceniach” | percepcyjny: 3:5, 4:5; semantyczny: 5:178, tytuł; „kopie po przekształceniach”: 1:7, 3:14 | „duplikat semantyczny” (zgodnie z tytułem i nazwą zdarzenia `semantic_duplicate`) |
| DISC / DISC21 / DISC2021 | DISC21 2:177; DISC 2:212, tabela 4:34 | „DISC2021” w tekście ciągłym |
| „MixUp i CutMix” vs „mixup i cutmix” | 2:180 vs 4:55 | jedna pisownia |
| `Repository.resolve` vs `EmbeddingRepository.resolve` | 3:294 vs 4:352, 4:369 (kod: `db.py:64` klasa `EmbeddingRepository`) | `EmbeddingRepository.resolve` |
| „miara kosinusowa” vs „odległość kosinusowa” | 2:5, 2:198 (tytuł), 4:5 | gdy chodzi o działanie systemu — „odległość kosinusowa” (L1.1) |
| „brama”/„gateway”, „zasobnik”/„bucket” | „Gateway” tylko w tytule; „bucket” tylko w 2:43 (do usunięcia, p. 2) | ✔ spójne |
| odmiana „AI Worker” | AI Workera 14×, AI Workerze 9×, AI Workerem 3×; błąd tylko w 2:234 („AI Workerze Python”) | ✔ poza 2:234 |
| skróty bez rozwinięcia przy pierwszym użyciu | HNSW (1:18 tabela, 2:225), SSCD (main.tex:63, 1:9), TCP i TLS (3:77, 3:113), SSE-KMS/SSE-C (2:53), UHD (4:252), SSIM (4:232), RDS, EC2, SQS (5, 6) | rozwinąć raz po polsku albo nazwą oficjalną; TCP/TLS/UHD/SSIM nie ma w wykazie skrótów |

---

### 5. Odwołania wewnętrzne, etykiety, skład tabel i rysunków (incl. main.log)

#### 5.1. Mechaniczne porównanie `\label` ↔ `\ref/\eqref/\autoref/\cref` (main.tex + tex/*.tex + tex/fig/*.tex, bez komentarzy)

- **(a) Odwołania do niezdefiniowanych etykiet: brak.** Kompilacja kontrolna (pdflatex → biber → pdflatex ×2 na kopii katalogu) daje 0 ostrzeżeń „Reference/Citation undefined”, 66 stron.
- **Etykiety zdefiniowane wielokrotnie: brak.** `fig:cdc-lookup-algo` i `fig:full-hash-continue-algo` wskazują ten sam rysunek celowo (L3.6).
- **(b) Etykiety bez odwołania:** `chap:wstep` (1:3), `subsubsec:tech-cdc` (2:137), `eq:tech-gem` (2:168), `eq:tech-koleo` (2:192), `subsec:tech-pgvector` (2:223), `subsec:tech-grpc-protobuf` (2:230), `subsec:logiczny-potok` (3:118), `subsec:logika-decyzyjna` (3:214), `eq:clamped-ratio` (4:243), `eq:q-sharpness` (4:265 — objęta zakresem `\eqref{eq:q-resolution}--\eqref{eq:q-contrast}`, więc OK), `sec:metodologia-eksperymentu` (5:9). Dla rozdziałów i sekcji to nie błąd. **[N]** Równania `eq:tech-gem`, `eq:tech-koleo`, `eq:clamped-ratio` warto przywołać w tekście (SKILL §1.2), np. „…funkcją \eqref{eq:clamped-ratio}”. Nie usuwać etykiet (reguła instrukcji).
- **(c) Obiekty, których pierwsze odwołanie jest po obiekcie (w kolejności źródła):**
  - `fig:aws-icon` (2:10–15, odwołanie 2:17), `fig:aws-s3-icon` (2:28–33 → 2:35), `fig:aws-dynamodb-icon` (2:79–84 → 2:86) — środowisko `figure` stoi przed akapitem, który je przywołuje. **[N]** Przenieść `figure` za akapit.
  - `lst:dedup-proto` (listing 3:79–109, odwołanie 3:111) — listing nie jest obiektem ruchomym, więc czytelnik widzi go przed odwołaniem. **[N]** Dodać zapowiedź w 3:77: „…wygenerowano kod dla obu języków (listing~\ref{lst:dedup-proto})”.
  - `fig:full-hash-continue-algo` (3:153 → 3:184) — ten sam rysunek przywołany wcześniej przez `fig:cdc-lookup-algo` (3:146). OK.
- **`\eqref` do nie-równań / `\ref` do równań:** brak. ✔
- **Równania numerowane bez etykiety [Ś]:** trzy środowiska `align` w 2:120–123, 2:125–128, 2:130–133 dają 6 numerów (2.1–2.6), do których nic się nie odwołuje. Zamienić na `align*` albo dodać etykiety `eq:tech-ch-maj`, `eq:tech-sigma`, `eq:tech-sigma-small` (nowe etykiety są dozwolone).
- **Listing bez podpisu [N]:** zapytanie SQL w 4:203–209 nie ma `caption` ani `label` (to blok w tekście, więc dopuszczalne; dla spójności z `lst:dedup-proto` można dodać podpis „Zapytanie o najbliższego sąsiada. Opracowanie własne.” i odwołanie).

#### 5.2. Podpisy, źródła, położenie `\label`

- Wszystkie `figure` i `table` mają `\label` **po** `\caption` (poprawnie) i źródło w podpisie („Opracowanie własne…”, „Źródło: …”). ✔
- Podpisy tabel są nad tabelą, rysunków — pod rysunkiem. ✔
- Brak pseudorysunków ASCII: rysunki 3.1–3.3 i 4.1–4.3 to TikZ (`tex/fig/*.tex`), wykresy rozdz. 4–5 to PDF. Pliki graficzne istnieją (`ch4/infogain-obszar.pdf`, `ch5/w1…w3, w8, w11, w12`). ✔
- `[!h]` w 1:11, 1:28, 2:10, 2:28, 2:79, main.tex:205, 220 → LaTeX zgłasza „`!h` float specifier changed to `!ht`” (2×). **[N]** Użyć `[!htbp]` jak w rozdz. 3–5.
- Podpis rys. 3.3 (3:251) mówi o „ramkach `opt`”, a specyfikacja R4 w instrukcji o `alt`; plik `fig/sekwencja.tex` rzeczywiście używa etykiet „opt: …” — podpis zgodny z rysunkiem. ✔ Lista kroków w 3:239–244 pomija `HeadObject`, który rysunek pokazuje przed zapisem JSON; opisuje go dopiero 3:257. **[N]** Dopisać w kroku 1: „Przy statusie `replaced` brama najpierw odczytuje rozmiar poprzedniego obrazu (`HeadObject`).”

#### 5.3. Szerokość tabel i przepełnienia — świeża kompilacja kontrolna

**Uwaga [Ś]: `WUT-Thesis/main.log` w repozytorium jest nieaktualny** (22.11.2026 22:46, wcześniej niż ostatnie zmiany w `main.tex`, `tex/2`, `tex/3`, `tex/4` z 23:14–23:16; log wciąż wczytuje `HybridArchitectureDiagram.drawio.png` i zgłasza przepełnienia w nieistniejących już akapitach 3:488–497, 3:564–573). Co gorsza, przy kompilacji z `-output-directory` pdflatex czyta stary `WUT-Thesis/main.aux` z katalogu bieżącego, co daje fałszywe 74 niezdefiniowane odwołania. Przed oddaniem trzeba przebudować pracę w katalogu `WUT-Thesis` (`latexmk -pdf main.tex`).

Wynik czystej kompilacji (kopia katalogu, 66 stron):

| miejsce | przepełnienie | przyczyna / poprawka |
|---|---:|---|
| 2:214–215 | 0,77 pt | `\texttt{pgvector}` na końcu wiersza — pomijalne |
| 3:242 | 3,82 pt | `\texttt{FILE\#\allowbreak<file\_name>/\allowbreak META}` — dodać `\allowbreak` po `FILE\#` i przed `CHUNK\#` |
| 3:257 | 3,53 pt | `\texttt{HeadObject}` — przeredagować („…odczytywany jest operacją `HeadObject`” na początku zdania) |
| 3:296 | 4,33 pt | `\texttt{SELECT ... FOR UPDATE}` — `\texttt{SELECT\allowbreak{} ...\allowbreak{} FOR UPDATE}` |
| 4:163–182 (tab. `tab:pg-schema`) | 1,34 pt | tabela minimalnie szersza niż `\linewidth`: kolumna `|l|` z „`BIGSERIAL`, klucz główny”; zmienić `p{0.45\textwidth}` na `p{0.42\textwidth}` |
| bibliografia (4 pozycje) | 5,7 / 16,2 / 14,9 / **30,3 pt** | długie URL-e (`documentation-overview/dynamodb`, `amazondynamodb/latest/developerguide/…`, `AmazonS3/…/versioning-…`) i tytuł `pertuz2013focus` — poza zakresem `.tex`; dla URL-i pomaga `\setcounter{biburlnumpenalty}{100}` (preambuła zablokowana — tylko za zgodą autora) |

Brak przepełnień > 5 pt w tekście głównym (kryterium z 12.1 spełnione). Dodatkowo: „Package caption Warning: Unused `\captionsetup[figure]`” (main.tex:164 — załączniki nie mają rysunków; pomijalne).

#### 5.4. Inne ustalenia składu

- **[Ś] Bibliografia: 73 zduplikowane klucze** w `bibliografia.bib` (165 wpisów, cały plik wklejony dwukrotnie, np. `awsQuery` w w. 375 i 988, `aws_sqs_standard` w w. 496 i 1109). Biber zgłasza 73 „Duplicate entry key … skipping” i bierze pierwszą kopię. Jeśli druga kopia ma poprawione pola, poprawki giną. Stan obecny także w HEAD. (Plik `.bib` wolno tylko uzupełniać, więc trzeba to uzgodnić z autorem.)
- **[Ś] `tex/3-code-listings.tex`** — pozostałość szablonu (`\section{Code listings}`, `\lipsum`, listingi HTML i C++). Nie jest włączany, ale kryterium 12.1 („grep po `tex/` nie znajduje `lipsum`”) jest przez niego niespełnione. Usunąć plik.
- Kryterium grep z 12.1: `ViT` występuje w 4:31 („DINO ViT-B/16” w tabeli wyników z pracy SSCD). To uzasadniony punkt odniesienia, a nie opis modelu systemu; wyjątek warto odnotować w raporcie etapu.
- Dwa niemal identyczne tytuły: 4.4 „Ewaluacja i strojenie progów podobieństwa” i 5.2 „Strojenie progów podobieństwa”. Propozycja w p. 2.1.

---

### 6. Spójność liczb i twierdzeń między rozdziałami; placeholdery

#### 6.1. Liczby występujące w więcej niż jednym miejscu

| wartość / twierdzenie | streszczenie (main.tex) | rozdz. 1 | rozdz. 4 | rozdz. 5 | rozdz. 6 | zgodność |
|---|---|---|---|---|---|---|
| domyślny próg 0,60 = maks. odległość | 65, 78 (EN) | — | 364, 454, 500 | 5, 96, 101 | 7 | ✔ (także 2:220, 3:216) |
| TPR 97,8% / FPR 1,2% (Near Duplicate, t = 0,60) | 65, 78 | — | — | 5 (1,2%), 58–59, 96 (1,234) | 7 | ✔ |
| 61% kopii DISC2021, 0 FP na 400 parach | 65, 78 | — | — | 5, 96 (61,0), 101 | 7 | ✔ |
| 1254 / 101 627 par FP | — | — | 440 (101 627) | 59, 101 | — | ✔ (1254/101627 = 1,234%) |
| próg 0,57 (FPR ≤ 1%) i 0,32 (FPR ≤ 0,1%, TPR 41%) | — | — | — | 101 (0,57 → 96,7%) | 7 | ✔ |
| FPR = 0 do 0,73 przy TPR 75% | — | — | — | 101 | — | jedno miejsce |
| zwrot lokalnego indeksu ≈ 3,6 dnia | 65, 78 | — | — | 188 (0,12 mies.), 197 („kilku dni”) | 7 | ✔ (0,12 × 30 = 3,6) — **ale** streszczenie pomija założenie F = 0 (zerowy koszt maszyny lokalnej), które rozdz. 5:215 i 6:7 wyraźnie zastrzegają **[Ś]** |
| RDS od ≈ 1361 GB | 65, 78 | — | — | 191 (1360,52), 5 („ponad tysiąca GB”) | 7 | ✔ |
| S3 Vectors ≈ 20 dni | — | — | — | 189 (0,65 mies.), 197 | 7 | ✔ |
| µAP 61,5% → 72,5% (normalizacja zbiorem tła) | — | — | 34, 124 | — | 11 | ✔, ale w 6:11 **brak `\cite{pizzi2022sscd}`** |
| 456 zdjęć / 64 grupy / 2113 par poz. | — | — | 429, 436, 439 | 23 | — | ✔ (także main.tex:225) |
| 529 zapytań z referencją w `refs_50k_0` | — | — | 464 | 25 | — | ✔ |
| 10 000 par w pliku odpowiedzi, Q00003–Q49996 | — | — | 458 | 25 | — | ✔ z danymi. Instrukcja §2.4 mówi o 25 000 zapytań z odpowiedzią — rozstrzygnąć w `douze2021disc`, czy 10 000/40 000 to właściwy opis zbioru **[N]** |
| próba: 1000 ref + 200 exact_dup + 200 augmented + 200 distractor; ≤1400 wektorów | — | — | 486–493, 566 | 27, 118 (1395 + 5 rozgrzewających = 1400) | — | ✔ |
| 4 wątki gRPC AI Workera | — | — | 373 | 144 | — | ✔ (3:290) |
| torch 2.9.1 (kontener) / 2.14.1 (notatniki) | — | — | — | 11 | — | ✔ z tab. `tab:app-wersje`; zob. p. 7.6 |
| „dwa etapy” przetwarzania | 65 | — | — | — | — | brama ma 3 etapy potoku (3:120); „dwa etapy” = binarny + semantyczny. Dopuszczalne, ale lepiej „dwuetapowe wykrywanie: binarne i semantyczne” **[N]** |
| „dla nowych plików potok kończy się na jednym odczycie z DynamoDB przed wywołaniem modelu” | — | — | — | tab. 170 (DDB R = 1) | 5 | ✔ z tekstem; z kodem **tylko po usunięciu `FileNameMatchPipeline`** (p. 7.7) |

#### 6.2. Twierdzenia o pomiarach, których nie ma w rozdziale 5 **[W]**

| plik:linia | twierdzenie | stan w rozdz. 5 |
|---|---|---|
| 3:28 | „Przepustowość, zużycie zasobów i efekty deduplikacji weryfikuje rozdział~\ref{chap:ewaluacja-i-finops}.” | przepustowości, zużycia zasobów ani efektów deduplikacji całego potoku nie zmierzono (tryby A i B niewykonane) |
| 3:33 | „opóźnienia operacji S3 i DynamoDB mierzone w rozdziale~\ref{…} nie są reprezentatywne dla chmury” | opóźnień S3/DynamoDB nie mierzono |
| 3:290 | „Wpływ liczby zadań bramy na przepustowość przy tym limicie mierzy podrozdział~\ref{sec:wydajonsc-potoku}.” | 5.3 mierzy tylko `score_ms`/`embed_ms` skryptem `bench_ai.py`; wykres W9 nie istnieje |
| 1:24 | „procedurę oceny opartą na grupach równoważności, która poprawnie liczy wynik niezależnie od kolejności przesyłania plików” | procedurę sprawdzają tylko testy jednostkowe `evalkit.py`; na danych jej nie uruchomiono |
| 1:34 | „Rozdział 5 zawiera … procedurę pomiaru wydajności potoku” | uczciwe („procedurę”), ale tytuł 5.3 („Wydajność potoku deduplikacyjnego”) obiecuje wynik |
| 5:34, 5:144 | tryby A i B „zakłada…”, „Te składniki mierzy notatnik `eval_meta.ipynb` w trybach A i B” | opis metody bez wyników |

#### 6.3. Obietnice na przyszłość dotyczące głównych celów pracy **[W]** (SKILL §1.3)

- **6-podsumowanie.tex:11:** „Uzupełnieniem jest wykonanie pełnej oceny potoku w trybach A i B na stosie Docker Compose, która dostarczy zmierzonych udziałów duplikatów do modelu kosztów oraz rozkładów czasu wszystkich etapów bramy.” Ocena całego potoku to rdzeń części badawczej: cel z 1:7 i wymagania z 3:9–28. Recenzent PW odczyta to zdanie jako niedokończoną ewaluację. Są dwa wyjścia:
  1. **(zalecane)** wykonać `eval_meta` w trybie A (3 ziarna), a przynajmniej jeden przebieg trybu B, i uzupełnić 5.2–5.4 (W5–W7, W9, W10) oraz `--from-eval` w FinOps;
  2. jeśli przebiegów nie będzie (decyzja autora z 22.11), przenieść brak do ograniczeń i przeredagować 3:28, 3:33, 3:290 (p. 8.7), a w 6:11 zastąpić obietnicę zdaniem: „Przepustowości bramy w funkcji \texttt{-{}-workers} i udziałów duplikatów w strumieniu nie zmierzono w środowisku Docker Compose, dlatego model kosztów korzysta z udziałów przyjętych w scenariuszu, a [UZUPEŁNIJ: jedno zdanie, dlaczego przyjęte X = Y = 0,25 są reprezentatywne].”

#### 6.4. Placeholdery i komentarze TODO (w źródle, niewidoczne w PDF)

| plik:linia | treść |
|---|---|
| 5:103–112 | `% Wynik całego potoku w trybie A … - do uzupełnienia po przebiegu:` + zakomentowany rysunek `fig:macierz-etykiet` (`<data>`, `<przebieg>`) |
| 5:146–152 | `% Wyniki eval_meta (tryb A …; tryb B …) - do uzupełnienia po przebiegu:` + 5 zakomentowanych `\includegraphics` (W6, W7, W8, W9, W10) |
| 5:233–236 | `% Wyniki dla udziałów zmierzonych - do uzupełnienia…` (`<s7> <s11> <s13>`) |
| 3:302–367 | zakomentowana sekcja 3.7 z `% TODO[ARCH-14]`…`TODO[ARCH-17]` (L3.12: zostaje zakomentowana; przed oddaniem usunąć z pliku) |
| tex/3-code-listings.tex | `\lipsum[10]`, `\lipsum[11]`, `\lipsum[12]` (p. 5.4) |

Brak `[UZUPEŁNIJ`, `X/Y/Z` jako placeholderów w tekście składanym: X, Y, Z w 5:171–215 to zdefiniowane zmienne modelu. ✔

#### 6.5. Brakujące cytowania (przy okazji)

- 6:11 — µAP 61,5→72,5% „według autorów SSCD”: brak `\cite{pizzi2022sscd}`. Kolejka standardowa SQS „co najmniej raz… może zmieniać kolejność”: brak `\cite{aws_sqs_standard}` (klucz istnieje w `.bib`). Lambda/EC2/Aurora: klucze `aws_lambda_quotas`, `aws_ec2_accelerated`, `aws_aurora_vectors` istnieją — dodać.
- 4:423 — przedział ufności Wilsona: brak źródła (np. Wilson 1927 albo Brown, Cai, DasGupta 2001 — dopisać do `.bib` tylko po sprawdzeniu, że źródło da się otworzyć).
- 5:142 — współczynnik korelacji rang Spearmana: dopuszczalne bez cytowania (podstawowa statystyka).

---

### 7. Sprzeczności z faktami technicznymi

Sprawdzono każdy fakt z sekcji 1 instrukcji. **Nie ma** wzmianek o CLIP ani BRISQUE w tekście (BRISQUE jest tylko kluczem `\cite{mittal2012brisque}` w 4:234, opisanym jako podejście, którego *nie* użyto). Nie ma też progu 0,10 jako wartości domyślnej, odwrócenia „podobieństwo 0,6” ani `O(1)`. Model (SSCD `sscd_disc_mixup`, ResNet-50, GeM p = 3, 512 wymiarów, L2, TorchScript z `m3/sscd-copy-detection`, CPU), miara (`<=>`, HNSW `vector_cosine_ops`, m = 16, ef_construction = 64, ef_search = 40), wskaźnik Q = 0,5·q_res + 0,3·q_sharp + 0,2·q_con z odniesieniami 3840·2160 / 600 / 80 / 512 px, remis = odrzucenie, mapowanie statusów, `outcome` i flagi CLI (domyślnie `--workers 10`, `--threshold 0.60`) są opisane zgodnie z kodem (zweryfikowano m.in. `const/embeddings.py:7` (288), `embeddings/sscd.py:76` (BILINEAR), `const/grpc.py:7` (8 MiB), `const.go:28` (wielomian), `main.go:250–262` (kolizje nazw)).

Rozbieżności i nieścisłości:

| # | plik:linia | problem | poprawka |
|---|---|---|---|
| 7.1 | 3:294 | „W `Repository.resolve` otwierana jest transakcja” — w kodzie klasa to `EmbeddingRepository` (`services/ai_worker/db.py:64`); rozdz. 4 (352, 369) pisze poprawnie | `\texttt{Embedding\allowbreak Repository.\allowbreak resolve}` **[Ś]** |
| 7.2 | 2:201 | „obraz jest skalowany do ustalonego rozmiaru (np. krótszy bok do 288 pikseli)” — rozmiar nie jest ustalony; zachowane są proporcje (eq:sscd-resize, 4:53 „obrazy o różnych proporcjach boków bez kadrowania”) | „obraz jest skalowany tak, aby krótszy bok miał 288 pikseli, z zachowaniem proporcji” **[Ś]** |
| 7.3 | main.tex:65, 6:7 | „system uznał za duplikaty 97,8% par…” / „próg ten uznał za duplikaty…” — wynik pochodzi z analizy par offline (`tune_threshold.ipynb`), nie z przebiegu systemu (bramy z AI Workerem) | „model SSCD z progiem 0,60 uznał za duplikaty…” **[W]** (bo przebiegu systemu nie było) |
| 7.4 | 3:28, 3:33, 3:290; tytuł 5.3 | zapowiedzi pomiarów przepustowości, opóźnień S3/DynamoDB i wpływu `--workers`, których rozdz. 5 nie zawiera | p. 6.2–6.3 i 8.7 **[W]** |
| 7.5 | 2:17 | „Każdy z nich obejmuje co najmniej dwie odseparowane strefy dostępności” — obecna dokumentacja AWS Global Infrastructure podaje minimum trzy strefy na region | sprawdzić w `\cite{aws_global_infrastructure}` i poprawić liczbę **[N]** |
| 7.6 | 5:11 | „wektory SSCD liczono tym samym kodem i tymi samymi wagami co w AI Workerze” — prawda, ale środowisko pomiaru ma `torch 2.14.1`, a kontener AI Workera `torch 2.9.1` (tab. `tab:app-wersje`); czasy z `bench_ai.py` nie są czasami kontenera | dopisać: „…w środowisku notatników (\texttt{torch} 2.14.1), a nie w kontenerze AI Workera (2.9.1)” **[N]** |
| 7.7 | 2:88, 3:120, 6:5, tab. `tab:finops-wywolania` (5:170–173) | Tekst opisuje potok trzyetapowy, a rekord `FILE#…/META` „nie stanowi dodatkowego etapu detekcji duplikatu”. W bieżącym kodzie `cmd/gateway/main.go:105` nadal wpina `NewFileNameMatchPipeline`, który dla każdego pliku robi odczyt `FILE#<name>`. Tekst jest więc zgodny z kodem **dopiero po planowanym usunięciu etapu**: dziś „jednym odczycie z DynamoDB” (6:5) to w rzeczywistości dwa odczyty, a kolumna „DDB R” w tabeli 5.x jest zaniżona o 1 dla każdego wyniku (`finops.py` domyślnie liczy `name_lookup=False`). Po usunięciu etapu: tekst się zgadza. W 2:88 można wtedy skrócić końcówkę do „…przechowuje metadane potrzebne do podmiany i wycofania obiektu.” | usunąć etap z kodu (decyzja autora) i ponownie uruchomić testy; tekstu nie trzeba zmieniać **[Ś]** |
| 7.8 | 2:68 | „operacje modyfikujące stan (PUT, COPY, POST) są znacznie droższe niż operacje odczytu (GET)” — w cenniku S3 do tej samej, droższej grupy należy też LIST, która stanu nie modyfikuje | „operacje PUT, COPY, POST i LIST kosztują ok. 12,5 razy więcej niż GET” (0,005 vs 0,0004 USD/1000 w us-east-1; podać stawkę z `\cite{aws_s3_pricing}`) **[N]** |
| 7.9 | main.tex:65 | streszczenie podaje zwrot po 3,6 dnia bez założenia o zerowym koszcie maszyny lokalnej (przy F = 10 USD/mies. próg rośnie do 819 GB, tab. `tab:finops-koszt-staly`) | „…zwraca się po ok. 3,6 dnia, jeśli pominąć koszt maszyny lokalnej, …” **[Ś]** |
| 7.10 | 2:190 | „spadek gradientu (ang. Stochastic Gradient Descent)” — polski termin bez „stochastyczny” nie odpowiada nawiasowi | p. 2.1 **[N]** |

---

### 8. Przepisane fragmenty

Fragmenty gotowe do wklejenia. Zachowano wszystkie `\cite`, `\ref` i `\label`; nie dodano nowych faktów.

#### 8.1. Streszczenie, akapit 1 — `main.tex:61` (slop + 4 długie zdania)

```latex
Chmurowe magazyny obiektowe, takie jak Amazon S3, skalują się praktycznie bez ograniczeń, ale w modelu rozliczeniowym Pay-As-You-Go płaci się za każdy przechowywany bajt. Redundancja ma więc konkretną cenę. W serwisach sprzedażowych, mediach społecznościowych i archiwach zdjęć ten sam obraz trafia do magazynu wielokrotnie: w innej rozdzielczości, w innym formacie (np. PNG i silnie skompresowany JPEG) albo z drobnymi artefaktami kompresji. Klasyczne funkcje skrótu, np. MD5 i SHA-256, tu zawodzą. Wskutek efektu lawinowego zmiana jednego bajtu pliku daje zupełnie inny skrót, dlatego obrazy niemal identyczne wizualnie nie są rozpoznawane jako duplikaty i zajmują dodatkowe miejsce.
```

#### 8.2. Streszczenie, akapit 3 — `main.tex:65` (zdanie końcowe ma ok. 70 słów; zastrzeżenie F = 0; „system” → „model”)

```latex
Zaimplementowana architektura hybrydowa składa się z dwóch komponentów. Autorskie narzędzie CLI napisane w języku Go pośredniczy w operacjach zapisu i komunikuje się z usługami AWS przez oficjalne SDK, a lokalny mikroserwis AI Worker w języku Python uruchamia model SSCD i rozstrzyga o duplikacie. Wykrywanie przebiega dwuetapowo. Duplikaty binarne brama rozpoznaje odczytem po kluczu w bazie klucz--wartość Amazon DynamoDB, bez uruchamiania modelu, a pozostałe pliki trafiają do analizy semantycznej, której wektory przechowuje PostgreSQL z rozszerzeniem pgvector i indeksem HNSW. Pliki po deduplikacji zapisywane są w zasobnikach Amazon S3. Część badawcza, osadzona w metodyce FinOps, określa, przy jakiej skali i jakim udziale duplikatów mechanizm obniża łączny koszt. Przy domyślnym progu odległości 0,60 model uznał za duplikaty 97,8\% par zdjęć tego samego produktu przy 1,2\% fałszywych alarmów. Na zbiorze DISC2021 wykrył 61\% kopii bez fałszywego alarmu wśród 400 trudnych par negatywnych. W scenariuszu z połową duplikatów w strumieniu i bez kosztu maszyny lokalnej indeks wektorowy zwraca się w regionie eu-central-1 po ok. 3,6 dnia, natomiast stała instancja bazy RDS dopiero od ok. 1361~GB danych.
```
(W streszczeniu angielskim analogicznie: „the SSCD model with the default distance threshold of 0.60 matched…” oraz „…pays back in about 3.6 days, ignoring the cost of the local machine, …”.)

#### 8.3. Wstęp, akapit 1 — `1-wstep.tex:5` (CV 0,08: 23, 28, 27, 28 słów)

```latex
Magazyny obiektowe w chmurze rozliczają przestrzeń i operacje według rzeczywistego zużycia. Każdy zbędny plik kosztuje więc przez cały okres przechowywania. W serwisach, do których użytkownicy przesyłają zdjęcia, ten sam obraz trafia do magazynu wielokrotnie: w innej rozdzielczości, po ponownej kompresji JPEG, po konwersji formatu albo z drobną edycją. Funkcje skrótu rozpoznają tylko kopie identyczne co do bajtu. Wystarczy ponownie zapisać plik w edytorze, aby skrót się zmienił, a kolejna wersja tego samego zdjęcia trafiła do magazynu jako odrębny obiekt. Deduplikacja semantyczna porównuje treść wizualną zamiast bajtów. Ma jednak swoją cenę: uruchomienie modelu sieci neuronowej i utrzymanie indeksu wektorowego to koszty, które muszą się zwrócić w zaoszczędzonym miejscu.
```

#### 8.4. Wstęp, układ pracy — `1-wstep.tex:34` (CV 0,12; pięć razy „Rozdział X …”; zgodność z faktyczną treścią rozdz. 5)

```latex
Rozdział~\ref{chap:przeglad-technologii} uzasadnia wybór technologii: usług AWS, funkcji skrótu, porcjowania zależnego od treści i wektorowej reprezentacji obrazów. Architekturę bramy omawia rozdział~\ref{sec:architektura-systemu}, obejmujący kolejne etapy potoku deduplikacyjnego, kolejność zapisów w magazynach i zakres gwarancji spójności. W rozdziale~\ref{chap:modul-ai} opisano model SSCD, wyszukiwanie najbliższego sąsiada w \texttt{pgvector}, wskaźnik jakości InfoGain, logikę decyzji AI Workera oraz metodę oceny progu. Wyniki zawiera rozdział~\ref{chap:ewaluacja-i-finops}. Obejmują one strojenie progu na dwóch zbiorach danych, pomiar czasu kroków AI Workera i analizę opłacalności w modelu FinOps. Pracę zamyka rozdział~\ref{chap:podsumowanie} z ograniczeniami rozwiązania i kierunkami dalszych prac, a załączniki~\ref{app:uruchomienie} i~\ref{app:parametry} zawierają instrukcję uruchomienia oraz parametry przebiegów.
```

#### 8.5. Rozdz. 2, wnioski dla deduplikacji obrazów — `2-tech-stack-overview.tex:146–148` (najwięcej slopu i wtrąceń: „świetnie”, „tzw.”, „niezawodnie”, „Z tego powodu”, `(\textit{bit-to-bit})`, `(ang. perceptual hashing…)`, błąd logiczny w przykładach)

```latex
Funkcje skrótu dobrze wykrywają pliki identyczne bajt po bajcie, ale nie nadają się do deduplikacji obrazów, które przeszły nawet drobną obróbkę. Przeszkodą jest efekt lawinowy. Każda zmiana zawartości, nawet jednego bajtu, daje zupełnie inny skrót, a ponowna kompresja JPEG, zmiana rozdzielczości, konwersja z PNG do JPEG czy usunięcie metadanych EXIF zmieniają znacznie więcej niż jeden bajt. Dla człowieka oba pliki przedstawiają to samo zdjęcie, dla funkcji skrótu są to zupełnie różne dane.

Częściowym rozwiązaniem są skróty percepcyjne, np. pHash, liczone z zawartości wizualnej obrazu zamiast z jego bajtów~\cite{zauner2010}. Znoszą one zmianę rozdzielczości i kompresję JPEG. W badaniach Zaunera żaden z czterech porównanych skrótów nie był jednak odporny na obrót obrazu o 5 stopni ani na jego odbicie lustrzane~\cite{zauner2010}. Ani SHA-256, ani proste skróty percepcyjne nie wiążą więc dwóch wersji tego samego obrazu odpornie na typowe przekształcenia, dlatego system porównuje obrazy za pomocą wektorów cech wyznaczanych przez sieć neuronową.
```

#### 8.6. Rozdz. 4, opis DISC2021 — `4-ai-module.tex:458` (CV 0,06: 18, 17, 20, 18 słów)

```latex
Cały system ocenia notatnik \texttt{eval\_meta.ipynb} na zbiorze DISC2021, który Meta przygotowała do konkursu Image Similarity Challenge 2021~\cite{douze2021disc,papakipos2022isc}. Zbiór liczy milion obrazów referencyjnych. Zapytań jest po 50\,000 w części rozwojowej i testowej, przy czym w każdej z nich tylko 10\,000 to przekształcone kopie referencji, a pozostałe 40\,000 to obrazy rozpraszające bez odpowiednika~\cite{douze2021disc}. Lokalny plik odpowiedzi \texttt{dev\_queries\_groundtruth.csv} potwierdza tę liczbę: zawiera 10\,000 par zapytanie--referencja o identyfikatorach od \texttt{Q00003} do \texttt{Q49996}.
```

#### 8.7. Zapowiedzi pomiarów bez pokrycia — `3-architecture.tex:28`, `:33` (ostatnie zdanie), `:290` (drugie zdanie) — wariant na wypadek, gdyby trybów A/B nie wykonano

```latex
% 3:28
Rozdział~\ref{chap:ewaluacja-i-finops} weryfikuje skuteczność rozpoznawania duplikatów i koszt analizy obrazu w AI Workerze, a [UZUPEŁNIJ: przepustowość bramy w funkcji \texttt{-{}-workers} — po wykonaniu trybu B albo usunąć tę część zdania].

% 3:33, ostatnie zdanie
Konfiguracja ta nie jest wdrożeniem w rzeczywistym środowisku AWS, dlatego czasy operacji S3 i DynamoDB uzyskane w LocalStack nie przenoszą się na chmurę.

% 3:290, drugie zdanie
Wpływ liczby zadań bramy na przepustowość przy tym limicie [UZUPEŁNIJ: wynik trybu B z wykresem W9 i odwołaniem do podrozdziału~\ref{sec:wydajonsc-potoku}; jeśli trybu B nie będzie — usunąć to zdanie].
```

---

Pliki pomocnicze audytu (poza repozytorium): skrypty `refs.py`, `slop.py`, `para.py`, `typo.py` oraz kompilacja kontrolna `thesis/main.log` w katalogu tymczasowym sesji.

---

## Część II: Bibliografia, linki i cytowania

Data audytu: 2026-11-28. Zakres: `WUT-Thesis/bibliografia.bib`, `WUT-Thesis/main.tex`, `WUT-Thesis/tex/1-…6-*.tex` (plik `3-code-listings.tex` nie jest włączany przez `\input`, więc go pominięto). Repozytorium nie było modyfikowane. Wszystkie adresy sprawdzono `curl` (HEAD, potem GET z ogólnym User-Agent), metadane DOI w Crossref, arXiv przez API arXiv, a zbiór Kaggle przez jego publiczne API. Plik `.bib` sprawdzono również w kopii roboczej poleceniem `biber --tool --validate-datamodel`.

Reguły, które obowiązują przy poprawkach (instrukcja, s. 1 i 12; decyzje autora):
- `bibliografia.bib`: **tylko dopisywanie** na końcu, każda nowa pozycja z `urldate`, nie wymyślać źródeł.
- Nie usuwać ani nie zmieniać istniejących kluczy `\cite` i `\label` (wolno **dodawać** klucze do istniejących `\cite{…}`).
- Pozostałości szablonu (`\cite{goossens93}`, `tab:tabela1`, `fig:tradycyjne-logo-pw`, ikony AWS) zostają (decyzja autora z 2026-11-22, pytanie 3).

Poprawki istniejących wpisów (np. martwy URL, duplikaty) wykraczają poza „tylko dopisywanie”. W raporcie są oznaczone **[wymaga zgody autora]**, a tam, gdzie się da, podano wariant zgodny z regułą (nowy wpis i dopisanie klucza do istniejącego `\cite`).

### 1. Podsumowanie

| Wskaźnik | Wartość |
|---|---|
| Rekordy `@…{` w pliku | 165 |
| Unikalne klucze | 92 |
| **Zduplikowane klucze** | **73**: wiersze 615–1225 to dosłowna kopia wierszy 2–612 (cały pierwotny plik wklejony drugi raz). Biber pomija drugie wystąpienia z ostrzeżeniem `Duplicate entry key` (73 ostrzeżenia przy walidacji) |
| Klucze cytowane w tekście (aktywne `\cite`) | 75 unikalnych, 194 wystąpienia; brakujących w `.bib`: **0** |
| Pozycje niecytowane (nie trafią do PDF) | 17, w tym 8 przykładów z szablonu i 5 pozycji AWS z zakomentowanej sekcji 3.7 |
| Przetestowane adresy | 89 (74 `url`, 3 adresy w `howpublished`/`note`, 12 DOI); 88 unikalnych |
| OK | 79 |
| Zepsute | 2: **`aws_pricing_how_it_works` (404, cytowany w 2:21)** i `koons2005` (404, szablon, niecytowany) |
| Przekierowania wymagające aktualizacji | 3: `aws_dynamodb_pricing`, `aws_aurora_vectors` (zmienił się też tytuł strony), `benzmuller2014` (szablon) |
| Blokują boty, potwierdzono inną drogą | 5: Kaggle, JAMA (`hanley1983rule`), Optica (`peli1990contrast`), ACM (`truong2025cdc`, URL i DOI) |
| Pozycje z `url` bez `urldate` | 9 (artykuły i książki z rozdz. 2: `pizzi2022sscd`, `douze2021disc`, `chen2020simclr`, `he2016resnet`, `radenovic2018gem`, `sablayrolles2019spreading`, `goodfellow2016`, `zauner2010`, `jm3`) |
| `@online` bez `date`/`year` (ostrzeżenie modelu danych biblatex) | 51 (zamierzone dla dokumentacji ciągłej, zgodnie z komentarzem w `.bib`) |
| Miejsca bez cytowania (rozdz. 5 raportu) | 41 pozycji, w tym 14 o wysokim priorytecie |
| Nowe, zweryfikowane wpisy gotowe do dopisania | 35 (sekcja 6) |

**Ocena ryzyka.**
- **Wysokie:** (1) Martwy link w cytowanej pozycji `aws_pricing_how_it_works` (2:21). (2) Twierdzenie o kolizjach MD5 (2:110) oparte wyłącznie na RFC 1321 z 1992 r., który o kolizjach nie mówi. (3) Przedziały Wilsona (4:423, 5:80, 5:86) bez żadnego źródła. (4) W Podsumowaniu (6:11) przeniesiono z zakomentowanej sekcji 3.7 twierdzenia o SQS, Lambdzie, EC2 i Aurorze bez ich cytowań (L1.4/L3.12), choć pozycje są w `.bib`. (5) PyTorch i TorchScript nie mają żadnego źródła, a są podstawą AI Workera.
- **Średnie:** 73 zduplikowane klucze. Druk jest dziś poprawny, bo kopie są identyczne, ale każda zmiana jednej kopii zostanie po cichu zignorowana albo zastosowana nie tam, gdzie trzeba. Do tego: S3 Vectors, Aurora Serverless v2 z 0 ACU i bezpłatne 25 GB DynamoDB w rozdz. 5 bez źródła, cytowania nietrafione merytorycznie (2:64, 2:68, 4:5) i rozbieżność z treścią źródła (2:17: „co najmniej dwie strefy”, strona AWS mówi o trzech).
- **Niskie:** typy wpisów, brak DOI przy artykułach z DOI, niespójne nazwy, brak spacji niełamliwej przed `\cite` w trzech podpisach.

### 2. Wyniki testów HTTP (tabela kompletna)

Metoda: `curl -I -L --max-time 10` (HEAD), a następnie `curl -L --max-time 15 -A "Mozilla/5.0 …"` (GET) dla każdego adresu, bez warunku. DOI testowano jako `https://doi.org/<doi>`. Kolumna „URL końcowy”: `=` oznacza brak przekierowania. Dla 51 stron sprawdzono też znacznik `<title>`, żeby wykluczyć strony błędu zwracające kod 200. Wynik: jedyną stroną błędu jest `aws_pricing_how_it_works` („Error - 404 - Not Found”), a Kaggle zwraca stronę reCAPTCHA.

| klucz | cytowany | pole | adres | HEAD | GET | URL końcowy | werdykt |
|---|---|---|---|---|---|---|---|
| benzmuller2014 | nie | howpublished | http://page.mi.fu-berlin.de/cbenzmueller/papers/C40.pdf | 200 | 200 | https://christoph-benzmueller.de/papers/C40.pdf | przekierowanie – zmiana domeny (szablon, niecytowany) |
| rfc1321 | tak | url | https://www.rfc-editor.org/info/rfc1321/ | 200 | 200 | = | OK |
| aws_s3_service | tak | url | https://aws.amazon.com/pm/serv-s3/ | 200 | 200 | = | OK |
| aws_s3_welcome_doc | tak | url | https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html | 200 | 200 | = | OK |
| shs2015 | tak | url | https://csrc.nist.gov/pubs/fips/180-4/upd1/final | 200 | 200 | = | OK |
| koons2005 | nie | note | http://www.robkoons.net/media/69b0dd04a9d2fc6dffff80b4ffffd524.pdf | 404 | 404 | https://robkoons.net/media/69b0dd04a9d2fc6dffff80b4ffffd524.pdf | ZEPSUTY (404) – pozycja szablonu, niecytowana |
| dcp19 | nie | howpublished | https://github.com/ArturB/DCP-19 | 200 | 200 | = | OK |
| pizzi2022sscd | tak | url | https://arxiv.org/abs/2202.10261 | 200 | 200 | = | OK |
| sscd_repo | tak | url | https://github.com/facebookresearch/sscd-copy-detection | 200 | 200 | = | OK |
| douze2021disc | tak | url | https://arxiv.org/abs/2106.09672 | 200 | 200 | = | OK |
| chen2020simclr | tak | url | https://arxiv.org/abs/2002.05709 | 200 | 200 | = | OK |
| he2016resnet | tak | url | https://arxiv.org/abs/1512.03385 | 200 | 200 | = | OK |
| radenovic2018gem | tak | url | https://arxiv.org/abs/1711.02512 | 200 | 200 | = | OK |
| sablayrolles2019spreading | tak | url | https://arxiv.org/abs/1806.03198 | 200 | 200 | = | OK |
| goodfellow2016 | tak | url | https://www.deeplearningbook.org | 200 | 200 | https://www.deeplearningbook.org/ | OK (dodany ukośnik końcowy) |
| zauner2010 | tak | url | https://www.phash.org/docs/pubs/thesis_zauner.pdf | 200 | 200 | = | OK |
| jm3 | tak | url | https://web.stanford.edu/~jurafsky/slp3/ | 200 | 200 | = | OK |
| aws_s3_50tb | tak | url | https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-s3-maximum-object-size-50-tb/ | 200 | 200 | = | OK |
| aws_s3_namespaces | tak | url | https://docs.aws.amazon.com/AmazonS3/latest/userguide/gpbucketnamespaces.html | 200 | 200 | = | OK |
| aws_s3_metadata | nie | url | https://docs.aws.amazon.com/AmazonS3/latest/userguide/copy-object.html | 200 | 200 | = | OK |
| aws_s3_integrity | tak | url | https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html | 200 | 200 | = | OK |
| aws_s3_pricing | tak | url | https://aws.amazon.com/s3/pricing/ | 200 | 200 | = | OK |
| aws_dynamodb_docs | tak | url | https://aws.amazon.com/documentation-overview/dynamodb/ | 200 | 200 | = | OK |
| aws_dynamodb_keyvalue | tak | url | https://aws.amazon.com/nosql/key-value/ | 200 | 200 | = | OK |
| aws_dynamodb_datamodeling | nie | url | https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/data-modeling.html | 200 | 200 | = | OK |
| aws_architecture_icons | tak | url | https://aws.amazon.com/architecture/icons/ | 200 | 200 | = | OK |
| commons_wikimedia_aws | tak | url | https://commons.wikimedia.org/wiki/File:Amazon_Web_Services_Logo.svg | 200 | 200 | = | OK |
| aws_overview | tak | url | https://aws.amazon.com/what-is-aws/ | 200 | 200 | = | OK |
| aws_pricing | tak | url | https://aws.amazon.com/pricing/ | 200 | 200 | = | OK |
| aws_global_infrastructure | tak | url | https://aws.amazon.com/about-aws/global-infrastructure/ | 200 | 200 | = | OK |
| aws_sdk_docs | tak | url | https://docs.aws.amazon.com/sdkref/latest/guide/overview.html | 200 | 200 | = | OK |
| aws_pricing_how_it_works | tak | url | https://aws.amazon.com/pricing/how-aws-pricing-works/ | 404 | 404 | = | ZEPSUTY (404) – cytowany w 2:21 |
| gregoriadis2024cdc | tak | url | https://arxiv.org/html/2409.06066v3 | 200 | 200 | = | OK |
| gregoriadis2024cdc | tak | doi | https://doi.org/10.48550/arXiv.2409.06066 | 200 | 200 | https://arxiv.org/abs/2409.06066 | OK (DOI → wydawca) |
| truong2025cdc | nie | url | https://dl.acm.org/doi/10.1145/3719027.3744870 | 403 | 200 | = | blokuje boty przy HEAD (403), GET 200 – OK |
| truong2025cdc | nie | doi | https://doi.org/10.1145/3719027.3744870 | 403 | 200 | https://dl.acm.org/action/cookieAbsent | blokuje boty (ACM cookieAbsent) – DOI rozwiązuje się |
| restic2026chunker | tak | url | https://pkg.go.dev/github.com/restic/chunker@v0.5.0 | 200 | 200 | = | OK |
| restic2026code | tak | url | https://github.com/restic/chunker/blob/v0.5.0/chunker.go | 200 | 429 | = | OK (HEAD 200; GET 429 = limit GitHuba) |
| nist2015sha | nie | url | https://csrc.nist.gov/pubs/fips/180-4/upd1/final | 200 | 200 | = | OK |
| nist2015sha | nie | doi | https://doi.org/10.6028/NIST.FIPS.180-4 | 404 | 200 | https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.180-4.pdf | OK (HEAD 404, GET 200 → PDF NIST) |
| awsQuery | tak | url | https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Query.Other.html | 200 | 200 | = | OK |
| awsGetItem | tak | url | https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_GetItem.html | 200 | 200 | = | OK |
| finops_principles | tak | url | https://www.finops.org/framework/principles/ | 200 | 200 | = | OK |
| go_effective | tak | url | https://go.dev/doc/effective_go | 200 | 200 | = | OK |
| go_pipelines | tak | url | https://go.dev/blog/pipelines | 200 | 200 | = | OK |
| grpc_core_concepts | tak | url | https://grpc.io/docs/what-is-grpc/core-concepts/ | 200 | 200 | = | OK |
| grpc_status_codes | tak | url | https://grpc.io/docs/guides/status-codes/ | 200 | 200 | = | OK |
| grpc_core_limits | tak | url | https://grpc.github.io/grpc/core/group__grpc__arg__keys.html | 200 | 200 | = | OK |
| protobuf_encoding | tak | url | https://protobuf.dev/programming-guides/encoding/ | 200 | 200 | = | OK |
| rfc9113 | tak | url | https://www.rfc-editor.org/rfc/rfc9113.html | 200 | 200 | = | OK |
| pgvector_docs | tak | url | https://github.com/pgvector/pgvector | 200 | 200 | = | OK |
| python_tempfile | tak | url | https://docs.python.org/3/library/tempfile.html | 200 | 200 | = | OK |
| aws_read_consistency | tak | url | https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.ReadConsistency.html | 200 | 200 | = | OK |
| aws_s3_versioning_workflows | tak | url | https://docs.aws.amazon.com/AmazonS3/latest/userguide/versioning-workflows.html | 200 | 200 | = | OK |
| aws_s3_events | nie | url | https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html | 200 | 200 | = | OK |
| aws_sqs_standard | nie | url | https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html | 200 | 200 | = | OK |
| aws_lambda_quotas | nie | url | https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html | 200 | 200 | = | OK |
| aws_ec2_accelerated | nie | url | https://docs.aws.amazon.com/ec2/latest/instancetypes/ac.html | 200 | 200 | = | OK |
| aws_aurora_vectors | nie | url | https://docs.aws.amazon.com/vector-databases/ | 200 | 200 | https://docs.aws.amazon.com/decision-guides/latest/decision-guides/vector-database-guide.html | przekierowanie – zaktualizować URL i tytuł |
| localstack_overview | tak | url | https://docs.localstack.cloud/aws/getting-started/ | 200 | 200 | = | OK |
| go_errgroup | tak | url | https://pkg.go.dev/golang.org/x/sync/errgroup | 200 | 200 | = | OK |
| go_io_reader | tak | url | https://pkg.go.dev/io | 200 | 200 | = | OK |
| grpc_go_client | tak | url | https://pkg.go.dev/google.golang.org/grpc | 200 | 200 | = | OK |
| grpc_deadlines | tak | url | https://grpc.io/docs/guides/deadlines/ | 200 | 200 | = | OK |
| postgres16_locking | tak | url | https://www.postgresql.org/docs/16/explicit-locking.html | 200 | 200 | = | OK |
| psycopg_transactions | tak | url | https://www.psycopg.org/psycopg3/docs/basic/transactions.html | 200 | 200 | = | OK |
| aws_s3_put_object | tak | url | https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutObject.html | 200 | 200 | = | OK |
| aws_s3_object_metadata | tak | url | https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingMetadata.html | 200 | 200 | = | OK |
| aws_query_api | tak | url | https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_Query.html | 200 | 200 | = | OK |
| aws_dynamodb_components | tak | url | https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.CoreComponents.html | 200 | 200 | = | OK |
| malkov2020hnsw | tak | doi | https://doi.org/10.1109/TPAMI.2018.2889473 | 202 | 202 | https://ieeexplore.ieee.org/document/8594636/ | OK (DOI → wydawca) |
| pechpacheco2000 | tak | doi | https://doi.org/10.1109/ICPR.2000.903548 | 202 | 202 | https://ieeexplore.ieee.org/document/903548/ | OK (DOI → wydawca) |
| pertuz2013focus | tak | doi | https://doi.org/10.1016/j.patcog.2012.11.011 | 200 | 200 | https://linkinghub.elsevier.com/retrieve/pii/S0031320312004736 | OK (DOI → wydawca) |
| peli1990contrast | tak | doi | https://doi.org/10.1364/JOSAA.7.002032 | 200 | 200 | https://validate.perfdrive.com/ | blokuje boty (Optica: strona Radware) – sprawdzić ręcznie |
| mittal2012brisque | tak | doi | https://doi.org/10.1109/TIP.2012.2214050 | 202 | 202 | https://ieeexplore.ieee.org/document/6272356/ | OK (DOI → wydawca) |
| wang2004ssim | tak | doi | https://doi.org/10.1109/TIP.2003.819861 | 202 | 202 | https://ieeexplore.ieee.org/document/1284395/ | OK (DOI → wydawca) |
| fawcett2006roc | tak | doi | https://doi.org/10.1016/j.patrec.2005.10.010 | 200 | 200 | https://linkinghub.elsevier.com/retrieve/pii/S016786550500303X | OK (DOI → wydawca) |
| deng2009imagenet | tak | doi | https://doi.org/10.1109/CVPR.2009.5206848 | 202 | 202 | https://ieeexplore.ieee.org/document/5206848/ | OK (DOI → wydawca) |
| papakipos2022isc | tak | url | https://arxiv.org/abs/2202.04007 | 200 | 200 | = | OK |
| hanley1983rule | tak | doi | https://doi.org/10.1001/jama.1983.03330370053031 | 403 | 403 | https://jamanetwork.com/article.aspx | blokuje boty (JAMA 403) – DOI potwierdzony w Crossref |
| kaggle_crystal0801 | tak | url | https://www.kaggle.com/datasets/crystal0801/near-duplicate-dataset | 404 | 200 | = | blokuje boty (HEAD 404, GET reCAPTCHA) – autor i licencja potwierdzone przez publiczne API Kaggle |
| pillow_image | tak | url | https://pillow.readthedocs.io/en/stable/reference/Image.html | 200 | 200 | = | OK |
| opencv_laplacian | tak | url | https://docs.opencv.org/4.x/d4/d86/group__imgproc__filter.html | 403 | 200 | https://docs.opencv.org/4.13.0/d4/d86/group__imgproc__filter.html | OK – alias 4.x przekierowuje na 4.13.0; HEAD 403 |
| hf_m3_sscd | tak | url | https://huggingface.co/m3/sscd-copy-detection | 200 | 200 | = | OK |
| scipy_cosine | tak | url | https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.distance.cosine.html | 200 | 200 | = | OK |
| aws_dynamodb_pricing | tak | url | https://aws.amazon.com/dynamodb/pricing/on-demand/ | 200 | 200 | https://aws.amazon.com/dynamodb/pricing/ | przekierowanie – zaktualizować URL |
| aws_aurora_pricing | tak | url | https://aws.amazon.com/rds/aurora/pricing/ | 200 | 200 | = | OK |
| aws_rds_postgresql_pricing | tak | url | https://aws.amazon.com/rds/postgresql/pricing/ | 200 | 200 | = | OK |
| aws_price_list_api | tak | url | https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-price-list-query-api.html | 200 | 200 | = | OK |

**Szczegóły przekierowań i blokad:**
- `aws_pricing_how_it_works`: `https://aws.amazon.com/pricing/how-aws-pricing-works/` zwraca 404 (również z przeglądarkowym User-Agent). Aktualny dokument AWS o tym samym tytule to biała księga *How AWS Pricing Works* (data publikacji 24.02.2023): `https://docs.aws.amazon.com/whitepapers/latest/how-aws-pricing-works/abstract-and-introduction.html` (200, sprawdzone). Wariant A **[wymaga zgody autora]**: podmienić `url` w istniejącym wpisie i dodać `date = {2023-02-24}`. Wariant B (zgodny z „tylko dopisywanie”): dopisać `aws_pricing_whitepaper` (sekcja 6) i w 2:21 zmienić `\cite{aws_pricing, aws_pricing_how_it_works}` na `\cite{aws_pricing, aws_pricing_how_it_works, aws_pricing_whitepaper}`. W wariancie B martwy adres nadal będzie drukowany, więc zalecany jest wariant A.
- `aws_dynamodb_pricing`: `/dynamodb/pricing/on-demand/` przekierowuje na `/dynamodb/pricing/` (tytuł „Amazon DynamoDB Pricing”). Treść jest dostępna, więc to tylko kosmetyka adresu i tytułu „On-Demand Capacity” **[wymaga zgody autora]**.
- `aws_aurora_vectors` (niecytowany, bo jego jedyne użycie jest w zakomentowanej 3.7): przekierowuje na `https://docs.aws.amazon.com/decision-guides/latest/decision-guides/vector-database-guide.html`, a tytuł strony to teraz „Choosing a vector database for your generative AI applications” (w `.bib`: „Choosing a database…”). Przed zacytowaniem w 6:11 warto poprawić URL i tytuł **[wymaga zgody autora]**.
- `opencv_laplacian`: alias `4.x` przekierowuje na `4.13.0`. Alias jest celowo „ruchomy”, więc można go zostawić albo przypiąć wersję.
- `kaggle_crystal0801`: strona zwraca reCAPTCHA. Publiczne API Kaggle (`/api/v1/datasets/view/crystal0801/near-duplicate-dataset`) potwierdza autora „Lê Thanh Minh” i licencję „CC BY-NC 4.0”, więc wpis jest poprawny.
- `hanley1983rule` (JAMA 403), `peli1990contrast` (Optica przekierowuje na stronę ochrony przed botami Radware), `truong2025cdc` (ACM 403 dla HEAD; GET kończy się na `cookieAbsent`): DOI są poprawne (Crossref lub rozwiązanie DOI). Stronę docelową warto otworzyć ręcznie w przeglądarce.
- DOI IEEE (`malkov2020hnsw`, `pechpacheco2000`, `mittal2012brisque`, `wang2004ssim`, `deng2009imagenet`) zwracają 202 z IEEE Xplore, co jest normalną odpowiedzią tej strony.

**Skan literówek i niewłaściwych adresów:** w `url`/`doi` nie ma spacji, końcowej interpunkcji, podwójnych ukośników, `htps`, `github./` ani DOI zapisanych jako URL w polu `doi`. Brak adresów `localhost`, prywatnych repozytoriów i repozytorium autora. Adresy `http://` (bez TLS) występują tylko w przykładach szablonu (`benzmuller2014`, `koons2005`), które są niecytowane. W tekście rozdziałów nie ma też luźnych `\url{…}` ani `http…`.

### 3. Błędy formalne w `bibliografia.bib`

#### 3.1. Duplikaty (krytyczne dla utrzymania pliku) **[wymaga zgody autora]**

Wiersze **615–1225** są kopią wierszy **2–612**: 73 klucze, od `szczypiorski2015` do `aws_dynamodb_components`. Duplikacja była już w commicie `06f7f19` i przetrwała `41c13d1`. `biber --tool --validate-datamodel` zgłasza 73 ostrzeżenia `Duplicate entry key … skipping`. Biber bierze pierwsze wystąpienie, więc PDF jest dziś poprawny. Mimo to:
- poprawka wprowadzona w drugiej kopii (np. podmiana URL `aws_pricing_how_it_works` w wierszu 923) **nie zadziała**,
- dopisywanie nowych pozycji „na końcu” umieszcza je za kopią, co utrudnia przegląd.

Zalecenie: usunąć wiersze 615–1226 (od `@article{szczypiorski2015,` w wierszu 615 do zamykającego nawiasu drugiego `aws_dynamodb_components` w wierszu 1225 oraz pusty wiersz 1226). Klucze się nie zmieniają, więc reguła „nie zmieniaj kluczy `\cite`” jest zachowana, ale jest to edycja inna niż dopisanie. Do czasu tej zmiany **wszelkie poprawki istniejących wpisów wprowadzać w pierwszej kopii (wiersze 1–613)**.

Duplikat merytoryczny: `shs2015` (@manual, cytowany 7 razy) i `nist2015sha` (@report, niecytowany, ma DOI `10.6028/NIST.FIPS.180-4`) opisują ten sam FIPS 180-4 pod tym samym URL. Zostawić oba (zakaz usuwania kluczy), cytować `shs2015`. Ewentualnie dodać do `shs2015` pole `doi` **[wymaga zgody autora]**.

#### 3.2. Brak `urldate` przy pozycjach z `url` (9)

`pizzi2022sscd` (w. 116), `douze2021disc` (133), `chen2020simclr` (141), `he2016resnet` (152), `radenovic2018gem` (161), `sablayrolles2019spreading` (172), `goodfellow2016` (180), `zauner2010` (188), `jm3` (196). Wszystkie adresy działają (sekcja 2). Instrukcja wymaga `urldate` dla nowych pozycji; dla tych dziewięciu dopisanie `urldate = {2026-11-28}` jest edycją istniejącego wpisu **[wymaga zgody autora]**. Format wszystkich istniejących `urldate` jest poprawny (`RRRR-MM-DD`; daty dostępu to 2026-09-13, 10-14, 10-18, 10-25, 11-07 i 11-22).

#### 3.3. Typy i pola wpisów

| Klucz | Problem | Propozycja **[wymaga zgody autora]** |
|---|---|---|
| `douze2021disc` | `@article` z `journal = {arXiv preprint arXiv:2106.09672}`: drukuje się jak czasopismo | `@online` (lub `@misc`) z `eprint = {2106.09672}`, `eprinttype = {arXiv}`, `doi = {10.48550/arXiv.2106.09672}` (DOI rozwiązuje się, sprawdzone) |
| `gregoriadis2024cdc` | `@article` z `journaltitle = {arXiv}`, URL do wersji HTML v3 przy DOI wskazującym wersję bez numeru | `@online` z `eprint`; URL `https://arxiv.org/abs/2409.06066v3` albo bez wersji |
| `pizzi2022sscd` | brak DOI; strony 14532–14542 pochodzą z wydania CVF Open Access (sprawdzone), a IEEE Xplore podaje 14512–14522 dla DOI `10.1109/CVPR52688.2022.01413` (Crossref) | dodać `doi` i ujednolicić strony z wybranym wydaniem |
| `he2016resnet` | URL arXiv przy wpisie konferencyjnym, brak DOI | `doi = {10.1109/CVPR.2016.90}` (Crossref: CVPR 2016, s. 770–778) |
| `radenovic2018gem` | brak DOI; klucz mówi 2018, `year = 2019` (w porządku: TPAMI 41(7), 2019) | `doi = {10.1109/TPAMI.2018.2846566}` (Crossref) |
| `papakipos2022isc` | `@misc` z arXiv, choć praca ukazała się w PMLR 176 (NeurIPS 2021 Competitions and Demonstrations Track, s. 1–12; sprawdzone na proceedings.mlr.press) | `@inproceedings` z `booktitle`, `volume = {176}`, `pages = {1--12}` |
| `chen2020simclr` | URL arXiv, a wpis podaje PMLR 119 | URL `https://proceedings.mlr.press/v119/chen20j.html` (200) |
| `rfc1321` | `@online` bez daty, a `rfc9113` to `@techreport`, więc RFC są opisane niespójnie; autor zapisany `{R}onald {L}. {R}ivest` z nawiasami przy każdej literze | `@techreport`, `author = {Rivest, Ronald L.}`, `type = {Request for Comments}`, `number = {1321}`, `date = {1992-04}`, `doi = {10.17487/RFC1321}` |
| `jm3` | `edition = {3rd}`: biblatex oczekuje liczby, a tekst „3rd” trafia do polskiego opisu bez zmian; brak `urldate` | `edition = {3}`; data „Online manuscript released August 19, 2026” zgadza się ze stroną (sprawdzone) |
| `aws_s3_service` | URL `/pm/serv-s3/` to strona kampanii reklamowej (*paid media*); tytuł w `.bib` „Amazon S3 -- Chmurowy Magazyn Obiektowy” to polskie tłumaczenie, a strona nazywa się „Amazon S3” | URL `https://aws.amazon.com/s3/` (200, „Cloud Object Storage – Amazon S3”) i oryginalny tytuł |
| `aws_overview` | tytuł „What is AWS?”, a strona ma tytuł „Why Choose AWS? The World's Leading Cloud” | ujednolicić tytuł z treścią strony |
| `aws_s3_metadata` | klucz sugeruje metadane, a tytuł i URL dotyczą kopiowania obiektów (`copy-object.html`); niecytowany | nie cytować jako źródła o metadanych (do tego służy `aws_s3_object_metadata`) |
| `restic2026code` | `@online` bez daty | `date = {2026-06-20}` (data publikacji v0.5.0 według pkg.go.dev, zgodna z `restic2026chunker`) |
| Pozycje szablonu (niecytowane) | `szczypiorski2015`: pole `publisher` w `@article`; `wang97`: brak `booktitle`; `goedel95`: brak `editor`; `benzmuller2014`: `howpublished` w `@inproceedings` i znak tabulacji w `booktitle` („European⇥Conference”); `koons2005`: martwy URL | nie drukują się (brak `\cite`), można zostawić; nie cytować |

Typy `@online` są używane konsekwentnie dla dokumentacji (biblatex nie ma typu `@software`). `@misc` występuje tylko w `dcp19` (szablon) i `papakipos2022isc`.

#### 3.4. Autor/organizacja, język, ochrona wielkich liter, znaki spoza ASCII

- Każdy wpis ma `author`. Organizacje są w podwójnych nawiasach (`{{Amazon Web Services}}`), i tak powinno być. Nazwa „Amazon Web Services” jest konsekwentna we wszystkich 33 wpisach AWS; w tytułach skrót AWS pojawia się tylko tam, gdzie występuje w oryginale.
- Niespójne separatory w tytułach dokumentacji AWS: „… -- Amazon S3 User Guide” (wpisy z 14.10) wobec „PutObject: Amazon S3 API Reference” (wpisy z 25.10) i samych tytułów bez nazwy przewodnika („GetItem”, „Lambda quotas”). Kosmetyka.
- Klucze są w dwóch konwencjach (`awsQuery`, `awsGetItem` wobec `aws_query_api`). Kluczy nie wolno zmieniać, więc tylko odnotowuję.
- `langid` nie występuje nigdzie. Klasa ładuje `biblatex` z `style=ieee` bez `autolang`, więc `langid` i tak nie przełączałby języka (wpływa tylko na sortowanie i dzielenie wyrazów przy `autolang=hyphen`, a preambuły nie wolno zmieniać). Nowe wpisy w sekcji 6 również go nie mają, dla spójności.
- Ochrona wielkich liter: `biblatex-ieee` nie zamienia tytułów na *sentence case*, więc nawiasy `{…}` wokół akronimów (SSCD, DISC, ResNet, HNSW) nie są potrzebne do poprawnego druku. Część wpisów je ma (`{CNN}`, `{ImageNet}`, `{HTTP/2}`, `{Content-Defined Chunking}`), część nie. Dla przenośności do BibTeX warto dodawać je w nowych wpisach, co zrobiono w sekcji 6.
- Znaki spoza ASCII: w nowych wpisach są zapisane w UTF-8 (`Woźniak`, `Bencsáth`, `Lê`) albo makrami (`{\"o}`). Biber i `inputenc` obsługują oba zapisy. Typograficzny apostrof `’` i tabulator występują tylko w `benzmuller2014` (szablon).
- Wersje dokumentacji: przypięte są `postgres16_*` (PostgreSQL 16) i `restic2026*` (v0.5.0). Nieprzypięte, choć projekt używa konkretnych wersji: `python_tempfile` (`/3/` pokazuje dziś Pythona 3.15, a projekt to 3.12; działa `https://docs.python.org/3.12/library/tempfile.html`), `pillow_image` (stable = 13.0.0, w badaniach 12.3.0; wersji 12.x nie ma na readthedocs), `scipy_cosine` (1.18.0), `grpc_go_client` (bieżąca, a w projekcie 1.84.0), `pgvector_docs` (gałąź główna README), `psycopg_transactions` (dokumentacja wersji rozwojowej 3.3.10.dev1). `hf_m3_sscd`: repozytorium HF nie ma przypiętej rewizji; obecny commit to `a76722d361b7d138325118de82afa026a3985e4f` (API HF, 2024-06-19), co warto podać w `note` razem z SHA-256 pliku wag z załącznika 2.

#### 3.5. Inwentarz wszystkich pozycji (92 unikalne klucze)

„Wiersze w .bib” podają oba wystąpienia zduplikowanych kluczy. Tytuły pominięto dla czytelności (są w pliku); URL/DOI i daty są kompletne.

| # | klucz | typ | wiersze w .bib | cytowany | rok/data | urldate | URL / DOI | uwagi |
|---|---|---|---|---|---|---|---|---|
| 1 | `szczypiorski2015` | @article | 2, 615 | **nie** | 2015 | — | — | DUPLIKAT |
| 2 | `goossens93` | @book | 14, 627 | tak | 1993 | — | — | DUPLIKAT |
| 3 | `wang97` | @inbook | 23, 636 | **nie** | 1997 | — | — | DUPLIKAT |
| 4 | `goedel95` | @incollection | 32, 645 | **nie** | 1995 | — | — | DUPLIKAT |
| 5 | `benzmuller2014` | @inproceedings | 42, 655 | **nie** | 2014 | — | — | DUPLIKAT |
| 6 | `rfc1321` | @online | 53, 666 | tak | — | 2026-10-18 | https://www.rfc-editor.org/info/rfc1321/ | DUPLIKAT; brak date/year |
| 7 | `aws_s3_service` | @online | 60, 673 | tak | — | 2026-09-13 | https://aws.amazon.com/pm/serv-s3/ | DUPLIKAT; brak date/year |
| 8 | `aws_s3_welcome_doc` | @online | 67, 680 | tak | — | 2026-09-13 | https://docs.aws.amazon.com/AmazonS3/latest/userguide/Welcome.html | DUPLIKAT; brak date/year |
| 9 | `duqu2011` | @techreport | 74, 687 | **nie** | 2011 | — | — | DUPLIKAT |
| 10 | `shs2015` | @manual | 82, 695 | tak | 2015 | 2026-10-25 | https://csrc.nist.gov/pubs/fips/180-4/upd1/final | DUPLIKAT |
| 11 | `wozniak2018` | @mastersthesis | 91, 704 | **nie** | 2018 | — | — | DUPLIKAT |
| 12 | `koons2005` | @unpublished | 99, 712 | **nie** | 2005 | — | — | DUPLIKAT |
| 13 | `dcp19` | @misc | 107, 720 | **nie** | 2019 | — | — | DUPLIKAT |
| 14 | `pizzi2022sscd` | @inproceedings | 116, 729 | tak | 2022 | — | https://arxiv.org/abs/2202.10261 | DUPLIKAT; brak urldate |
| 15 | `sscd_repo` | @online | 125, 738 | tak | 2022 | 2026-10-25 | https://github.com/facebookresearch/sscd-copy-detection | DUPLIKAT |
| 16 | `douze2021disc` | @article | 133, 746 | tak | 2021 | — | https://arxiv.org/abs/2106.09672 | DUPLIKAT; brak urldate |
| 17 | `chen2020simclr` | @inproceedings | 141, 754 | tak | 2020 | — | https://arxiv.org/abs/2002.05709 | DUPLIKAT; brak urldate |
| 18 | `he2016resnet` | @inproceedings | 152, 765 | tak | 2016 | — | https://arxiv.org/abs/1512.03385 | DUPLIKAT; brak urldate |
| 19 | `radenovic2018gem` | @article | 161, 774 | tak | 2019 | — | https://arxiv.org/abs/1711.02512 | DUPLIKAT; brak urldate |
| 20 | `sablayrolles2019spreading` | @inproceedings | 172, 785 | tak | 2019 | — | https://arxiv.org/abs/1806.03198 | DUPLIKAT; brak urldate |
| 21 | `goodfellow2016` | @book | 180, 793 | tak | 2016 | — | https://www.deeplearningbook.org | DUPLIKAT; brak urldate |
| 22 | `zauner2010` | @mastersthesis | 188, 801 | tak | 2010 | — | https://www.phash.org/docs/pubs/thesis_zauner.pdf | DUPLIKAT; brak urldate |
| 23 | `jm3` | @book | 196, 809 | tak | 2026 | — | https://web.stanford.edu/~jurafsky/slp3/ | DUPLIKAT; brak urldate |
| 24 | `aws_s3_50tb` | @online | 207, 820 | tak | 2025 | 2026-10-14 | https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-s3-maximum-object-size-50-tb/ | DUPLIKAT |
| 25 | `aws_s3_namespaces` | @online | 215, 828 | tak | 2026 | 2026-10-14 | https://docs.aws.amazon.com/AmazonS3/latest/userguide/gpbucketnamespaces.html | DUPLIKAT |
| 26 | `aws_s3_metadata` | @online | 223, 836 | **nie** | 2026 | 2026-10-14 | https://docs.aws.amazon.com/AmazonS3/latest/userguide/copy-object.html | DUPLIKAT |
| 27 | `aws_s3_integrity` | @online | 231, 844 | tak | 2026 | 2026-10-14 | https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity-upload.html | DUPLIKAT |
| 28 | `aws_s3_pricing` | @online | 239, 852 | tak | 2026 | 2026-10-14 | https://aws.amazon.com/s3/pricing/ | DUPLIKAT |
| 29 | `aws_dynamodb_docs` | @online | 247, 860 | tak | — | 2026-10-14 | https://aws.amazon.com/documentation-overview/dynamodb/ | DUPLIKAT; brak date/year |
| 30 | `aws_dynamodb_keyvalue` | @online | 254, 867 | tak | — | 2026-10-14 | https://aws.amazon.com/nosql/key-value/ | DUPLIKAT; brak date/year |
| 31 | `aws_dynamodb_datamodeling` | @online | 261, 874 | **nie** | — | 2026-10-14 | https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/data-modeling.html | DUPLIKAT; brak date/year |
| 32 | `aws_architecture_icons` | @online | 268, 881 | tak | — | 2026-10-14 | https://aws.amazon.com/architecture/icons/ | DUPLIKAT; brak date/year |
| 33 | `commons_wikimedia_aws` | @online | 275, 888 | tak | — | 2026-10-25 | https://commons.wikimedia.org/wiki/File:Amazon_Web_Services_Logo.svg | DUPLIKAT; brak date/year |
| 34 | `aws_overview` | @online | 282, 895 | tak | — | 2026-10-25 | https://aws.amazon.com/what-is-aws/ | DUPLIKAT; brak date/year |
| 35 | `aws_pricing` | @online | 289, 902 | tak | — | 2026-10-25 | https://aws.amazon.com/pricing/ | DUPLIKAT; brak date/year |
| 36 | `aws_global_infrastructure` | @online | 296, 909 | tak | — | 2026-10-25 | https://aws.amazon.com/about-aws/global-infrastructure/ | DUPLIKAT; brak date/year |
| 37 | `aws_sdk_docs` | @online | 303, 916 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/sdkref/latest/guide/overview.html | DUPLIKAT; brak date/year |
| 38 | `aws_pricing_how_it_works` | @online | 310, 923 | tak | — | 2026-10-25 | https://aws.amazon.com/pricing/how-aws-pricing-works/ | DUPLIKAT; brak date/year |
| 39 | `gregoriadis2024cdc` | @article | 319, 932 | tak | 2024-09-28 | 2026-10-25 | https://arxiv.org/html/2409.06066v3 ; doi:10.48550/arXiv.2409.06066 | DUPLIKAT |
| 40 | `truong2025cdc` | @inproceedings | 333, 946 | **nie** | 2025 | 2026-10-25 | https://dl.acm.org/doi/10.1145/3719027.3744870 ; doi:10.1145/3719027.3744870 | DUPLIKAT |
| 41 | `restic2026chunker` | @online | 344, 957 | tak | 2026-06-20 | 2026-10-25 | https://pkg.go.dev/github.com/restic/chunker@v0.5.0 | DUPLIKAT |
| 42 | `restic2026code` | @online | 354, 967 | tak | — | 2026-10-25 | https://github.com/restic/chunker/blob/v0.5.0/chunker.go | DUPLIKAT; brak date/year |
| 43 | `nist2015sha` | @report | 363, 976 | **nie** | 2015-08 | 2026-10-25 | https://csrc.nist.gov/pubs/fips/180-4/upd1/final ; doi:10.6028/NIST.FIPS.180-4 | DUPLIKAT |
| 44 | `awsQuery` | @online | 375, 988 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Query.Other.html | DUPLIKAT; brak date/year |
| 45 | `awsGetItem` | @online | 383, 996 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_GetItem.html | DUPLIKAT; brak date/year |
| 46 | `finops_principles` | @online | 396, 1009 | tak | — | 2026-10-25 | https://www.finops.org/framework/principles/ | DUPLIKAT; brak date/year |
| 47 | `go_effective` | @online | 403, 1016 | tak | — | 2026-10-25 | https://go.dev/doc/effective_go | DUPLIKAT; brak date/year |
| 48 | `go_pipelines` | @online | 411, 1024 | tak | 2014-03-13 | 2026-10-25 | https://go.dev/blog/pipelines | DUPLIKAT |
| 49 | `grpc_core_concepts` | @online | 419, 1032 | tak | — | 2026-10-25 | https://grpc.io/docs/what-is-grpc/core-concepts/ | DUPLIKAT; brak date/year |
| 50 | `grpc_status_codes` | @online | 426, 1039 | tak | — | 2026-10-25 | https://grpc.io/docs/guides/status-codes/ | DUPLIKAT; brak date/year |
| 51 | `grpc_core_limits` | @online | 433, 1046 | tak | — | 2026-10-25 | https://grpc.github.io/grpc/core/group__grpc__arg__keys.html | DUPLIKAT; brak date/year |
| 52 | `protobuf_encoding` | @online | 441, 1054 | tak | — | 2026-10-25 | https://protobuf.dev/programming-guides/encoding/ | DUPLIKAT; brak date/year |
| 53 | `rfc9113` | @techreport | 448, 1061 | tak | 2022-06 | 2026-10-25 | https://www.rfc-editor.org/rfc/rfc9113.html | DUPLIKAT |
| 54 | `pgvector_docs` | @online | 459, 1072 | tak | — | 2026-10-25 | https://github.com/pgvector/pgvector | DUPLIKAT; brak date/year |
| 55 | `python_tempfile` | @online | 467, 1080 | tak | — | 2026-10-25 | https://docs.python.org/3/library/tempfile.html | DUPLIKAT; brak date/year |
| 56 | `aws_read_consistency` | @online | 475, 1088 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.ReadConsistency.html | DUPLIKAT; brak date/year |
| 57 | `aws_s3_versioning_workflows` | @online | 482, 1095 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/AmazonS3/latest/userguide/versioning-workflows.html | DUPLIKAT; brak date/year |
| 58 | `aws_s3_events` | @online | 489, 1102 | **nie** | — | 2026-10-25 | https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html | DUPLIKAT; brak date/year |
| 59 | `aws_sqs_standard` | @online | 496, 1109 | **nie** | — | 2026-10-25 | https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues.html | DUPLIKAT; brak date/year |
| 60 | `aws_lambda_quotas` | @online | 503, 1116 | **nie** | — | 2026-10-25 | https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html | DUPLIKAT; brak date/year |
| 61 | `aws_ec2_accelerated` | @online | 510, 1123 | **nie** | — | 2026-10-25 | https://docs.aws.amazon.com/ec2/latest/instancetypes/ac.html | DUPLIKAT; brak date/year |
| 62 | `aws_aurora_vectors` | @online | 517, 1130 | **nie** | — | 2026-10-25 | https://docs.aws.amazon.com/vector-databases/ | DUPLIKAT; brak date/year |
| 63 | `localstack_overview` | @online | 529, 1142 | tak | — | 2026-10-25 | https://docs.localstack.cloud/aws/getting-started/ | DUPLIKAT; brak date/year |
| 64 | `go_errgroup` | @online | 536, 1149 | tak | — | 2026-10-25 | https://pkg.go.dev/golang.org/x/sync/errgroup | DUPLIKAT; brak date/year |
| 65 | `go_io_reader` | @online | 544, 1157 | tak | — | 2026-10-25 | https://pkg.go.dev/io | DUPLIKAT; brak date/year |
| 66 | `grpc_go_client` | @online | 552, 1165 | tak | — | 2026-10-25 | https://pkg.go.dev/google.golang.org/grpc | DUPLIKAT; brak date/year |
| 67 | `grpc_deadlines` | @online | 560, 1173 | tak | — | 2026-10-25 | https://grpc.io/docs/guides/deadlines/ | DUPLIKAT; brak date/year |
| 68 | `postgres16_locking` | @online | 567, 1180 | tak | — | 2026-10-25 | https://www.postgresql.org/docs/16/explicit-locking.html | DUPLIKAT; brak date/year |
| 69 | `psycopg_transactions` | @online | 575, 1188 | tak | — | 2026-10-25 | https://www.psycopg.org/psycopg3/docs/basic/transactions.html | DUPLIKAT; brak date/year |
| 70 | `aws_s3_put_object` | @online | 586, 1199 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/AmazonS3/latest/API/API_PutObject.html | DUPLIKAT; brak date/year |
| 71 | `aws_s3_object_metadata` | @online | 593, 1206 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/AmazonS3/latest/userguide/UsingMetadata.html | DUPLIKAT; brak date/year |
| 72 | `aws_query_api` | @online | 600, 1213 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_Query.html | DUPLIKAT; brak date/year |
| 73 | `aws_dynamodb_components` | @online | 607, 1220 | tak | — | 2026-10-25 | https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/HowItWorks.CoreComponents.html | DUPLIKAT; brak date/year |
| 74 | `malkov2020hnsw` | @article | 1231 | tak | 2020 | — | doi:10.1109/TPAMI.2018.2889473 |  |
| 75 | `pechpacheco2000` | @inproceedings | 1242 | tak | 2000 | — | doi:10.1109/ICPR.2000.903548 |  |
| 76 | `pertuz2013focus` | @article | 1252 | tak | 2013 | — | doi:10.1016/j.patcog.2012.11.011 |  |
| 77 | `peli1990contrast` | @article | 1263 | tak | 1990 | — | doi:10.1364/JOSAA.7.002032 |  |
| 78 | `mittal2012brisque` | @article | 1274 | tak | 2012 | — | doi:10.1109/TIP.2012.2214050 |  |
| 79 | `wang2004ssim` | @article | 1285 | tak | 2004 | — | doi:10.1109/TIP.2003.819861 |  |
| 80 | `fawcett2006roc` | @article | 1296 | tak | 2006 | — | doi:10.1016/j.patrec.2005.10.010 |  |
| 81 | `deng2009imagenet` | @inproceedings | 1307 | tak | 2009 | — | doi:10.1109/CVPR.2009.5206848 |  |
| 82 | `papakipos2022isc` | @misc | 1316 | tak | 2022 | 2026-11-07 | https://arxiv.org/abs/2202.04007 |  |
| 83 | `hanley1983rule` | @article | 1326 | tak | 1983 | — | doi:10.1001/jama.1983.03330370053031 |  |
| 84 | `kaggle_crystal0801` | @online | 1337 | tak | — | 2026-11-07 | https://www.kaggle.com/datasets/crystal0801/near-duplicate-dataset | brak date/year |
| 85 | `pillow_image` | @online | 1346 | tak | — | 2026-11-07 | https://pillow.readthedocs.io/en/stable/reference/Image.html | brak date/year |
| 86 | `opencv_laplacian` | @online | 1353 | tak | — | 2026-11-07 | https://docs.opencv.org/4.x/d4/d86/group__imgproc__filter.html | brak date/year |
| 87 | `hf_m3_sscd` | @online | 1360 | tak | — | 2026-11-07 | https://huggingface.co/m3/sscd-copy-detection | brak date/year |
| 88 | `scipy_cosine` | @online | 1369 | tak | — | 2026-11-07 | https://docs.scipy.org/doc/scipy/reference/generated/scipy.spatial.distance.cosine.html | brak date/year |
| 89 | `aws_dynamodb_pricing` | @online | 1378 | tak | — | 2026-11-22 | https://aws.amazon.com/dynamodb/pricing/on-demand/ | brak date/year |
| 90 | `aws_aurora_pricing` | @online | 1385 | tak | — | 2026-11-22 | https://aws.amazon.com/rds/aurora/pricing/ | brak date/year |
| 91 | `aws_rds_postgresql_pricing` | @online | 1392 | tak | — | 2026-11-22 | https://aws.amazon.com/rds/postgresql/pricing/ | brak date/year |
| 92 | `aws_price_list_api` | @online | 1399 | tak | — | 2026-11-22 | https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-price-list-query-api.html | brak date/year |

### 4. Zgodność `\cite` ↔ `.bib`

Wyodrębniono wszystkie `\cite`, `\parencite`, `\textcite`, `\footcite`, `\autocite`, `\nocite` (także z wieloma kluczami) z `main.tex` i `tex/*.tex` (wraz z `tex/fig/*.tex`). Występuje wyłącznie `\cite`: 194 aktywne wystąpienia, 75 unikalnych kluczy, 23 cytowania wielokluczowe. `\nocite` nie ma. 6 cytowań jest w zakomentowanej sekcji 3.7 (`3-architecture.tex:327, 329, 342, 345, 359, 362`).

#### 4.1. Klucze cytowane, których brak w `.bib`

**Brak.** Wszystkie 75 kluczy istnieje w `.bib`. Uwaga: ostatni `main.blg` (22.11.2026) raportuje 55 kluczy, więc `main.bbl` jest nieaktualny wobec obecnego tekstu. Przed oddaniem trzeba przebudować pracę (`latexmk -pdf`).

#### 4.2. Pozycje `.bib` nigdy niecytowane (17; przy biblatex nie trafią do spisu)

| Klucz | Pochodzenie | Zalecenie |
|---|---|---|
| `szczypiorski2015`, `wang97`, `goedel95`, `benzmuller2014`, `duqu2011`, `wozniak2018`, `koons2005`, `dcp19` | przykłady szablonu | zostawić (nie drukują się); nie dodawać `\nocite` |
| `aws_s3_events`, `aws_sqs_standard`, `aws_lambda_quotas`, `aws_ec2_accelerated`, `aws_aurora_vectors` | zakomentowana sekcja 3.7 | **zacytować w 6:11**, gdzie te same twierdzenia przeniesiono do Podsumowania (L1.4, L3.12); dla `aws_aurora_vectors` najpierw poprawić URL i tytuł (sekcja 2) |
| `nist2015sha` | dubluje `shs2015` | zostawić niecytowany |
| `truong2025cdc` | rozdz. 3 (CDC) | opcjonalnie zacytować w 2.4.3 albo w ograniczeniach (podział CDC zdradza informacje o treści; praca proponuje poprawki). Bez potrzeby nie wprowadzać nowego wątku |
| `aws_s3_metadata` | rozdz. 2 | tytuł nie pasuje do klucza (kopiowanie obiektów); nie cytować |
| `aws_dynamodb_datamodeling` | rozdz. 2 | opcjonalnie w 2.3 (projekt kluczy `PK`/`SK`), np. 2:88 obok `aws_dynamodb_components` |

#### 4.3. Cytowania podejrzane (umiejscowienie lub zgodność z treścią źródła)

Sprawdzono treść źródeł: README SSCD, PDF pracy SSCD (arXiv 2202.10261), PDF DISC2021 (arXiv 2106.09672), README pgvector, strony AWS i Kaggle.

| Miejsce | Twierdzenie | Problem | Zalecenie |
|---|---|---|---|
| 2:110 (L2.4) | „Ze względu na znane metody konstruowania kolizji algorytm wycofano…”, z `\cite{rfc1321}` na końcu akapitu | RFC 1321 (04/1992) opisuje algorytm i nie mówi o kolizjach. Cytowanie obejmuje trzy różne twierdzenia | `rfc1321` zostaje po zdaniu o 512/128 bitach i 64 krokach; po zdaniu o kolizjach dodać `~\cite{wang2005md5,rfc6151}` |
| 4:5 | „Funkcje skrótu kryptograficznego nie wykrywają takich par…~\cite{pizzi2022sscd}” | Praca SSCD nie omawia skrótów: słowo „hash” nie występuje w PDF arXiv | zostawić klucz (zakaz usuwania), ale dodać źródło, które to twierdzenie popiera: `\cite{pizzi2022sscd,zauner2010}` albo odesłanie do 2.4.4 |
| 2:64 | trzy składowe kosztu S3 (wolumen, transfer, operacje API), `\cite{aws_s3_service, aws_s3_welcome_doc}` | strona marketingowa i „What is S3?” nie podają cennika | dodać `aws_s3_pricing` (strona zawiera m.in. „PUT, COPY, POST, LIST requests (per 1,000 requests)”) |
| 2:68 | PUT/COPY/POST droższe niż GET | brak cytowania; dotyczy cennika | `~\cite{aws_s3_pricing}` na końcu punktu |
| 2:51–54 | podział metadanych na systemowe i użytkownika, `x-amz-meta-` | cytowane są tylko ogólne `aws_s3_service, aws_s3_welcome_doc`, a właściwe źródło `aws_s3_object_metadata` pojawia się dopiero w 2:58 | dodać `aws_s3_object_metadata` w 2:51 |
| 2:35, 41, 51, 64 | ten sam zestaw `\cite{aws_s3_service, aws_s3_welcome_doc}` w czterech akapitach o różnych twierdzeniach | cytowanie „hurtowe”; strona `/pm/serv-s3/` to strona kampanii | uzupełnić o źródła szczegółowe jak wyżej |
| 2:17 | „Każdy z nich obejmuje co najmniej dwie odseparowane strefy dostępności…~\cite{aws_global_infrastructure}” | strona źródłowa podaje „three Availability Zones (AZs) per Region” | poprawić treść na „co najmniej trzy” albo „trzy” |
| 2:17 | „ponad dwieście produktów”, `\cite{aws_overview}` | strona renderuje treść skryptem, więc liczby nie dało się potwierdzić narzędziowo; tytuł strony to „Why Choose AWS?” | **do weryfikacji ręcznej** w przeglądarce |
| 2:104 | „W rozwiązaniach produkcyjnych najczęściej opiera się to na algorytmach MD5 lub funkcjach z rodziny SHA-2.” | uogólnienie bez źródła | złagodzić („Stosuje się m.in.…”) albo **do weryfikacji** (brak sprawdzonego źródła ilościowego) |
| 3:52 | `\cite{aws_s3_welcome_doc,awsGetItem,pgvector_docs}` na końcu zdania uzasadniającego podział warstw | trzy źródła do trzech części zdania, przypisanie czytelne | dopuszczalne; ewentualnie rozdzielić na trzy miejsca |
| 5:158 | jedno `\cite` z pięcioma kluczami po zdaniu o pobraniu stawek | zdanie mówi o stawkach S3 i DynamoDB, a Aurora/RDS zasilają tabelę 5.5 | dopuszczalne; czytelniej: `aws_price_list_api` po „Price List API”, cenniki S3/DynamoDB po stawkach, Aurora/RDS przy tabeli `tab:finops-zwrot` |
| 2:204–212 | miara kosinusowa za podręcznikiem NLP `jm3` (6 cytowań) | źródło poprawne, ale spoza dziedziny wizji | dopuszczalne; definicja jest ogólna |
| 1:26 (L1.6) | `\LaTeX{}~\cite{goossens93}` | wydanie z 1993 r. (pozostałość szablonu) | zostaje zgodnie z decyzją autora |

Sprawdzone i **zgodne ze źródłem**: 2:171 (GeM p = 3), 2:183 (τ = 0,05 wobec 0,1 w SimCLR), 2:195 (λ = 30), 4:13 (definicja kopii „the same 2D image source”), 4:39 (61,5 − 13,1 ≈ 48 pp), 4:55 (mixup i cutmix po 2,5%), 2:212, 4:143 i 5:66 (podobieństwo 0,75, precyzja 90%, euklidesowa 0,7, kwadrat 0,5 w README SSCD), 4:63 (288 px lub 320×320), 4:184 (4·d + 8 bajtów), 4:190 (m = 16, ef_construction = 64, ef_search = 40), 4:192 (HNSW wobec IVFFlat), 4:223 (skanowanie iteracyjne od 0.8.0), 4:458 (10 000 kopii i 40 000 obrazów rozpraszających w każdym zbiorze zapytań), 4:429 (Kaggle: autor, CC BY-NC 4.0), 4:59 (karta HF odsyła do repozytorium Meta).

Uwaga merytoryczna przy 4:458: praca DISC2021 podaje, że dla zbioru rozwojowego udostępniono odpowiedzi dla 25 000 zapytań (sekcja o materiałach konkursu), a tekst opisuje lokalny plik z 10 000 par. To nie jest sprzeczność (plik lokalny dotyczy innego wydania), ale można dopisać zdanie wyjaśniające (por. instrukcja, w. 79).

#### 4.4. Typografia cytowań (L2.5)

Spację zamiast `~` przed `\cite` mają trzy podpisy: `2-tech-stack-overview.tex:13` („Wikimedia Commons \cite{…}”), `:31` i `:82` („AWS Architecture Icons \cite{…}”). Dodatkowo `4-ai-module.tex:21–22`: `\cite{pizzi2022sscd}` zaczyna nowy wiersz źródła po słowie „podstawie”, co LaTeX składa jako zwykłą spację. Poprawka: `podstawie~\cite{pizzi2022sscd}`. Pozostałe 190 wystąpień ma `~`.

### 5. Brakujące cytowania w tekście

Odnotowano pierwsze merytoryczne wystąpienie w rozdziale. Priorytety: **W**ysoki (twierdzenie faktograficzne lub kluczowa technologia bez źródła), **Ś**redni, **N**iski (uzupełnienie). Klucze z sekcji 6 to nowe, zweryfikowane wpisy. Klucze oznaczone „(istn.)” już są w `.bib`, więc wystarczy dopisać je do `\cite`.

| # | Plik:linia | Termin / twierdzenie | Proponowane źródło (klucz) | Prior. | Zadanie |
|---|---|---|---|---|---|
| 1 | 2-tech-stack-overview.tex:21 | „How AWS Pricing Works” (martwy link) | `aws_pricing_whitepaper` (biała księga AWS z 24.02.2023) albo podmiana URL w `aws_pricing_how_it_works` | W | L2.3 |
| 2 | 2-tech-stack-overview.tex:110 | kolizje MD5, wycofanie z zastosowań kryptograficznych | `wang2005md5` (DOI 10.1007/11426639_2), `rfc6151` (DOI 10.17487/RFC6151) | W | L2.4 |
| 3 | 2-tech-stack-overview.tex:180 | MixUp, CutMix | `zhang2018mixup` (arXiv 1710.09412), `yun2019cutmix` (DOI 10.1109/ICCV.2019.00612) | W | – |
| 4 | 2-tech-stack-overview.tex:183 | funkcja straty InfoNCE | `oord2018cpc` (arXiv 1807.03748), praca wprowadzająca InfoNCE; `pizzi2022sscd` zostaje | W | – |
| 5 | 2-tech-stack-overview.tex:227 | HNSW (pierwsze wystąpienie w rozdz. 2) | `malkov2020hnsw` (istn.) | W | – |
| 6 | 3-architecture.tex:33 | `torch` 2.9.1, Docker Compose, obraz `pgvector/pgvector:pg16` | `paszke2019pytorch`, `docker_compose_docs`; pgvector: `pgvector_docs` (istn.) | W | L3.2 |
| 7 | 3-architecture.tex:72 | PyTorch, modele TorchScript | `paszke2019pytorch`, `pytorch_torchscript` (dokumentacja PyTorch 2.9); `sscd_repo` zostaje | W | – |
| 8 | 4-ai-module.tex:423 | 95-procentowy przedział ufności Wilsona | `wilson1927` (DOI 10.1080/01621459.1927.10502953), opcjonalnie `brown2001interval` (DOI 10.1214/ss/1009213286) | W | L4.11 |
| 9 | 5-experiments-finops.tex:80, 86 | przedziały Wilsona w podpisach rys. i tab. | jak wyżej (`wilson1927`); wystarczy w 4:423, w podpisach opcjonalnie | Ś | – |
| 10 | 5-experiments-finops.tex:189 | Amazon S3 Vectors | `aws_s3_vectors` (dokumentacja); cena: `aws_s3_pricing` (istn., strona zawiera sekcję S3 Vectors) | W | – |
| 11 | 5-experiments-finops.tex:190, 192 | Aurora Serverless v2, min. 0 ACU (auto-pause), 0,5 ACU | `aws_aurora_autopause`; cena: `aws_aurora_pricing` (istn.) | W | – |
| 12 | 5-experiments-finops.tex:191 | RDS `db.t4g.micro` | `aws_rds_postgresql_pricing` (istn.), opcjonalnie `aws_rds_instance_classes` | Ś | – |
| 13 | 5-experiments-finops.tex:215 | bezpłatne 25 GB przechowywania DynamoDB | `aws_dynamodb_pricing` (istn.; strona: „the first 25 GB of storage are included in the AWS Free Tier”) | W | – |
| 14 | 6-podsumowanie.tex:11 | powiadomienia S3 → SQS; „co najmniej raz”, zmiana kolejności; Lambda; EC2 z GPU; Aurora PostgreSQL z pgvector | `aws_s3_events`, `aws_sqs_standard`, `aws_lambda_quotas`, `aws_ec2_accelerated`, `aws_aurora_vectors` (wszystkie istn., niecytowane) | W | L1.4, L3.12 |
| 15 | 6-podsumowanie.tex:11 | normalizacja zbiorem tła: μAP 61,5% → 72,5% | `pizzi2022sscd` (istn.) | W | L1.4 |
| 16 | 4-ai-module.tex:5 | skróty nie wykrywają przekodowanych kopii | `zauner2010` (istn.) lub `shs2015` (istn.) obok `pizzi2022sscd` | W | – |
| 17 | 6-podsumowanie.tex:7 | Amazon S3 Vectors | `aws_s3_vectors` | Ś | L1.4 |
| 18 | 1-wstep.tex:9 | SSCD, Near Duplicate Dataset, DISC2021, LocalStack (pierwsze wystąpienia) | `pizzi2022sscd`, `kaggle_crystal0801`, `douze2021disc`, `localstack_overview` (istn.) | Ś | L1.6 |
| 19 | 1-wstep.tex:26 | pakiet TikZ | `pgf_tikz` (CTAN) | Ś | L1.6 |
| 20 | 2-tech-stack-overview.tex:17 | „co najmniej dwie strefy” | treść do poprawy (źródło mówi o trzech), cytowanie bez zmian | Ś | – |
| 21 | 2-tech-stack-overview.tex:51–54 | metadane systemowe i użytkownika, `x-amz-meta-` | `aws_s3_object_metadata` (istn.) | Ś | L2.3 |
| 22 | 2-tech-stack-overview.tex:58 | format JSON | `rfc8259` (DOI 10.17487/RFC8259) | Ś | – |
| 23 | 2-tech-stack-overview.tex:64–68 | składowe kosztu S3, PUT/COPY/POST droższe od GET | `aws_s3_pricing` (istn.) | Ś | L2.3 |
| 24 | 2-tech-stack-overview.tex:88, 141 | kroczący odcisk Rabina jako warunek granicy CDC | `muthitacharoen2001lbfs` (LBFS, SOSP 2001, pierwsze zastosowanie odcisków Rabina do CDC); oryginalny raport M. O. Rabin, *Fingerprinting by Random Polynomials* (TR-15-81, Harvard, 1981): **do weryfikacji** (nie znaleziono oficjalnego, stabilnego URL) | Ś | – |
| 25 | 2-tech-stack-overview.tex:104 | „najczęściej MD5 lub SHA-2” | **do weryfikacji** (brak źródła ilościowego); złagodzić zdanie | Ś | L2.4 |
| 26 | 2-tech-stack-overview.tex:146 | efekt lawinowy | `webster1985sbox` (DOI 10.1007/3-540-39799-X_41; kryterium lawinowe) | Ś | – |
| 27 | 2-tech-stack-overview.tex:222 | PostgreSQL | `postgres16_docs` | Ś | – |
| 28 | 3-architecture.tex:290 | `ThreadPoolExecutor` (pula wątków serwera gRPC) | `python_concurrent_futures` | Ś | L3.10 |
| 29 | 4-ai-module.tex:59 | `hf_hub_download` bez `revision` | `hf_hub_download_docs` | Ś | – |
| 30 | 4-ai-module.tex:61 | `torch.jit.load`, tryb ewaluacji | `pytorch_torchscript` | Ś | – |
| 31 | 4-ai-module.tex:72–79 | statystyki normalizacji ImageNet (0,485/0,456/0,406; 0,229/0,224/0,225) | `sscd_repo` (istn.; README SSCD zawiera dokładnie te wartości w `transforms.Normalize`) | Ś | – |
| 32 | 4-ai-module.tex:105 (tabela) | `torch.inference_mode()` | `pytorch_inference_mode` | N | – |
| 33 | 4-ai-module.tex:329 | bloki 8×8 kompresji JPEG | `itu_t81` (ITU-T T.81) lub `wallace1992jpeg` (DOI 10.1109/30.125072) | Ś | L4.5 |
| 34 | 4-ai-module.tex:509 | `boto3`, `TRUNCATE` | `boto3_docs`, `postgres16_truncate` | N | L4.10 |
| 35 | 5-experiments-finops.tex:142 | współczynnik korelacji rang Spearmana | `spearman1904` (DOI 10.2307/1412159) | Ś | – |
| 36 | 4-ai-module.tex:29–31 (tab. 4.1) | Multigrain, DINO ViT-B/16 | `berman2019multigrain` (arXiv 1902.05509), `caron2021dino` (DOI 10.1109/ICCV48922.2021.00951); tabela jest „na podstawie” SSCD, więc opcjonalne | N | – |
| 37 | 4-ai-module.tex:113 | znacznik orientacji EXIF | `cipa_exif2026` (CIPA DC-008-Translation-2026, Exif 3.1) | N | L4.3 |
| 38 | 4-ai-module.tex:252 | rozdzielczość UHD 3840×2160 | `itu_bt2020` (ITU-R BT.2020-2) | N | – |
| 39 | 2-tech-stack-overview.tex:43 | polityki IAM | `aws_iam_docs` | N | – |
| 40 | 1-wstep.tex:9 / 3-architecture.tex:33 | języki Go (1.26) i Python (3.12) | `go_spec`, `python312_reference`; Go ma już `go_effective` (istn.) w 3:70 | N | – |
| 41 | 2-tech-stack-overview.tex:19 / main.tex:213 | AWS SDK dla Go v2 (wersja w zał. 2) | `aws_sdk_go_v2` obok `aws_sdk_docs` (istn.) | N | L1.5 |

Nie wymagają nowego źródła, bo cytowanie już istnieje w miejscu użycia: SHA-256/FIPS 180-4, ResNet-50, GeM, DISC2021 w rozdz. 2 i 4, Near Duplicate Dataset w 4:429, pgvector, odległość kosinusowa (`<=>`), wariancja laplasjanu (Pech-Pacheco), ROC/AUC (Fawcett), DynamoDB, S3, AWS Price List API, skróty percepcyjne (Zauner), restic/chunker, gRPC, Protocol Buffers, HTTP/2, LocalStack w rozdz. 3, Hugging Face (`hf_m3_sscd`), SciPy `cosine`, Pillow `Image.draft`, OpenCV. W tekście nie występują FAISS ani dHash. Załącznik 1 (`main.tex:172`, Docker, uv, Jupyter) może pozostać bez cytowań: to instrukcja, nie twierdzenia. Dla `uv` nie podaję wpisu, bo nie udało się potwierdzić autora dokumentacji (**do weryfikacji**).

### 6. Gotowe wpisy biblatex do dopisania na końcu `bibliografia.bib`

Wszystkie adresy otwarto 2026-11-28 (kod 200; DOI rozwiązują się, metadane sprawdzone w Crossref lub API arXiv). Dla pozycji z DOI bez pola `url` dodano `urldate` zgodnie z regułą instrukcji „każda z `urldate`”: biblatex go nie drukuje, gdy nie ma `url`. Wpisy dopisywać za ostatnim wpisem (`aws_price_list_api`), najlepiej po usunięciu duplikatów z sekcji 3.1.

```bibtex
% ========= Uzupełnienie po audycie bibliografii (2026-11-28) =========
% Adresy i DOI sprawdzone 2026-11-28 (curl, Crossref, API arXiv).

% --- zastępstwo martwego adresu aws_pricing_how_it_works (2:21) ---
@online{aws_pricing_whitepaper,
  author  = {{Amazon Web Services}},
  title   = {How {AWS} Pricing Works},
  subtitle = {{AWS} Whitepaper},
  date    = {2023-02-24},
  url     = {https://docs.aws.amazon.com/whitepapers/latest/how-aws-pricing-works/abstract-and-introduction.html},
  urldate = {2026-11-28}
}

% --- rozdział 2: funkcje skrótu, CDC, JSON ---
@inproceedings{wang2005md5,
  author    = {Wang, Xiaoyun and Yu, Hongbo},
  title     = {How to Break {MD5} and Other Hash Functions},
  booktitle = {Advances in Cryptology -- {EUROCRYPT} 2005},
  series    = {Lecture Notes in Computer Science},
  publisher = {Springer},
  pages     = {19--35},
  year      = {2005},
  doi       = {10.1007/11426639_2},
  urldate   = {2026-11-28}
}

@techreport{rfc6151,
  author      = {Turner, Sean and Chen, Lily},
  title       = {Updated Security Considerations for the {MD5} Message-Digest and the {HMAC-MD5} Algorithms},
  type        = {Request for Comments},
  number      = {6151},
  institution = {Internet Engineering Task Force},
  date        = {2011-03},
  doi         = {10.17487/RFC6151},
  url         = {https://www.rfc-editor.org/rfc/rfc6151.html},
  urldate     = {2026-11-28}
}

@inproceedings{webster1985sbox,
  author    = {Webster, A. F. and Tavares, S. E.},
  title     = {On the Design of {S}-Boxes},
  booktitle = {Advances in Cryptology -- {CRYPTO} '85 Proceedings},
  series    = {Lecture Notes in Computer Science},
  publisher = {Springer},
  pages     = {523--534},
  year      = {1986},
  doi       = {10.1007/3-540-39799-X_41},
  urldate   = {2026-11-28}
}

@inproceedings{muthitacharoen2001lbfs,
  author    = {Muthitacharoen, Athicha and Chen, Benjie and Mazi{\`e}res, David},
  title     = {A Low-Bandwidth Network File System},
  booktitle = {Proceedings of the 18th {ACM} Symposium on Operating Systems Principles ({SOSP} '01)},
  publisher = {Association for Computing Machinery},
  pages     = {174--187},
  date      = {2001-10},
  doi       = {10.1145/502034.502052},
  urldate   = {2026-11-28}
}

@techreport{rfc8259,
  author      = {Bray, Tim},
  title       = {The {JavaScript} Object Notation ({JSON}) Data Interchange Format},
  type        = {Request for Comments},
  number      = {8259},
  institution = {Internet Engineering Task Force},
  date        = {2017-12},
  doi         = {10.17487/RFC8259},
  url         = {https://www.rfc-editor.org/rfc/rfc8259.html},
  urldate     = {2026-11-28},
  note        = {Redaktor dokumentu}
}

% --- rozdział 2: uczenie samonadzorowane ---
@inproceedings{zhang2018mixup,
  author     = {Zhang, Hongyi and Cisse, Moustapha and Dauphin, Yann N. and Lopez-Paz, David},
  title      = {mixup: Beyond Empirical Risk Minimization},
  booktitle  = {International Conference on Learning Representations ({ICLR})},
  year       = {2018},
  eprint     = {1710.09412},
  eprinttype = {arXiv},
  url        = {https://arxiv.org/abs/1710.09412},
  urldate    = {2026-11-28}
}

@inproceedings{yun2019cutmix,
  author    = {Yun, Sangdoo and Han, Dongyoon and Oh, Seong Joon and Chun, Sanghyuk and Choe, Junsuk and Yoo, Youngjoon},
  title     = {{CutMix}: Regularization Strategy to Train Strong Classifiers with Localizable Features},
  booktitle = {2019 {IEEE/CVF} International Conference on Computer Vision ({ICCV})},
  pages     = {6022--6031},
  year      = {2019},
  doi       = {10.1109/ICCV.2019.00612},
  url       = {https://arxiv.org/abs/1905.04899},
  urldate   = {2026-11-28}
}

@online{oord2018cpc,
  author     = {van den Oord, Aaron and Li, Yazhe and Vinyals, Oriol},
  title      = {Representation Learning with Contrastive Predictive Coding},
  date       = {2018-07-10},
  eprint     = {1807.03748},
  eprinttype = {arXiv},
  doi        = {10.48550/arXiv.1807.03748},
  url        = {https://arxiv.org/abs/1807.03748},
  urldate    = {2026-11-28}
}

% --- rozdział 2/3: PostgreSQL, PyTorch, Docker, języki ---
@online{postgres16_docs,
  author  = {{The PostgreSQL Global Development Group}},
  title   = {{PostgreSQL} 16 Documentation},
  version = {16},
  url     = {https://www.postgresql.org/docs/16/index.html},
  urldate = {2026-11-28}
}

@inproceedings{paszke2019pytorch,
  author    = {Paszke, Adam and Gross, Sam and Massa, Francisco and Lerer, Adam and Bradbury, James and Chanan, Gregory and Killeen, Trevor and Lin, Zeming and Gimelshein, Natalia and Antiga, Luca and Desmaison, Alban and K{\"o}pf, Andreas and Yang, Edward and DeVito, Zach and Raison, Martin and Tejani, Alykhan and Chilamkurthy, Sasank and Steiner, Benoit and Fang, Lu and Bai, Junjie and Chintala, Soumith},
  title     = {{PyTorch}: An Imperative Style, High-Performance Deep Learning Library},
  booktitle = {Advances in Neural Information Processing Systems 32 ({NeurIPS} 2019)},
  volume    = {32},
  year      = {2019},
  url       = {https://proceedings.neurips.cc/paper/2019/hash/bdbca288fee7f92f2bfa9f7012727740-Abstract.html},
  urldate   = {2026-11-28}
}

@online{pytorch_torchscript,
  author  = {{PyTorch Contributors}},
  title   = {{TorchScript}: {PyTorch} 2.9 documentation},
  version = {2.9},
  url     = {https://docs.pytorch.org/docs/2.9/jit.html},
  urldate = {2026-11-28},
  note    = {Wczytywanie modeli funkcją torch.jit.load}
}

@online{pytorch_inference_mode,
  author  = {{PyTorch Contributors}},
  title   = {inference\_mode: {PyTorch} 2.9 documentation},
  version = {2.9},
  url     = {https://docs.pytorch.org/docs/2.9/generated/torch.autograd.grad_mode.inference_mode.html},
  urldate = {2026-11-28}
}

@online{docker_compose_docs,
  author  = {{Docker Inc.}},
  title   = {Docker Compose: Docker Docs},
  url     = {https://docs.docker.com/compose/},
  urldate = {2026-11-28}
}

@online{python_concurrent_futures,
  author  = {{Python Software Foundation}},
  title   = {concurrent.futures: Launching parallel tasks},
  version = {3.12},
  url     = {https://docs.python.org/3.12/library/concurrent.futures.html},
  urldate = {2026-11-28},
  note    = {Klasa ThreadPoolExecutor}
}

@online{go_spec,
  author  = {{The Go Authors}},
  title   = {The {Go} Programming Language Specification},
  url     = {https://go.dev/ref/spec},
  urldate = {2026-11-28}
}

@online{python312_reference,
  author  = {{Python Software Foundation}},
  title   = {The {Python} Language Reference},
  version = {3.12},
  url     = {https://docs.python.org/3.12/reference/index.html},
  urldate = {2026-11-28}
}

@online{aws_sdk_go_v2,
  author  = {{Amazon Web Services}},
  title   = {What is the {AWS} {SDK} for {Go} v2? -- {AWS} {SDK} for {Go} v2 Developer Guide},
  url     = {https://docs.aws.amazon.com/sdk-for-go/v2/developer-guide/welcome.html},
  urldate = {2026-11-28}
}

@online{aws_iam_docs,
  author  = {{Amazon Web Services}},
  title   = {What is {IAM}? -- {AWS} Identity and Access Management User Guide},
  url     = {https://docs.aws.amazon.com/IAM/latest/UserGuide/introduction.html},
  urldate = {2026-11-28}
}

% --- rozdział 1: skład ---
@online{pgf_tikz,
  author  = {Tantau, Till and {The PGF/TikZ Team}},
  title   = {{PGF}/{TikZ}: Create {PostScript} and {PDF} graphics in {TeX}},
  version = {3.1.12},
  url     = {https://ctan.org/pkg/pgf},
  urldate = {2026-11-28},
  note    = {Strona pakietu w CTAN; wersja według CTAN w dniu dostępu}
}

% --- rozdział 4: AI Worker, jakość obrazu, statystyka ---
@online{hf_hub_download_docs,
  author  = {{Hugging Face}},
  title   = {Downloading files: huggingface\_hub documentation},
  url     = {https://huggingface.co/docs/huggingface_hub/package_reference/file_download},
  urldate = {2026-11-28},
  note    = {Funkcja hf\_hub\_download i parametr revision}
}

@article{wilson1927,
  author  = {Wilson, Edwin B.},
  title   = {Probable Inference, the Law of Succession, and Statistical Inference},
  journal = {Journal of the American Statistical Association},
  volume  = {22},
  number  = {158},
  pages   = {209--212},
  date    = {1927-06},
  doi     = {10.1080/01621459.1927.10502953},
  urldate = {2026-11-28}
}

@article{brown2001interval,
  author  = {Brown, Lawrence D. and Cai, T. Tony and DasGupta, Anirban},
  title   = {Interval Estimation for a Binomial Proportion},
  journal = {Statistical Science},
  volume  = {16},
  number  = {2},
  pages   = {101--133},
  year    = {2001},
  doi     = {10.1214/ss/1009213286},
  urldate = {2026-11-28}
}

@manual{itu_t81,
  author       = {{International Telecommunication Union}},
  title        = {Information technology -- Digital compression and coding of continuous-tone still images -- Requirements and guidelines},
  number       = {ITU-T T.81},
  organization = {ITU-T},
  date         = {1992-09},
  url          = {https://www.itu.int/rec/T-REC-T.81},
  urldate      = {2026-11-28}
}

@article{wallace1992jpeg,
  author  = {Wallace, Gregory K.},
  title   = {The {JPEG} Still Picture Compression Standard},
  journal = {IEEE Transactions on Consumer Electronics},
  volume  = {38},
  number  = {1},
  pages   = {xviii--xxxiv},
  year    = {1992},
  doi     = {10.1109/30.125072},
  urldate = {2026-11-28}
}

@manual{itu_bt2020,
  author       = {{International Telecommunication Union}},
  title        = {Parameter values for ultra-high definition television systems for production and international programme exchange},
  number       = {ITU-R BT.2020-2},
  organization = {ITU-R},
  date         = {2015-10},
  url          = {https://www.itu.int/rec/R-REC-BT.2020},
  urldate      = {2026-11-28}
}

@manual{cipa_exif2026,
  author       = {{Camera \& Imaging Products Association}},
  title        = {Exchangeable image file format for digital still cameras: {Exif} Version 3.1},
  number       = {CIPA DC-008-Translation-2026},
  organization = {CIPA},
  year         = {2026},
  url          = {https://www.cipa.jp/std/documents/download_e.html?CIPA_DC-008-2026-E},
  urldate      = {2026-11-28}
}

@online{boto3_docs,
  author  = {{Amazon Web Services}},
  title   = {Boto3 documentation},
  url     = {https://docs.aws.amazon.com/boto3/latest/},
  urldate = {2026-11-28}
}

@online{postgres16_truncate,
  author  = {{The PostgreSQL Global Development Group}},
  title   = {{PostgreSQL} 16 Documentation: {TRUNCATE}},
  version = {16},
  url     = {https://www.postgresql.org/docs/16/sql-truncate.html},
  urldate = {2026-11-28}
}

@online{berman2019multigrain,
  author     = {Berman, Maxim and J{\'e}gou, Herv{\'e} and Vedaldi, Andrea and Kokkinos, Iasonas and Douze, Matthijs},
  title      = {{MultiGrain}: a unified image embedding for classes and instances},
  date       = {2019-02-14},
  eprint     = {1902.05509},
  eprinttype = {arXiv},
  doi        = {10.48550/arXiv.1902.05509},
  url        = {https://arxiv.org/abs/1902.05509},
  urldate    = {2026-11-28}
}

@inproceedings{caron2021dino,
  author    = {Caron, Mathilde and Touvron, Hugo and Misra, Ishan and J{\'e}gou, Herv{\'e} and Mairal, Julien and Bojanowski, Piotr and Joulin, Armand},
  title     = {Emerging Properties in Self-Supervised Vision Transformers},
  booktitle = {2021 {IEEE/CVF} International Conference on Computer Vision ({ICCV})},
  pages     = {9630--9640},
  year      = {2021},
  doi       = {10.1109/ICCV48922.2021.00951},
  urldate   = {2026-11-28}
}

% --- rozdział 5: statystyka i usługi AWS w modelu kosztów ---
@article{spearman1904,
  author  = {Spearman, C.},
  title   = {The Proof and Measurement of Association between Two Things},
  journal = {The American Journal of Psychology},
  volume  = {15},
  number  = {1},
  pages   = {72--101},
  year    = {1904},
  doi     = {10.2307/1412159},
  urldate = {2026-11-28}
}

@online{aws_s3_vectors,
  author  = {{Amazon Web Services}},
  title   = {Working with {S3} Vectors and vector buckets -- Amazon {S3} User Guide},
  url     = {https://docs.aws.amazon.com/AmazonS3/latest/userguide/s3-vectors.html},
  urldate = {2026-11-28}
}

@online{aws_aurora_autopause,
  author  = {{Amazon Web Services}},
  title   = {Scaling to Zero {ACUs} with automatic pause and resume for Aurora Serverless -- Amazon Aurora User Guide},
  url     = {https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html},
  urldate = {2026-11-28},
  note    = {Minimalna pojemność 0 ACU oznacza automatyczne wstrzymanie}
}

@online{aws_rds_instance_classes,
  author  = {{Amazon Web Services}},
  title   = {{DB} instance classes -- Amazon {RDS} User Guide},
  url     = {https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.html},
  urldate = {2026-11-28}
}
```

Uwagi do wpisów:
- `spearman1904`: Crossref podaje tylko pierwszą stronę (72); zakres 72–101 to standardowy zapis z JSTOR. Strona JSTOR blokuje automaty, więc zakres warto potwierdzić ręcznie.
- `wang2005md5`, `webster1985sbox`: celowo bez numeru tomu LNCS, bo nie udało się go potwierdzić w metadanych Crossref ani Springer. Tytuły tomów i lata (2005, 1986) są potwierdzone.
- `zhang2018mixup`: arXiv potwierdzony. Przynależności do ICLR 2018 nie dało się potwierdzić narzędziowo (OpenReview blokuje automaty); w razie wątpliwości zmienić typ na `@online` z `eprint`.
- `pgf_tikz`: wersja 3.1.12 według strony CTAN w dniu dostępu. Jeśli MiKTeX ma inną wersję pakietu, podać ją (`\pgfversion`).
- `rfc8259`: RFC podaje „T. Bray, Ed.”. Biblatex nie ma pola na rolę redaktora przy `@techreport`, stąd `note`.
- Wszystkie nowe klucze sprawdzono pod kątem kolizji z 92 istniejącymi; żaden się nie powtarza. Blok przechodzi `biber --tool --validate-datamodel` bez błędów składni. Zostaje 16 ostrzeżeń „brak date/year” dla dokumentacji ciągłej, zgodnie z konwencją już przyjętą w pliku (nie przypisywać roku na podstawie daty pobrania).

Kolejność wdrażania: (1) sekcja 3.1 (duplikaty) i martwy URL z sekcji 2, po zgodzie autora; (2) pozycje W z sekcji 5 z nowymi wpisami: `aws_pricing_whitepaper`, `wang2005md5`, `rfc6151`, `zhang2018mixup`, `yun2019cutmix`, `oord2018cpc`, `paszke2019pytorch`, `pytorch_torchscript`, `docker_compose_docs`, `wilson1927`, `aws_s3_vectors`, `aws_aurora_autopause`; (3) przebudowa `latexmk -pdf` i `python -I scripts/thesis_check.py --compare …` (żaden klucz `\cite` nie może zniknąć); (4) pozycje Ś i N.

---

## Część III: Kod a rozdziały 1–4, testy, eksperymenty i wykresy

Repozytorium: `s3-dedup-engine`, gałąź `thesis/eval-and-revisions` (HEAD `4cf984e`, w drzewie roboczym zmiany w `main.tex`, `2-…`, `3-…`, `4-…`). Audyt przeprowadzono tylko do odczytu: nie zmieniono żadnego pliku repozytorium. Uruchomiono testy oraz dwa skrypty pomocnicze w katalogu scratchpad: `nn_fpr.py` (analiza `crystal_pairs.csv`) i `pil_edge.py` (zachowanie Pillow).

Konwencja identyfikatorów: **K…** to zmiany w kodzie (nowe), **X…** to nowe eksperymenty, **G…** to poprawki istniejących wykresów. Dalej używam też ID z instrukcji (E/T/F/L/R/W).

---

### 1. Usunięcie FileNameMatchPipeline: dokładna lista zmian (z diffami)

#### 1.1. Decyzja projektowa

- **Etap usuwamy, ale rekord `FILE#<name>/META` zostaje.** Rekord ten jest potrzebny w `retireReplaced` (`cmd/gateway/main.go:443`): `GetFileByName` odczytuje `ChunkHash` i `FullHash` zastępowanego pliku, a bez nich nie da się usunąć jego rekordu `CHUNK#<c>/FULL#<h>` (`main.go:456-459`). Bez tego zostałby nieaktualny indeks: kopia binarna starej wersji dostałaby `hash_duplicate` i wskazywałaby usunięty obiekt, czyli doszłoby do utraty danych.
- Praca już opisuje dokładnie taki stan po usunięciu etapu:
  - `2-tech-stack-overview.tex:88`: rekord FILE# „nie stanowi dodatkowego etapu detekcji duplikatu”;
  - `3-architecture.tex:57-59, 120, 242-243`;
  - `fig/architektura.tex:77`, `fig/sekwencja.tex:46, 51` (`PutItem FILE#`, `GetItem FILE# starego` przy `replaced`).
- Wniosek: **po zmianie K1 kod będzie zgodny z tekstem i nie trzeba poprawiać tekstu w rozdziałach 1–4.**
- `ExistingS3Key` po usunięciu `name.go` jest ustawiany tylko w `dedup/hash.go:57-59`.
  - Pole ma tag `json:"-"` (`domain/image.go:25`) i **nikt go nie czyta**: ani `main.go`, ani `analytics`.
  - Podmiana i wycofanie korzystają wyłącznie z `ExistingImageKey`, które przychodzi z AI Workera (`similarity.go:40, 56-83`, `main.go:440-465`).
  - Usunięcie pola niczego więc nie psuje.
  - **Pola nie wolno przenieść do `ExistingImageKey`.** Klasyfikacja `semantic_duplicate` i `hash_duplicate` opiera się na warunku `ExistingImageKey != ""` (`analytics/events.go:97-101`, `analytics/collector.go:91-95`).
- `NameMatched` jest używane tylko w `name.go:30` i deklarowane w `image.go:21`, więc usuwamy je.
- Stałe zostają bez zmian:
  - `PrefixFile` i `DynamoSKMeta` są używane w `storage/dynamo.go:50-51, 67-68, 87-88`;
  - `DynamoFileNameAttr` jest używane w `dynamo.go:143`.
- Metody `GetFileByName`, `PutFileByName`, `DeleteFileByName` oraz `FileMeta` i `fileMetaFromItem` zostają. Pola `Width`, `Height` i `SizeBytes` w `FileMeta` czytał tylko log w `name.go`. Rekord je zapisuje, a tekst `3-architecture.tex:59` je wymienia, więc zostawiamy je w modelu.

#### 1.2. Lista zmian K1 (plik:linia)

| # | Plik:linia | Zmiana |
|---|---|---|
| 1 | `services/gateway/internal/dedup/name.go:1-40` | usunąć plik |
| 2 | `services/gateway/cmd/gateway/main.go:105` | usunąć `dedup.NewFileNameMatchPipeline(clients.Dynamo),` |
| 3 | `services/gateway/internal/dedup/pipeline.go:52-53` | usunąć `case *FileNameMatchPipeline: return "file_name"` |
| 4 | `services/gateway/internal/domain/image.go:21` | usunąć `NameMatched` |
| 5 | `services/gateway/internal/domain/image.go:25` + `dedup/hash.go:57-59` | usunąć `ExistingS3Key` i jego przypisanie (wariant minimalny); wariant alternatywny to K3 (pkt 1.4) |
| 6 | `services/gateway/internal/storage/dynamo.go:25` | opcjonalnie poprawić komentarz `// DynamoClient indexes file-name and chunk/full-hash records…` na „stores file records used by retirement and the chunk/full-hash index” |
| 7 | `services/gateway/internal/analytics/collector_test.go` | bez zmian (nie odwołuje się do etapu ani do pól) |
| 8 | Komunikaty logów | znikają razem z `name.go:26` („no prior file name record”) i `name.go:32` („file name collision”); innych nie ma |
| 9 | `scripts/evalkit.py:43` (`STAGES`) | bez zmian, bo `file_name` nigdy nie był analizowany; `stages_total_ms` (`evalkit.py:582-583`) sumuje tylko `STAGES` |
| 10 | `scripts/tests/test_evalkit.py:187, 196` | test nadal przechodzi (`file_name` jest tu przykładem nazwy pomijanej); dla czytelności można zmienić na `"legacy_stage"` |
| 11 | `scripts/finops/finops.py` | usunąć parametr `name_lookup` (szczegóły w pkt 1.3) |
| 12 | `scripts/finops/raport_finops.md:69` | usunąć akapit o `FileNameMatchPipeline` i `--with-name-lookup` |
| 13 | `scripts/finops/test_finops.py` | bez zmian, bo nie używa `name_lookup`; można dodać test „`inserted`: `ddb_reads == 1`” |
| 14 | `README.md:99-104, 110` | lista 3 etapów; w tabeli `> 0.10` zamienić na `> --threshold (default 0.60)` |
| 15 | `CLAUDE.md:56-62` | usunąć punkt 1 i zdanie „The thesis text describes only stages 2–4.” |
| 16 | `scripts/*.ipynb`, `results/` | brak odwołań (grep = 0); żaden zapisany wynik się nie zmienia (pkt 6.3) |
| 17 | `WUT-Thesis/tex/*` | bez zmian (tekst już opisuje 3 etapy i rekord FILE# bez etapu) |

#### 1.3. FinOps: co się zmienia, gdy znika `GetItem FILE#` z etapu

- Domyślny model **już teraz nie liczy** tego odczytu. Domyślnie `name_lookup=False` (`finops.py:224-231, 315`), a flaga `--with-name-lookup` dolicza `n = 1` odczyt do każdego scenariusza (`finops.py:240, 254, 268, 282`).
- **Po K1 liczby w `report_eu-central-1.txt`, `report_us-east-1.txt`, w tabeli `tab:finops-wywolania` (`5-experiments-finops.tex:160-176`) i w `raport_finops.md:67` się nie zmieniają.** Zgadzają się wtedy z kodem dokładnie. Dziś zaniżają realne wywołania o 1 `GetItem` (0,5 RRU) na plik, czyli ok. 0,076 USD na milion plików.
- `GetItem FILE#` przy podmianie (`retireReplaced`) zostaje. Liczy go już scenariusz `substituted` (`finops.py:282`: `Query CHUNK# + GetItem FILE# (retire)`), a tabela w rozdz. 5 (`replaced`, DDB R = 2) jest poprawna.
- Zapisy `PutItem FILE#` (`finops.py:241`) i przechowywanie rekordu FILE# (`finops.py:12, 359, 725, 816`, `raport_finops.md:43, 47`) zostają.

Diff `finops.py` (numery linii jak w obecnym pliku):

```diff
@@ -223,12 +223,10 @@
-def build_scenarios(
-    name_lookup: bool = False, similar_chunk_hit: float = 0.0
-) -> dict[str, Scenario]:
+def build_scenarios(similar_chunk_hit: float = 0.0) -> dict[str, Scenario]:
     """
-    name_lookup=False (domyślnie): bez wycofanego wyszukiwania po nazwie.
     similar_chunk_hit: odsetek bliskich duplikatów, których pierwszy fragment CDC trafia w indeks
                        (wtedy dochodzi GetItem CHUNK#/FULL# zakończony brakiem trafienia).
     """
-    n = 1.0 if name_lookup else 0.0
     h = similar_chunk_hit
@@ (new / exact / similar / substituted)
-            ddb_reads=n + 1,  # Query CHUNK# (Limit=1)
+            ddb_reads=1,  # Query CHUNK# (Limit=1)
-            ddb_reads=n + 2,  # Query CHUNK# + GetItem CHUNK#/FULL#
+            ddb_reads=2,  # Query CHUNK# + GetItem CHUNK#/FULL#
-            ddb_reads=n + 1 + h,  # Query CHUNK# (+ ew. GetItem)
+            ddb_reads=1 + h,  # Query CHUNK# (+ ew. GetItem)
-            ddb_reads=n + 2 + h,  # Query CHUNK# + GetItem FILE# (retire)
+            ddb_reads=2 + h,  # Query CHUNK# + GetItem FILE# (retire)
@@ -315 class Workload
-    name_lookup: bool = False
@@ -436, -598, -674
-    sc = build_scenarios(wl.name_lookup, wl.similar_chunk_hit)
+    sc = build_scenarios(wl.similar_chunk_hit)
@@ -695,4 print_report
-    print(
-        "    GetItem FILE#<nazwa> na plik : "
-        + ("tak" if wl.name_lookup else "nie liczony (flaga --with-name-lookup)")
-    )
@@ -1379,5 argparse
-    ap.add_argument(
-        "--with-name-lookup",
-        action="store_true",
-        help="dolicz GetItem FILE#<nazwa> na plik (FileNameMatchPipeline)",
-    )
@@ -1429
-        name_lookup=args.with_name_lookup,
```

Uwaga: usunięcie linii z wydrukiem w `print_report` zmienia tekst `report_*.txt` o jedną linię. Raporty trzeba wygenerować ponownie (F7), ale liczby pozostają te same. Kryterium F (`python -I finops.py` daje te same liczby) jest spełnione.

`raport_finops.md:69`: zastąpić akapit zdaniem: „Rekord `FILE#<file_name>/META` jest odczytywany tylko przy podmianie (`retireReplaced`), aby usunąć rekord `CHUNK#/FULL#` zastępowanego pliku; liczy go scenariusz `replaced`.”

#### 1.4. Diffy Go (K1)

```diff
--- a/services/gateway/cmd/gateway/main.go
+++ b/services/gateway/cmd/gateway/main.go
@@ -104,7 +104,6 @@ func run(ctx context.Context) (err error) {
 	chain := dedup.NewDedupChain(
-		dedup.NewFileNameMatchPipeline(clients.Dynamo),
 		dedup.NewChunkPipeline(clients.Dynamo),
 		dedup.NewFullHashPipeline(clients.Dynamo),
 		dedup.NewSimilarityPipeline(dedupClient, clients.S3, *threshold),
 	)
--- a/services/gateway/internal/dedup/pipeline.go
+++ b/services/gateway/internal/dedup/pipeline.go
@@ -50,8 +50,6 @@ func stageName(stage DedupPipeline) string {
 	switch stage.(type) {
-	case *FileNameMatchPipeline:
-		return "file_name"
 	case *ChunkPipeline:
 		return "chunk"
--- a/services/gateway/internal/domain/image.go
+++ b/services/gateway/internal/domain/image.go
@@ -18,10 +18,8 @@ type ImageRecord struct {
 	FullHash         string        `json:"full_hash,omitempty"`
-	NameMatched      bool          `json:"-"`
 	ChunkMatched     bool          `json:"-"`
 	SoftDedup        bool          `json:"soft_dedup"`
 	ReplaceExisting  bool          `json:"replace_existing"`
-	ExistingS3Key    string        `json:"-"`
 	QualityScore     float32       `json:"quality_score,omitempty"`
--- a/services/gateway/internal/dedup/hash.go
+++ b/services/gateway/internal/dedup/hash.go
@@ -55,9 +55,6 @@ func (p *FullHashPipeline) Process(...)
 	img.SoftDedup = true
-	if s3Key != "" {
-		img.ExistingS3Key = s3Key
-	}
 	slog.Info("bit-identical duplicate; soft-dedup",
 		"file", img.FileName,
 		"existing_s3_key", s3Key,
```
Do tego `git rm services/gateway/internal/dedup/name.go`.

**Wariant K3 zamiast pkt 5: ujawnić klucz zachowanego obiektu (zalecany, jeśli autor zgodzi się na zmianę tekstu).**
- Zmiana: `ExistingS3Key string \`json:"existing_s3_key,omitempty"\``. Dodać pole `ExistingS3Key` do `analytics.ImageEvent` (`events.go:15-27`) i przepisać je w `eventFrom` (`events.go:106-123`).
- Klasyfikacja `outcome` się nie zmienia, bo opiera się na `ExistingImageKey`.
- Wymagane zmiany w tekście:
  - usunąć ograniczenie B (`3-architecture.tex:277`) i zdanie w `6-podsumowanie.tex:9` („Metadane JSON nie wskazują zachowanego obiektu dla duplikatów binarnych”);
  - w `4-ai-module.tex:511` usunąć „które nie zawiera klucza zachowanego obiektu”;
  - w `evalkit.py` (E4) użyć pola jako głównego źródła, a lokalne SHA-256 zostawić jako awaryjne.
- Spójność nazewnictwa: rekord CHUNK# przechowuje `S3Key = "payloads/<name>"` (`main.go:317, 419`) i atrybut `FileName` (`dynamo.go:143`). Lepiej, żeby `GetByChunkAndFull` zwracał gołą nazwę z `FileName`, tak jak `existing_image_key`.

#### 1.5. Zalecane uzupełnienie K2: sprzątanie indeksu przy nadpisaniu nazwy (bez dodatkowego odczytu)

Usunięty etap był jedynym miejscem, które „widziało” kolizję nazw między przebiegami, choć nic z nią nie robił. Kolizja ma realny skutek, którego tekst opisuje tylko częściowo (`3-architecture.tex:300` opisuje tylko `replaced` pod tą samą nazwą). Przebieg:
1. Plik `a.jpg` (treść A) zapisano w przebiegu 1.
2. W przebiegu 2 przychodzi `a.jpg` o treści B, niepodobnej do A.
3. AI zwraca `inserted` (`ON CONFLICT (image_key) DO UPDATE` nadpisuje wektor), a brama nadpisuje `payloads/a.jpg` i `FILE#a.jpg`.
4. Rekord `CHUNK#c(A)/FULL#h(A)` zostaje i wskazuje obiekt, w którym jest teraz B.
5. Późniejsza kopia binarna A dostaje `hash_duplicate`, więc **treść A ginie**.

Poprawka bez dodatkowego RRU: `PutItem` z `ReturnValues: ALL_OLD` zwraca poprzedni element w ramach kosztu zapisu.

```diff
--- a/services/gateway/internal/storage/dynamo.go
-	PutFileByName(ctx context.Context, fileName string, meta FileMeta) error
+	// PutFileByName stores the record and returns the overwritten one, if any.
+	PutFileByName(ctx context.Context, fileName string, meta FileMeta) (FileMeta, bool, error)
@@ func (d *DynamoStore) PutFileByName(...)
-	_, err := d.client.PutItem(ctx, &dynamodb.PutItemInput{
+	out, err := d.client.PutItem(ctx, &dynamodb.PutItemInput{
 		TableName: aws.String(d.table),
 		Item: map[string]types.AttributeValue{ ... },
+		ReturnValues: types.ReturnValueAllOld,
 	})
 	if err != nil {
-		return fmt.Errorf("dynamodb put file by name: %w", err)
+		return FileMeta{}, false, fmt.Errorf("dynamodb put file by name: %w", err)
 	}
-	return nil
+	if len(out.Attributes) == 0 {
+		return FileMeta{}, false, nil
+	}
+	return fileMetaFromItem(out.Attributes), true, nil
--- a/services/gateway/cmd/gateway/main.go (uploadImage, w. 406-416)
-	if err := clients.Dynamo.PutFileByName(ctx, img.FileName, storage.FileMeta{...}); err != nil {
+	prior, overwritten, err := clients.Dynamo.PutFileByName(ctx, img.FileName, storage.FileMeta{...})
+	if err != nil {
 		return fmt.Errorf("index file name: %w", err)
 	}
+	if overwritten && prior.ChunkHash != "" && prior.FullHash != "" &&
+		(prior.ChunkHash != img.ChunkHash || prior.FullHash != img.FullHash) {
+		if err := clients.Dynamo.DeleteChunkFull(ctx, prior.ChunkHash, prior.FullHash); err != nil {
+			return fmt.Errorf("delete overwritten chunk index: %w", err)
+		}
+	}
```
Skutki zmiany:
- K2 usuwa ograniczenie z `3-architecture.tex:300` (podmiana pod tą samą nazwą) i opisany wyżej przypadek `inserted`.
- Akapit `3:300` trzeba przepisać.
- FinOps: dodatkowy `DeleteItem` pojawia się tylko przy nadpisaniu nazwy (poza modelem); domyślne liczby się nie zmieniają.

---

### 2. Rozbieżności kod ↔ rozdziały 1–4 (tabela) + README

#### 2.1. Tabela rozbieżności

P1 = przed oddaniem obowiązkowo, P2 = powinno, P3 = kosmetyka.

| # | Twierdzenie w pracy (plik:linia) | Kod (plik:linia) | Rozbieżność | Poprawka | Pr. |
|---|---|---|---|---|---|
| 1 | Potok ma 3 etapy `ChunkPipeline` → `FullHashPipeline` → `SimilarityPipeline` (`3-architecture.tex:120`) | `cmd/gateway/main.go:104-109` (4 etapy, pierwszy `FileNameMatchPipeline`) | kod ma etap, którego tekst nie opisuje (dodatkowy `GetItem` na plik, etap `file_name` w `stages[]`) | **K1** (kod) | P1 |
| 2 | Wersje: AI Worker na `torch` 2.9.1 CPU (`3-architecture.tex:33`, `main.tex:212`); wektory w notatnikach liczone „tym samym kodem i tymi samymi wagami co w AI Workerze” (`5-experiments-finops.tex:11`) | `services/ai_worker/Dockerfile:16` (`torch==2.9.1+cpu`), `Dockerfile:18-27` (pozostałe zależności `>=`, bez blokady); `uv.lock:1292-1293` (`torch 2.14.1`), `uv.lock:951-952` (Pillow 12.3.0); `results/tune_threshold/run_meta.json` (`torch 2.14.1+cpu`) | progi i czasy z rozdz. 5 policzono w innym środowisku (torch, Pillow, OpenCV) niż AI Worker, który podejmuje decyzje w potoku; obraz Dockera nie używa `uv.lock` | **K5**: zbudować obraz z wersji z `uv.lock` (torch CPU 2.14.1) i potwierdzić eksperymentem **X4**; w tekście ujednolicić wersję. Jeśli autor nie zmienia kodu, dopisać w 5.1 zdanie o różnicy i wynik X4 | P1 |
| 3 | Streszczenie: „system uznał za duplikaty 97,8% par … przy 1,2% fałszywych alarmów” (`main.tex:66`, abstrakt `main.tex:78`) | `results/tune_threshold/crystal_metrics.json` (pomiar offline par, nie potoku) | to wynik modelu i progu na parach, nie „systemu”; FPR liczony parami nie oddaje ryzyka decyzji na najbliższym sąsiedzie (pkt 5.2, **X1**: 52% zdjęć ma zdjęcie innego produktu w odległości ≤ 0,60) | tekst: „model przy progu 0,60 …”; dopisać wynik X1 | P1 |
| 4 | Tabela statusów w README: `inserted` przy `nearest cosine distance > 0.10` (`README.md:110`) | `internal/constants/const.go:39` (`DefaultCosineThreshold = 0.60`); `2-tech-stack-overview.tex:220`, `3-architecture.tex:216` (0,60) | README jest nieaktualne | README: „`> --threshold` (domyślnie 0.60)” | P2 |
| 5 | FILE# „nie stanowi dodatkowego etapu detekcji” (`2-tech-stack-overview.tex:88`) | `dedup/name.go` + `main.go:105` | dziś jest etapem | K1 | P1 (z #1) |
| 6 | „W `Repository.resolve` otwierana jest transakcja” (`3-architecture.tex:294`) | `services/ai_worker/db.py:63-76` (`EmbeddingRepository.resolve`); `4-ai-module.tex:352, 369` używa poprawnej nazwy | niespójna nazwa | tekst: `EmbeddingRepository.resolve` | P3 |
| 7 | „Dla plików JPEG i MPO wywoływana jest metoda `Image.draft`” (`4-ai-module.tex:238`) | `quality/score.py:72` (wywołanie bezwarunkowe; dla innych formatów nie robi nic) | drobna nieścisłość | „metoda jest wywoływana zawsze, ale działa tylko dla JPEG i MPO” | P3 |
| 8 | „Obraz dekodowany jest raz” (`4-ai-module.tex:238`) | `quality/score.py:70`, `embeddings/sscd.py:73` oraz nagłówek w Go `main.go:356` | zdanie prawdziwe tylko w obrębie `QualityScorer`; AI Worker dekoduje obraz dwa razy | „W ocenie jakości obraz dekodowany jest raz” | P3 |
| 9 | Etykieta na R3: „po odebraniu całego strumienia, równolegle w 4 wątkach gRPC”, umieszczona nad dwoma blokami obok siebie (`fig/decyzja-ai.tex:116`, `114-115`) | `main.py:109-114` (najpierw ocena, potem wektor, kolejno w jednym żądaniu) | rysunek sugeruje, że ocena i wektor liczą się równolegle | etykieta: „kolejno dla jednego obrazu; do 4 żądań równolegle” | P3 |
| 10 | Ograniczenie B: „JSON nie wskazuje zachowanego obiektu” (`3-architecture.tex:277`, `6-podsumowanie.tex:9`) | `dedup/hash.go:58`, `domain/image.go:25` (klucz jest znany, `json:"-"`) | to ograniczenie wynika z jednego tagu, nie z architektury | decyzja: **K3** (ujawnić pole i usunąć ograniczenie z tekstu) albo zostawić | P2 |
| 11 | Podmiana pod tą samą nazwą zostawia stary `CHUNK#/FULL#` (`3-architecture.tex:300`) | `main.go:439-441` (wczesny powrót przy `ExistingImageKey == FileName`) | tekst poprawny, ale nie wspomina analogicznego przypadku `inserted` z kolizją nazw między przebiegami (pkt 1.5), który prowadzi do utraty treści | **K2** (kod) i przepisanie akapitu albo dopisanie przypadku `inserted` | P1 |
| 12 | Brak w tekście | `main.go:302-309` (klucz JSON = `img.ID` = nazwa pliku) | ponowne przesłanie pliku o tej samej nazwie, rozpoznanego jako `hash_duplicate` lub `duplicate_rejected` względem samego siebie, **nadpisuje** `metadata/<name>.json` zapisanego obiektu wartościami `soft_dedup=true` i `existing_image_key=<name>` | K9b: nie zapisywać JSON, gdy `SoftDedup` i wskazany klucz = własna nazwa; albo opisać w 3.4.3 | P2 |
| 13 | Przerwanie po aktualizacji PostgreSQL „może pozostawić rekord wektorowy bez obrazu” (`3-architecture.tex:298`) | `db.py:94-107` (gdy `neighbor.image_key == image_key`, `d≈0`, `Q` równe, wynik to `duplicate_rejected`) | tekst nie podaje skutku: **ponowna próba tego samego pliku jest odrzucana jako duplikat samego siebie, więc pliku nie da się już zapisać** (brak `CHUNK#`, bo zapis się nie udał) | **K4** (kod, idempotencja tego samego klucza) albo dopisać skutek w tekście | P1 |
| 14 | `C_1(f)` to fragment zwrócony przez `readFirstChunk` (`3-architecture.tex:133-135`) | `main.go:390-400, 430-437` (`readChunkForIndex`: stały prefiks 64 KiB, nie CDC) | gałąź uzupełniania `ChunkHash` w `uploadImage` liczy inną funkcję niż etap `chunk`. W normalnej ścieżce to martwy kod (etap zawsze ustawia `ChunkHash` albo kończy się błędem), ale po wywołaniu dałaby niespójny indeks | K12: wyeksportować `dedup.FirstChunkHash` i użyć go w obu miejscach albo usunąć gałąź | P3 |
| 15 | „plik krótszy niż 512 KiB stanowi cały pierwszy fragment, więc c = h” (`3-architecture.tex:144`) | `restic/chunker@v0.5.0/chunker.go:16-18, 336-391`; `results/bench_ai/summary.json` (`size_bytes`: mediana 147 526 B, maks. 831 696 B) | tekst poprawny, ale skutek dla badań nie jest powiedziany: na DISC2021 praktycznie każdy plik ma c = h, więc etap `chunk` jest de facto pełnym skrótem, a `full_hash` liczy ten sam SHA-256 drugi raz | dopisać w 5.3 przy W6 i W7 | P2 |
| 16 | Brak w tekście (szacunek oszczędności) | `constants/const.go:51` (`S3StandardUSDPerGBMonth = 0.023`, us-east-1), `analytics/collector.go:136`, domyślny region `const.go:4` (`eu-central-1`, 0,0245 USD w FinOps) | metryka `estimated_monthly_savings_usd` w `summary.json` używa stawki innego regionu niż reszta pracy | rozdz. 5 nie może jej cytować; w kodzie zmienić nazwę na `…_us_east_1` albo przeliczać według regionu (K15) | P3 |
| 17 | „`hf_hub_download` bez `revision`… notatniki zapisują SHA-256” (`4-ai-module.tex:59`) | `embeddings/sscd.py:64`; `Dockerfile:32` (pobranie przy budowie) | zgodne z kodem, ale obraz zbudowany później może mieć inne wagi niż te, których SHA-256 zapisano | **K6**: przypiąć `revision=<sha commita HF>` i sprawdzać SHA-256 `9f26bd4c…e6a6db56` przy ładowaniu, potem zaktualizować zdanie | P2 |
| 18 | Konfiguracja badań: AI Worker, PostgreSQL, LocalStack (`3-architecture.tex:33`); instrukcja uruchamia `localstack localstack-init postgres ai_worker` (`main.tex`, załącznik 1) | `infra/docker/docker-compose.yml:37-46` (redis), `:75-76` (`ai_worker depends_on redis: service_healthy`), `:87, 116` (`REDIS_ADDR`, nikt go nie czyta; worker czyta tylko `PG_DSN`, `LOG_*`, `AI_EVENTS_PATH`: `db.py:40`, `logger.py:49, 92`, `events.py:19`), `:95-119` (kontener `gateway`: CLI bez flag kończy się błędem; `EXPOSE 8080` w `services/gateway/Dockerfile` bez serwera) | polecenie z załącznika i tak uruchamia redis (przez `depends_on`); zbędne zmienne AWS w workerze | **K7**: usunąć `redis` i `gateway` oraz zależności i zmienne workera od AWS i Redis | P2 |
| 19 | Tabela przetwarzania: „Pillow, konwersja do RGB” (`4-ai-module.tex:92`); EXIF (`4-ai-module.tex:113`) | `embeddings/sscd.py:74`, `quality/score.py:72-73` | sprawdzone `pil_edge.py` (Pillow 12.3.0): przezroczyste piksele RGBA trafiają do RGB jako czarne `[0,0,0]`; **16-bitowy PNG po `convert("L")` w 99,6% saturuje do 255** (std 9,2 zamiast ok. 74), więc ostrość i kontrast są błędne, a wektor liczony jest z prawie białego obrazu | **K8** (alfa na białe tło, skalowanie 16-bit, opcjonalnie `ImageOps.exif_transpose`) albo dopisać ograniczenia pod tabelą | P2 |
| 20 | Brak deklarowanego limitu rozmiaru i pikseli (`3-architecture.tex:115`: rozmiar nie jest walidowany, zgodnie z kodem) | `main.py:48-57, 158-165`; `MAX_IMAGE_PIXELS = 89 478 485` (Pillow) | obraz między 89 a 179 Mpx tylko ostrzega i jest dekodowany w całości (ponad 0,5 GB na żądanie × 4 wątki); powyżej rzuca `DecompressionBombError`, a RPC kończy się kodem `UNKNOWN` | K8: limit pikseli w bramie (`cfg.Width*cfg.Height`, `main.go:356`) i mapowanie błędów PIL na `INVALID_ARGUMENT` | P2 |
| 21 | „cztery wątki gRPC … dzielą rdzenie” (`5-experiments-finops.tex:144`, `3-architecture.tex:290`) | `const/grpc.py:6`; brak `torch.set_num_threads` w `embeddings/sscd.py` i `main.py` | 4 żądania × domyślna liczba wątków intra-op torcha daje nadsubskrypcję; W9 może się „spłaszczyć” z tego powodu, a nie z powodu limitu gRPC | K11: ustawić `torch.set_num_threads(max(1, os.cpu_count() // GRPC_MAX_WORKERS))` (albo zmienną środowiskową) i zapisać w `run_meta` | P2 |
| 22 | Rekomendacja progu 0,57 i „FPR = 0 aż do 0,73” (`5-experiments-finops.tex:101`) | `results/tune_threshold/crystal_metrics.json` (`max_threshold_for_fpr`), `disc_metrics.json` (400 negatywów) | próg wybrany i oceniony na tych samych parach (in-sample); 0/400 nie pozwala rozróżnić FPR ≤ 0,1% (górna granica Wilsona to 0,95%) | **X2** (walidacja krzyżowa po grupach) albo jawnie „wartość dopasowana na tych samych danych” | P2 |
| 23 | Tabela 4.1 zawiera „DINO ViT-B/16” (`4-ai-module.tex:31`) | — | grep „ViT” z definicji ukończenia (instrukcja §12.1) da trafienie, choć jest to cytat z pracy SSCD | zostawić; odnotować wyjątek w raporcie | P3 |
| 24 | Plik `tex/3-code-listings.tex` (szablon: Hello world, Collatz, `lipsum`) | `main.tex:95-100` (nie jest włączany przez `\input`) | martwy plik szablonu; praca nie zawiera listingu własnego kodu poza `dedup.proto` | usunąć plik albo zastąpić 1–2 listingami (np. `applySemanticStatus`, `resolve`) | P3 |
| 25 | `pgvector` z obrazu `pgvector/pgvector:pg16` (`3-architecture.tex:33`), funkcje od wersji 0.8.0 (`4-ai-module.tex:223`) | `docker-compose.yml:49` | wersja rozszerzenia nie jest przypięta (tag `pg16` się przesuwa) | przypiąć tag (np. `0.8.x-pg16`) i zapisywać `extversion` w `run_meta` (notatnik ją drukuje w `check_stack`) | P3 |
| 26 | `retire` w zdarzeniach (instrukcja §2.2, W7) | `main.go:333-340` | gdy `HeadObject` się nie powiedzie (`DeletedBytes = 0`), stare obiekty są usuwane, ale etap `retire` nie trafia do `stages[]`; W7 i `retire_bytes` zaniżają wynik | K12: zawsze dopisywać etap `retire`, gdy `retireReplaced` coś usunął | P3 |

#### 2.2. Twierdzenia sprawdzone i zgodne z kodem (bez działań)

| Twierdzenie (plik:linia) | Kod |
|---|---|
| CDC: `restic/chunker v0.5.0`, okno 64 B, maska 20 bitów, wielomian `0x3DA3358B4DC173` stopnia 53, progi 512 KiB / 8 MiB, ścieżka zastępcza 64 KiB (`3:129-135`) | `go.mod:13`; `chunker.go:13, 16-18, 70`; `const.go:27-28`; `chunk.go:59-89` |
| `Query CHUNK#` z `Limit = 1`, bez `FilterExpression` i `ConsistentRead`; potem `GetItem CHUNK#/FULL#` (`3:146, 161, 186`; `2:90`) | `dynamo.go:97-134`; `hash.go:24-64` |
| Strumień 2 MiB, metadane tylko w 1. wiadomości, `io.EOF` przy `Send` prowadzi do `CloseAndRecv` (`3:193-211`, równanie `eq:message-count`) | `grpcclient/dedup.go:75-118`, `const.go:26` |
| Limit wiadomości 8 MiB po stronie workera, spool 20 MiB (`3:207-209`) | `const/grpc.py:7, 9`; `main.py:39-42, 172-175` |
| Brak TLS i terminu RPC (`3:113`) | `grpcclient/dedup.go:35, 45` |
| `INVALID_ARGUMENT` przy braku klucza lub danych (`3:115`) | `main.py:158-165` |
| Błąd dekodowania nagłówka lub pusty plik kończy przetwarzanie przed CDC (`3:120`) | `main.go:344-359` |
| Kolizje nazw w jednym zbiorze (`3:66`) | `main.go:250-275` |
| `errgroup` + `SetLimit`, zadanie zwraca `nil`, domyślnie 10 zadań (`3:286-288`) | `main.go:222-247`, `const.go:38` |
| Kolejność zapisu: JSON → payload → `FILE#` → `CHUNK#` → retire; `HeadObject` przy `replaced` przed JSON (`3:237-246`, R4) | `main.go:302-342, 372-428, 439-466`; `similarity.go:56-83` |
| `deleted_bytes` (`3:257-271`, równanie `eq:deleted-bytes`) | `similarity.go:62-83` |
| Blokada doradcza 74821001, `FOR UPDATE`, transakcja psycopg (`3:294-296`; `4:373`) | `const/pg.py:13`; `db.py:85-114`; `sql.py:133-143, 180-185` |
| Mapowanie statusów na decyzje (`3:220-233`, `tab:ai-status-mapping`) | `similarity.go:86-103` |
| SSCD: TorchScript z HF, CPU, `eval()`, singleton z blokadą, wczytanie przed startem (`4:59-61`) | `sscd.py:46-68, 106-111`; `main.py:215-220` |
| Krótszy bok 288 px, interpolacja dwuliniowa, bez kadrowania, średnia i odchylenie ImageNet, NCHW, ponowna normalizacja L2 z eps 1e-12 (`4:63-115`) | `const/sscd.py:7-11`; `sscd.py:53-103` |
| 8 miejsc po przecinku w literale wektora (`4:184`) | `db.py:167-173` |
| HNSW bez parametrów, więc wartości domyślne (`4:190`) | `sql.py:221-234` |
| InfoGain: 3840·2160, laplasjan 600 na 512 px, std 80, wagi 0,5/0,3/0,2 (`4:251-314`) | `const/quality.py:5-11`; `score.py:37-105` |
| `inserted` gdy brak sąsiada lub d' > t; remis oznacza odrzucenie; pusta tabela daje 1,0 (`4:352-364`) | `db.py:94-114`; `const/pg.py:12` |
| `ON CONFLICT … DO UPDATE` i `UPDATE … SET image_key` przy `UNIQUE` (`4:406`) | `sql.py:146-177, 196-218` (zgodne z kodem, ale **nieprzetestowane**, pkt 3) |
| Wektory nie wracają do bramy; zdarzenia `score_ms`, `embed_ms`, `resolve_ms` (`3:52`, `4:352`) | `main.py:109-155` |

#### 2.3. README

- `README.md:99-104`: po K1 podać 3 etapy.
- `README.md:110`: próg 0.10 jest nieaktualny (patrz tabela, #4).
- `README.md:114`: zdanie „overwrites the S3 key when `ReplaceExisting`” nie jest ścisłe. Nowy plik trafia pod własny klucz, a stary obiekt jest usuwany przez `retireReplaced`, jeśli ma inny klucz. Poprawić.

---

### 3. Wyniki testów i luki w testach

#### 3.1. Wyniki (28.11.2026, maszyna autora, bez Dockera)

| Polecenie | Wynik |
|---|---|
| `cd services/gateway && go test ./...` | **OK**; testy ma tylko `internal/analytics` (4 testy: `TestRecordClassification`, `TestRecordConcurrent`, `TestReplacementRemovalDoesNotInflateUploadPercent`, `TestEventWriterAppendsImageAndSummary`); pozostałe 8 pakietów: `[no test files]` |
| `go vet ./...` | **OK** (brak uwag) |
| `go test -cover ./...` | `analytics` 64,6%; dla pakietów bez testów `go: no such tool "covdata"` (brak narzędzia w lokalnym toolchainie; nie jest to błąd kodu, pokrycie wynosi 0%) |
| `cd services/ai_worker && uv run python -m pytest` | **131 passed** (1,7 s): `test_db` 15, `test_logger` 26, `test_quality_score` 16, `test_server` 11, `test_spooled_image` 15, `test_sql` 13, `test_sscd` 12 |
| `uv run ruff check .` / `ruff format --check .` | **All checks passed** / 28 plików sformatowanych |
| `uv run python -m mypy .` | **Success: no issues found in 26 source files** |
| `uv run --with-requirements ../../scripts/requirements-tune.txt python -m pytest ../../scripts/tests ../../scripts/finops` | **57 passed** (9,6 s): `test_evalkit` 27 funkcji (część parametryzowana), `test_finops` 11 |

#### 3.2. Luki

1. **Go, pakiet `dedup`: 0 testów.** Łańcuch, etapy CDC i skrótów oraz mapowanie statusów, czyli istota rozdz. 3, nie mają testów.
2. **Go, `cmd/gateway`: 0 testów.** Dotyczy `processImage`, `uploadImage`, `retireReplaced`, `splitBasenameCollisions` i `readChunkForIndex`.
3. **Go, `grpcclient` i `storage`: 0 testów.** Podział strumienia na wiadomości (równanie `eq:message-count`) nie jest sprawdzany.
4. **Worker: brak testu samej usługi `ImageDedupService.ProcessImageStream`.** `test_server.py` testuje tylko cykl życia serwera. Brak testów `events.py`, obrazów RGBA, 16-bit, EXIF, CMYK, uciętego JPEG i bomby dekompresyjnej.
5. **Brak testów integracyjnych z PostgreSQL.** `test_db.py` używa atrap kursora. Twierdzenie `4-ai-module.tex:406` (naruszenie `UNIQUE` przy `replaced`, wycofanie transakcji) oraz faktyczne użycie HNSW nie są sprawdzone.
6. **`tests/e2e/.gitkeep` i `tests/integration/.gitkeep` są puste.** Brak CI (`WUT-Thesis/.github/workflows/main.yml` pochodzi z szablonu LaTeX i nie dotyczy kodu).
7. Refaktoryzacja potrzebna do testów: `SimilarityPipeline` zależy od konkretnego `*grpcclient.DedupClient` (`similarity.go:17, 22`). Wystarczy interfejs `type ImageDeduper interface { ProcessImage(ctx, key string, size int64, t float32, r io.Reader) (grpcclient.DedupResult, error) }`. `storage.DynamoClient` i `S3Client` są już interfejsami (`dynamo.go:26-34`, `s3.go:16-22`), więc atrapy są proste.

#### 3.3. Proponowane testy (K13)

**Go, `internal/dedup/pipeline_test.go`** (atrapy `fakeDynamo`, `fakeS3`, `fakeDeduper`):
- `TestChainRunsStagesInOrderAndStopsOnFirstDecision`
- `TestChainRecordsStageNamesChunkFullHashSimilarity` (po K1: brak `file_name`)
- `TestChainAppendsTimingWithErrorAndStops`
- `TestChainReturnsAcceptFullWhenAllContinue`

**Go, `internal/dedup/chunk_test.go`:**
- `TestChunkHashEqualsFullHashBelowMinSize` (plik < 512 KiB, więc `ChunkHash == sha256(file)`, `3:144`)
- `TestChunkBoundaryWithinMinMaxForLargeFile` (losowe 3 MiB z ziarnem: 512 KiB ≤ |C1| ≤ 8 MiB)
- `TestChunkHashStableUnderAppendAfterFirstChunk` (dopisanie bajtów na końcu pliku > 1 MiB nie zmienia `c`)
- `TestChunkEmptyFileReturnsError`
- `TestChunkSetsChunkMatchedFromQuery`

**Go, `internal/dedup/hash_test.go`:**
- `TestFullHashSkippedWithoutChunkMatch` (brak wywołania `GetByChunkAndFull`)
- `TestFullHashHitReturnsSoftDedup`
- `TestFullHashMissContinuesAndKeepsHash`

**Go, `internal/dedup/similarity_test.go`:**
- `TestApplySemanticStatusTable` (3 statusy i nieznany)
- `TestReplacedWithoutExistingKeyFails`
- `TestDeletedBytesSameKeyUsesPositiveDifference`
- `TestDeletedBytesOtherKeyUsesIncumbentSize`
- `TestDeletedBytesZeroWhenHeadFails` (równanie `eq:deleted-bytes`)
- `TestThresholdIsForwardedAsFloat32`

**Go, `cmd/gateway/main_test.go`:**
- `TestSplitBasenameCollisionsKeepsFirst`
- `TestProcessImageSoftDedupWritesOnlyMetadata`
- `TestUploadImageComputesMissingFullHash`
- `TestUploadImageIndexesChunkWithSameFunctionAsPipeline` (po K12)
- `TestRetireReplacedSkipsSameKey`
- `TestRetireReplacedDeletesPayloadMetadataFileAndChunkRecords`
- `TestRetireReplacedWithoutFileRecordKeepsChunkIndex` (dokumentuje zachowanie)
- `TestOverwrittenNameDeletesStaleChunkRecord` (K2)

**Go, `internal/grpcclient/dedup_test.go`** (serwer `bufconn`):
- `TestSendChunksPutsMetadataOnlyInFirstMessage`
- `TestSendChunksSplits5MiBIntoThreeMessages`
- `TestSendChunksEmptyBodyFails`
- `TestEarlyEOFStillReceivesResponse`

**Python, `services/ai_worker/tests/test_service.py`** (serwer gRPC w procesie z atrapami):
- `test_stream_returns_status_distance_and_quality`
- `test_stream_appends_ai_event_when_path_set`
- `test_missing_key_aborts_invalid_argument`
- `test_empty_stream_aborts_invalid_argument`
- `test_threshold_from_first_chunk_reaches_repository`

**Python, `test_quality_score.py` i `test_sscd.py`:**
- `test_rgba_png_transparent_area_is_white` (po K8; dziś pada na czarnym tle)
- `test_16bit_png_contrast_not_saturated` (dziś daje std 9,2)
- `test_exif_orientation_is_ignored` (dokumentuje `4:113`)
- `test_decompression_bomb_is_rejected_cleanly`
- `test_truncated_jpeg_raises_value_error`

**Python, `test_events.py`:**
- `test_append_event_disabled_without_env`
- `test_append_event_writes_one_json_line_per_call`
- `test_append_event_survives_unwritable_path`

**Integracja (`tests/integration`, marker `@pytest.mark.docker`, PostgreSQL z compose):**
- `test_resolve_insert_reject_replace_on_real_pgvector`
- `test_replace_into_existing_name_violates_unique_and_rolls_back` (`4:406`)
- `test_nearest_query_uses_hnsw_index_explain`
- `test_concurrent_resolves_are_serialised_by_advisory_lock`

**E2E (`tests/e2e/test_pipeline.py`, compose + `go run`):** 6 obrazów testowych (oryginał, kopia bajtowa, rekompresja JPEG q=60, wersja 2× większa i ostrzejsza, obraz niepowiązany, ta sama nazwa z inną treścią). Asercje dotyczą `outcome` w `events.jsonl` oraz stanu S3, DynamoDB i PostgreSQL po przebiegu. Do tego wstrzyknięcie błędu: zatrzymanie LocalStack po odpowiedzi AI (scenariusz z tabeli #13).

**CI (K14):** GitHub Actions dla `go test`/`go vet`, `pytest`/`ruff`/`mypy` workera i `scripts/tests` + `test_finops`. Testy integracyjne i e2e uruchamiane ręcznie (`workflow_dispatch`).

---

### 4. Backlog inżynierski (reprodukowalność, przypadki brzegowe, spójność)

#### 4.1. Reprodukowalność

| ID | Problem (plik:linia) | Zmiana | Pr. |
|---|---|---|---|
| K5 | `services/ai_worker/Dockerfile:16-27` instaluje `torch==2.9.1+cpu` i resztę z `>=`, z pominięciem `uv.lock`; host i notatniki mają `torch 2.14.1`, Pillow 12.3.0, OpenCV 5.0.0.93, NumPy 2.5.3 (`uv.lock:1292, 951, 914, 689`) | wersje w Dockerfile zgodne z `uv.lock` (torch CPU z indeksu `download.pytorch.org/whl/cpu`; `uv.lock` nie ma źródła CPU, więc `uv sync` na Linuksie pobrałby kółka CUDA o rozmiarze kilku GB; dodać `[tool.uv.sources] torch = { index = "pytorch-cpu" }` albo przypiąć ręcznie). Potem eksperyment X4 | P1 |
| K6 | `embeddings/sscd.py:64` bez `revision`; `Dockerfile:32` pobiera wagi przy budowie | `hf_hub_download(..., revision="<sha>")`, kontrola SHA-256 (`9f26bd4c…`) przy `load()` i zapis do logu | P2 |
| K7 | obrazy z ruchomym tagiem: `python:3.12-slim` (`Dockerfile:1`), `pgvector/pgvector:pg16` (`docker-compose.yml:49`), `redis:7-alpine` (`:37`), `golang:1.26-alpine` i `alpine:3.20` (`services/gateway/Dockerfile:1, 10`); `localstack:3.7` przypina tylko wersję minor | przypiąć wersje patch lub digest; usunąć `redis`, `gateway`, `REDIS_ADDR` i zmienne AWS w workerze (`docker-compose.yml:37-46, 75-76, 80-87, 95-119`) | P2 |
| K14 | `scripts/requirements-tune.txt` ma same `>=` | `uv pip compile` do pliku `requirements-tune.lock` albo przypięcie wersji z `run_meta.json` | P3 |
| — | `go.sum` jest, `uv.lock` jest | OK | — |
| — | `run_meta.json` (tune_threshold, bench_ai) zapisuje CPU, RAM, OS, Pythona, biblioteki, SHA-256 wag | brakuje: zasobów maszyny wirtualnej Docker Desktop (CPU i RAM VM), wersji torcha w kontenerze (notatnik eval_meta ma ją zapisywać, ale dotąd nie był uruchomiony), `pgvector extversion`, liczby wątków torcha w workerze. `bench_ai/run_meta.json` ma `dirty_files` (przebieg na brudnym drzewie): przy kolejnym przebiegu wykonać commit przed pomiarem | P2 |
| K12 | martwy kod: `const/embeddings.py` (kopia `const/sscd.py`), `const/logging.py` (kopia `const/log.py`), nieimportowane (`grep from const`); `main.go:390-400, 430-437` | usunąć lub ujednolicić | P3 |

#### 4.2. Przypadki brzegowe

| Przypadek | Zachowanie dziś (plik:linia) | Ocena / zmiana |
|---|---|---|
| Pusty plik / nie-obraz z rozszerzeniem `.jpg` | `image.DecodeConfig` zwraca błąd → `failed` (`main.go:356-359`) | OK, zgodne z `3:120` |
| Tryb `--list` z plikiem GIF lub WebP | brak filtra rozszerzeń w `--list`/`--image` (`main.go:137-178`), ale `DecodeConfig` zna tylko JPEG i PNG (`main.go:12-13`), więc `failed` | OK, zgodne z tabelą `4:92-95` |
| Nagłówek poprawny, ciało ucięte | Go przepuszcza; PIL rzuca `OSError` w `convert` (`sscd.py:74`/`score.py:73`), co daje RPC `UNKNOWN` i `failed` | K8: mapować na `INVALID_ARGUMENT` z komunikatem |
| Bardzo duży obraz / bomba dekompresyjna | od 89,5 Mpx ostrzeżenie i pełne dekodowanie, od 179 Mpx `DecompressionBombError`; brak limitu w bramie (`main.go:356`) i w spoolu (`main.py:48-57`) | K8: limit pikseli w Go (np. 50 Mpx), jawne `Image.MAX_IMAGE_PIXELS`, limit `received_bytes` i kontrola `declared_size == received_bytes` |
| PNG z kanałem alfa | przezroczyste piksele stają się czarne (sprawdzone) | K8: kompozycja na białym tle przed `convert("RGB"/"L")`, albo zdanie w 4.1.3 |
| PNG 16-bit | `convert("L")` saturuje (99,6% pikseli = 255; sprawdzone) | K8: `np.asarray(img, dtype=np.uint16) >> 8`, potem `Image.fromarray(..., "L")`; test |
| Orientacja EXIF | ignorowana w Go (`DecodeConfig`) i w Pythonie | zgodne z `4:113`; opcjonalnie `ImageOps.exif_transpose` (wtedy zmienić tekst) |
| CMYK JPEG | `convert("RGB")` działa | OK |
| Ta sama nazwa w jednym przebiegu | druga i kolejne zgłaszane jako `failed` (`main.go:250-275`) | OK, zgodne z `3:66` |
| Ta sama nazwa w dwóch przebiegach, inna treść | nadpisanie payload i FILE#; stary `CHUNK#` zostaje, przyszłe kopie binarne starej treści dają `hash_duplicate` i treść ginie | **K2** (pkt 1.5) |
| Ponowne przesłanie tej samej nazwy z tą samą treścią | `hash_duplicate`, ale nadpisuje `metadata/<name>.json` zapisanego obiektu (`main.go:302-309`) | K9b: pominąć zapis JSON, gdy `SoftDedup` i wskazany obiekt to ten sam klucz |
| Dwa równoległe procesy CLI z tą samą nazwą | brak ochrony; ostatni zapis S3 wygrywa, a `UNIQUE` w PG może dać błąd RPC | udokumentować (jeden proces bramy na zasobnik) albo zapis warunkowy `PutItem FILE#` z `attribute_not_exists` |
| Kopie binarne w jednej partii przy `--workers > 1` | obie mijają `CHUNK#` (zapis po uploadzie), druga kończy jako `semantic_duplicate` z d ≈ 0 | znane (E6); tryb A to omija. Opisać w 5.3 przy W6 |
| Rekord `FILE#` zastępowanego pliku nie istnieje | `retireReplaced` usuwa payload, JSON i FILE#, ale nie `CHUNK#` (`main.go:443-459`), więc indeks wskazuje usunięty obiekt | opcjonalnie: przy `found == false` zrobić `Query` po `FileName` (wymaga GSI) albo zapisać `chunk_hash`/`full_hash` w wierszu PG; obecnie tylko udokumentować |

#### 4.3. Spójność między S3, DynamoDB i PostgreSQL

1. **Awaria S3 lub DynamoDB po zatwierdzeniu w PG (status `inserted`).** Wektor jest w PG, obrazu nie ma, `CHUNK#` też nie ma. Ponowne przesłanie tego samego pliku trafia do AI, a najbliższy sąsiad to on sam (ten sam `image_key`, d ≈ 0, `Q_n = Q_o`). Wynik to `duplicate_rejected` (`db.py:101-107`), więc **pliku nie da się już zapisać** (cicha utrata).
   - **K4 (P1):** w `resolve` przed porównaniem jakości dodać:
     ```python
     if neighbor is not None and neighbor.image_key == image_key:
         self._insert(cur, image_key, vector, quality_score)   # ponowienie / nadpisanie tej samej nazwy
         return DedupOutcome(STATUS_INSERTED, neighbor.distance, "")
     ```
     To nadpisanie tej samej nazwy jest spójne z istniejącą semantyką `ON CONFLICT` (`4:406`). Wymaga dopisania przypadku do `eq:ai-decision` (`4:354-362`) i R3 albo, zamiast zmiany kodu, opisania skutku w `3:298`.
   - Wariant w bramie: przy `duplicate_rejected` z `existing_image_key == FileName` wykonać `HeadObject` i przy braku obiektu zrobić upload.
2. **Awaria po `replaced`.** PG wskazuje nową nazwę, nowego obiektu nie ma, a stary obiekt nie został wycofany. Kolejne podobne obrazy są odrzucane względem nieistniejącego obiektu. Docelowo potrzebny jest protokół dwufazowy:
   - kolumna `state` w `image_embeddings`;
   - `resolve` zapisuje `pending`;
   - nowe RPC `Confirm(image_key)` po zapisach S3 i DynamoDB;
   - sprzątanie wierszy `pending` starszych niż N minut.

   To kierunek rozwoju do Podsumowania (L1.4), nie zmiana przed oddaniem.
3. **Kolejność JSON → payload (ograniczenie A, `3:276`).** K9a (opcjonalnie): dla ścieżki zapisu przenieść `UploadMetadata` (`main.go:302-309`) za `uploadImage` + `retireReplaced`. JSON miałby wtedy `full_hash` i nie zostawałby po nieudanym uploadzie. Wymaga zmiany R4 i `3:240-241, 276`.
4. **Zapisy DynamoDB bez warunków.** Proponowane `PutItem CHUNK#` z `ConditionExpression: attribute_not_exists(PK)`: nie nadpisuje istniejącego wskazania przy wyścigu dwóch kopii.

#### 4.4. Obsługa błędów i logowanie

- Brama:
  - brak terminu RPC i `WaitForReady` (`grpcclient/dedup.go:35, 45`); gdy worker się restartuje, cała partia kończy się `failed`;
  - K10: `context.WithTimeout` na plik (np. 120 s) i `grpc.WaitForReady(true)`;
  - SDK AWS ma domyślny retryer (3 próby), więc S3 i DynamoDB są w porządku.
- Worker:
  - wyjątki z `resolve` i PIL dają kod `UNKNOWN`;
  - K8/K10: mapowanie błędów dekodowania na `INVALID_ARGUMENT`, a `psycopg.OperationalError` na `UNAVAILABLE`;
  - nowe połączenie psycopg na każde żądanie (`db.py:85`); przy 4 wątkach to akceptowalne, opcjonalnie `psycopg_pool`.
- Logi:
  - korelacja odbywa się po `image_key` po obu stronach (OK);
  - worker loguje 3 linie INFO na obraz (`main.py:102-136`);
  - brama loguje na DEBUG do `saved.log` (`logging/logger.go:40`); katalog przebiegu ma rozdzielczość sekundy (`const.go:41`), co `evalrun.run_gateway` obchodzi czekaniem.
- `analytics.Collector.Record` zapisuje zdarzenie i migawkę poza muteksem (`collector.go:102-107`). `summary.json` może więc chwilowo nie odpowiadać ostatniemu zdarzeniu. `metrics.yaml` na końcu jest poprawny. Niski priorytet.

---

### 5. Ocena eksperymentów i wykresów

#### 5.1. Wykresy, każdy osobno

Wspólne:
- wszystkie wykresy mają polskie opisy osi, przecinek dziesiętny, czcionkę 9 pt (`evalplots.py:60-65`), szerokość `TEXT_WIDTH_IN`, brak tytułu w obrazie (podtytuły paneli są dopuszczalne);
- każdy ma `\label`, podpis ze źródłem i `\ref` w tekście (sprawdzone: `5:40, 68, 118, 197, 206`, `4:341`).

| Rysunek | Typ wykresu a dane | Osie i jednostki | Czytelność | Czy wnosi coś ponad tabelę | Uwagi / poprawka |
|---|---|---|---|---|---|
| **W1** `w1-rozklad-odleglosci` | histogram schodkowy, gęstość osobno dla klas: trafny | „odległość kosinusowa d_cos” (wielkość bezwymiarowa, OK); „gęstość” | dobra w lewym panelu. W prawym (DISC) pik negatywów (gęstość 20) spłaszcza pozytywy do poziomu 0–2, przez co ich rozkład jest nieczytelny | tak (kształt, ogon negatywów do 0,106) | **G1:** w panelu DISC oś Y logarytmiczna albo dystrybuanta empiryczna (ECDF); można dodać pionową linię 0,57 (rekomendacja z tekstu) |
| **W2** `w2-roc` | ROC z osią FPR w skali log: trafny dla Near Duplicate | „FPR (skala logarytmiczna)”, „TPR” | panel DISC: FPR = 0 dla t ≤ 0,73, a na osi log punktów 0 nie ma. Punkty t = 0,10…0,60 są „przyklejone” do lewej krawędzi, etykiety t = 0,25 i t = 0,10 nachodzą na siebie, a pionowy odcinek przy FPR = 1 jest mylący | panel Near Duplicate tak; panel DISC praktycznie nie (400 negatywów, cała informacja jest w tabeli `tab:progi-metryki`) | **G2:** panel DISC z liniową osią FPR i adnotacją „FPR = 0/400 dla t ≤ 0,73” albo bez panelu DISC; dopisać „TPR (czułość)” |
| **W3** `w3-tpr-fpr` | TPR(t) i FPR(t) z pasmami Wilsona: trafny, najlepszy do wyboru progu | „próg t (maksymalna d_cos)”, „odsetek par uznanych za duplikat” | legenda w obu panelach zasłania krzywe w przedziale 0,8–1,2; pasma dla Near Duplicate niewidoczne (n duże, to poprawne) | częściowo dubluje W2; można pozostawić W3, a W2 ograniczyć do panelu Near Duplicate | **G3:** legenda poza obszarem danych (pod wykresem); pasma Wilsona po X2 liczyć metodą bootstrap po grupach (pkt 5.2) |
| **W8** `w8-czas-ai-host` | pudełka (log) i wykres punktowy log–log: trafne | „czas na obraz [ms]”; oś X „liczba pikseli oryginału” **bez jednostki** | dobra; pionowe „słupki” punktów to typowe rozdzielczości DISC | tak (zależność od pikseli, ρ) | **G4:** „liczba pikseli oryginału [px]”; w podpisie podać, że wąsy to 1,5·IQR (domyślne `boxplot`), oraz że pomiar wykonano na hoście z torch 2.14.1 i 6 wątkami, czyli nie w kontenerze (pkt 2.1, #2) |
| **W11** `w11-wynik-skumulowany` | linie skumulowanego wyniku w czasie: trafne | „miesiąc”, „skumulowany wynik netto [USD]” | trzy warianty bez opłaty stałej nakładają się na siebie; punkty zwrotu (0,12 / 0,65 / 1,12 mies.) zlewają się przy 0 na osi 0–25 mies. | słabo: kluczowe liczby i tak są w `tab:finops-zwrot` | **G5:** wstawka (inset) 0–2 mies. albo oś X w dniach do 60 dni; ewentualnie zastąpić W11 samą tabelą. Po F2 drugi zestaw (zmierzone X/Y/Z) |
| **W12** `w12-wolumen-progowy` | V(R) z osią log: trafny | „łączny udział duplikatów R = X + Y + Z”, „wolumen progowy V [GB]” | etykieta „R scenariusza = 0,5” nachodzi na kropkowaną krzywą; legenda miesza krzywe i pionowe linie | tak | **G6:** przesunąć etykietę; **brak punktu dla zmierzonego R** wymaganego przez specyfikację W12 (będzie po F2, pkt 6) |
| **infogain-obszar** (`fig:infogain-obszar`) | obszar wygranej z nierówności: trafny, poglądowy | oś X `q^n_res nowej wersji (przy q^o_res = 1)`, oś Y wyrażenie (wielkości bezwymiarowe, OK) | dobra; linia odnośnika przecina obszar | tak (wizualizuje `eq:quality-tradeoff`) | drobne: odnośnik krótszy |

#### 5.2. Metodologia

- **Punkt odniesienia (baseline).**
  - W FinOps baseline jest jawny („bez bramy”, `tab:finops-wywolania`), to dobrze.
  - **Brakuje baseline'u jakości detekcji.** Teza z 2.4.4 („skróty percepcyjne nie wystarczają”, Zauner) nie została zmierzona na danych pracy. **X3:** pHash i dHash (`imagehash`) na tych samych parach Near Duplicate i DISC, przez ten sam `evalkit` (TPR/FPR, ROC). Kilkanaście minut na CPU, bez Dockera.
  - **Brakuje baseline'u przepustowości.** **X5:** `boto3.put_object` tych samych 1600 plików do LocalStack (zapis bez bramy) jako odniesienie dla W9.
- **Środowisko.** `run_meta.json` ma CPU (Ryzen 5 4600H, 12 wątków), RAM (17,0 GB), OS, Pythona, biblioteki i SHA-256 wag, to dobrze. Brakuje zasobów VM Docker Desktop oraz wersji torcha i wątków w kontenerze (ważne dla W9). Pomiar `bench_ai` jest z hosta, a nie z workera (#2).
- **Powtórzenia.**
  - `tune_threshold` jest deterministyczny, powtórzenia nie są potrzebne.
  - `bench_ai` to jeden przebieg 1395 obrazów z 5 rozgrzewkami. Rozkład jest pokazany, ale brak powtórzeń między przebiegami (np. 3 × i rozrzut median).
  - Tryb B planuje 3 powtórzenia, to dobrze.
- **Rozrzut.**
  - Percentyle p10, p90, p95 i przedziały Wilsona są, to dobrze.
  - **Wilson na parach zakłada niezależność par, a pary nie są niezależne.** 2113 pozytywów i 101 627 negatywów pochodzi z 456 zdjęć w 64 grupach (każde zdjęcie występuje w ok. 450 parach). Przedziały w `tab:progi-metryki` (np. FPR 1,234% [1,168; 1,304]) są więc zbyt wąskie.
  - **X2:** bootstrap po grupach (losowanie 64 grup ze zwracaniem, 2000 replik) dla TPR/FPR w progach.
- **Wyciek danych.**
  - Rekomendacja progu 0,57 (FPR ≤ 1%) i 0,32 (≤ 0,1%) jest wyznaczona i oceniona na tych samych parach Near Duplicate, czyli in-sample.
  - **X2:** walidacja krzyżowa po grupach (`GroupKFold`, 5 foldów: próg dobierany na 4 foldach, FPR i TPR raportowane na piątym).
  - DISC: próg 0,60 nie był strojony na DISC, więc dziś wycieku nie ma. Jeśli w 5.2 pojawi się „próg dla DISC” (np. 0,73), trzeba go ocenić na innej próbie. Uwaga: próby z ziaren 11 i 13 losują po 200 z tej samej puli 529 zapytań, więc nakładają się w ok. 38%; jako próbę testową użyć zapytań spoza próby z ziarnem 7.
- **Metryka przy niezbalansowanych danych i FPR na poziomie systemu. To najważniejsza uwaga merytoryczna.**
  - FPR liczony na parach (1,2% przy 0,60) nie opisuje decyzji bramy. Brama porównuje obraz z **najbliższym** zapisanym reprezentantem, więc istotne jest, czy jakikolwiek obraz innej grupy leży w progu.
  - Skrypt `nn_fpr.py` policzył to z `results/tune_threshold/crystal_pairs.csv`:

    | t | zdjęcia, dla których istnieje zdjęcie innej grupy w odl. ≤ t | najbliższy sąsiad ogółem z innej grupy i ≤ t |
    |---|---|---|
    | 0,10 | 0/456 = 0,0% | 0,0% |
    | 0,15 | 9/456 = 2,0% | 1,5% |
    | 0,20 | 18/456 = 3,9% | 2,4% |
    | 0,25 | 25/456 = 5,5% | 2,4% |
    | 0,32 | 46/456 = 10,1% | 2,6% |
    | 0,40 | 67/456 = 14,7% | 2,6% |
    | 0,57 | 211/456 = 46,3% | 2,6% |
    | 0,60 | **239/456 = 52,4%** | 2,6% |

  - Interpretacja: pierwsze zdjęcie nowego produktu (jego grupy jeszcze nie ma w magazynie), przesłane po zapisaniu katalogu 455 zdjęć, przy progu 0,60 zostałoby w ok. 52% przypadków dopasowane do innego produktu. Skutek to `duplicate_rejected` albo `replaced`, czyli utrata obrazu. Rekomendowane 0,57 daje 46%, a dopiero ok. 0,15 schodzi do ok. 2%. Wartość rośnie z rozmiarem katalogu.
  - **X1 (bez Dockera, ok. 1 h pracy):**
    - dodać tę metrykę do `evalkit`, czyli „odsetek obrazów z sąsiadem innej grupy w progu”, z bootstrapem po grupach;
    - dodać tabelę do 5.2;
    - przeformułować rekomendację dla zdjęć produktów i zdanie w streszczeniu („1,2% fałszywych alarmów” dotyczy par, nie decyzji);
    - na DISC negatywy są już „najbliższa referencja w próbie”, czyli metryka na poziomie najbliższego sąsiada, i to jest dobrze zrobione;
    - dla pełnego obrazu można dodać PR przy realistycznej częstości duplikatów (W4, opcjonalnie).
- **Siła „trudnych negatywów” DISC.** Najbliższa niewłaściwa referencja jest wybierana z 1000 referencji próby (`disc_metrics.json`: negatywy 0,739–0,881). Przy pełnym zbiorze 1 mln referencji najbliższa byłaby znacznie bliżej. Ograniczenie jest wymienione w `4:565-567`, ale w 5.2 zdanie „Nawet najbliższa niewłaściwa referencja leży dalej niż domyślny próg” (`5:66`) trzeba uzupełnić o „w próbie 1000 referencji”.
- **Dane z rozdz. 5 a pliki wyników.** Sprawdzono:
  - liczby z `tab:tune-threshold`, `tab:progi-metryki`, `tab:czasy-ai`, `tab:finops-zwrot`, `tab:finops-koszt-staly` oraz liczby z 5:40, 66, 68, 101, 118, 142, 197, 206 zgadzają się z `crystal_metrics.json`, `disc_metrics.json`, `bench_ai/summary.json`, `report_*.txt`, `sweep_local_fixed_eu-central-1.csv`, `w12_zero_from_R.json`;
  - plik odpowiedzi ma 10 000 linii bez nagłówka (9999 znaków nowej linii, zgodne z `5:25`);
  - `crystal_pairs.csv` jest w `.gitignore` (`results/.gitignore:5`), więc czytelnik repozytorium nie znajdzie go bez ponownego uruchomienia notatnika. W podpisie W1 dopisać „(plik odtwarzany przez notatnik)” albo zapisać skompresowany `.csv.gz` poniżej 500 KB.

---

### 6. Brakujące przebiegi i wyniki

#### 6.1. Tryby `eval_meta` (z instrukcji §3, E6)

- **Tryb A (jakość):** próba 1600 plików (`ref` 1000, `exact_dup` 200, `augmented` 200, `distractor` 200).
  - Fazy w kolejności: referencje (3 partie: 400 + 400 + 200), kopie `_dup` (1 partia), zapytania `augmented` + `distractor` wymieszane (1 partia).
  - `--workers 10`, osobne wywołanie bramy na partię.
  - Ziarna 7, 11 i 13 oraz powtórka z ziarnem 7 dla determinizmu (E7, plik `determinism.json`).
  - Wyniki: `events_labeled.csv`, macierz etykiet, TPR/FPR systemu z przedziałami Wilsona, `finops_inputs` (X, Y, Z, średni rozmiar, `z_size_ratio`).
- **Tryb B (wydajność):** ta sama próba (ziarno 7) wymieszana, `--workers` ∈ {1, 2, 4, 8, 10, 16} × 3 powtórzenia. Każdy przebieg startuje od czystego stanu. Wynik: `throughput.csv`.

#### 6.2. Czego brakuje

| Brak | Źródło | Zależy od |
|---|---|---|
| W5 (macierz etykiet) + tabela `label_matrix_*.csv`, TPR/FPR systemu przy 0,60 | tryb A | E6–E9, K1 |
| W6 (lejek etapów, udział plików zakończonych przed AI) + `funnel_*.csv` | tryb A | K1 (zmiana nazw etapów nie, ale czasy tak) |
| W7 (czasy etapów `chunk`/`full_hash`/`similarity`/`upload`/`retire`) + `stage_times_all_seeds.csv` (mediana, p95) | tryb A | K1 (brak `GetItem FILE#` skraca czas pliku) |
| W8 w wersji kontenerowej (`w8-czas-ai-workera`: `score_ms`, `embed_ms`, **`resolve_ms`**) | `ai-events.jsonl` z trybu A | K5, K11 (wersja torcha i wątki) |
| W9 (przepustowość od `--workers`, średnia ± odch. std., znacznik 4 wątków) | tryb B | K1, K11 |
| W10 (czas od rozmiaru pliku) | tryb A | K1 |
| Zmierzone X/Y/Z, średni rozmiar, `z_size_ratio`; `finops.py --from-eval`, punkt zmierzonego R na W12 | `summary.json` z trybu A | F2, F5 |
| Zdanie z wynikiem potoku w streszczeniu (L1.1) i w Podsumowaniu | tryb A | — |
| Uzupełnienie `tab:app-parametry` faktycznymi przebiegami | `run_meta.json` | — |

Twierdzenia w rozdz. 5, które dziś nie mają pokrycia w pliku wyników:
- `5:34` („zakłada trzy ziarna… trzy powtórzenia”) mówi o planie, więc formalnie jest poprawne; po przebiegach trzeba przepisać na wykonanie.
- `5:144` („Te składniki mierzy notatnik `eval_meta.ipynb` w trybach A i B”) zapowiada wyniki, których jeszcze nie ma.
- Komentarze-placeholdery: `5:103-112`, `5:146-152`, `5:233-236`.
- Pozostałe liczby są pokryte (pkt 5.2).

#### 6.3. Wpływ usunięcia FileNameMatchPipeline na wyniki

- `tune_threshold` (W1–W3, tabele 5.2): **bez wpływu** (sam model, bez bramy).
- `bench_ai` (W8 z hosta, `tab:czasy-ai`): **bez wpływu** (funkcje workera w procesie).
- FinOps (W11, W12, tabele 5.4): **bez wpływu na liczby** (domyślnie `name_lookup=False`). Raport `*.txt` wymaga ponownego wygenerowania tylko z powodu usuniętej linii wydruku.
- `eval_meta` (W5–W10): przebiegów nie było, więc nic się nie dezaktualizuje. **Przebiegi trzeba wykonać dopiero po K1.**
  - Każdy plik traci jeden `GetItem` do LocalStack (`stages_total_ms` nie zawierało `file_name`, ale czas całego pliku w W9 i `elapsed_seconds` już tak).
  - Lejek W6 się nie zmienia.
- Stare katalogi `services/gateway/dedup-log/10-10-2026_*` (ignorowane przez git) zawierają etap `file_name` i nie są nigdzie używane.

---

### 7. Plan prac przed oddaniem (uporządkowany, z komendami)

#### 7.1. Kod (przed jakimkolwiek przebiegiem)

| Krok | ID | Zakres | Szac. czas | Zmiana tekstu |
|---|---|---|---|---|
| 1 | **K1** | usunięcie `FileNameMatchPipeline` (pkt 1.2–1.4), FinOps (pkt 1.3), README, CLAUDE.md | 1 h | brak (tekst już zgodny) |
| 2 | **K2** | `PutItem … ALL_OLD` + usuwanie nieaktualnego `CHUNK#` (pkt 1.5) | 1–2 h z testem | przepisać `3:300` |
| 3 | **K4** | idempotencja tej samej nazwy w `resolve` + test | 1 h | `eq:ai-decision`, R3, `3:298` (albo tylko opis skutku bez kodu) |
| 4 | **K5** | Dockerfile zgodny z `uv.lock` (torch CPU 2.14.1) | 1 h + budowa obrazu | `3:33`, `main.tex:212` |
| 5 | **K6** | `revision` HF + kontrola SHA-256 | 0,5 h | `4:59` |
| 6 | **K7** | compose: bez `redis`/`gateway`, przypięte tagi | 0,5 h | załącznik 1 bez zmian (polecenie już wymienia 4 usługi) |
| 7 | **K11** | `torch.set_num_threads` w workerze + zapis w `run_meta` | 0,5 h | zdanie w 5.3 |
| 8 | **K8** | alfa, 16-bit, limit pikseli, mapowanie błędów (opcjonalnie EXIF) | 2 h z testami | pod `tab:sscd-preprocessing` |
| 9 | K3, K9a/b, K10, K12, K15 | opcjonalnie wg priorytetów z pkt 2 i 4 | 2–4 h | wg pkt 2 |
| 10 | **K13** (min.) | testy Go `dedup` i `cmd/gateway` z pkt 3.3 + `test_service.py`; reszta później | 4–6 h | — |
| 11 | K14 | CI | 1 h | — |

Po krokach 1–8 uruchomić:
```bash
cd services/gateway && go test ./... && go vet ./...
cd ../ai_worker && uv run python -m pytest && uv run ruff check . && uv run python -m mypy .
uv run --with-requirements ../../scripts/requirements-tune.txt python -m pytest ../../scripts/tests ../../scripts/finops
git commit …   # przebiegi muszą zapisać czysty commit w run_meta (bench_ai miał dirty_files)
```

#### 7.2. Eksperymenty bez Dockera (można od razu, równolegle z kodem)

| ID | Co | Komenda / miejsce | Czas |
|---|---|---|---|
| **X1** | FPR na poziomie najbliższego sąsiada (Near Duplicate) + bootstrap po grupach | nowa funkcja w `evalkit.py` + komórka w `tune_threshold.ipynb`; dane: `results/tune_threshold/crystal_pairs.csv` | 1–2 h |
| **X2** | `GroupKFold` dla rekomendacji progu; przedziały bootstrap zamiast Wilsona na parach | jw. | 1–2 h |
| **X3** | baseline pHash/dHash na tych samych parach | `uv run --with imagehash --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/<nowy> ` | 1 h |
| T (ponownie) | po X1–X3 ponownie uruchomić `tune_threshold`, żeby wyniki i wykresy pochodziły z notatnika | `cd services/ai_worker && uv run --with-requirements ../../scripts/requirements-tune.txt jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 ../../scripts/tune_threshold.ipynb` | ok. 10 min |
| F7 | ponowne wygenerowanie raportów po K1 | `uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/finops/finops.py --region eu-central-1 > ../../results/finops/report_eu-central-1.txt` (to samo dla `us-east-1`) | 1 min |

#### 7.3. Przebiegi z Dockerem

**Przygotowanie RAM (16 GB):**
1. Zamknąć IDE, przeglądarki i stare procesy serwerów MCP (`Get-Process node,python | Sort-Object WS -Desc`).
2. Ograniczyć VM Dockera w `%UserProfile%\.wslconfig`:
   ```ini
   [wsl2]
   memory=7GB
   processors=10
   swap=4GB
   ```
   Potem `wsl --shutdown` i uruchomić Docker Desktop.
3. Szacunkowe zużycie pamięci:

   | Składnik | RAM |
   |---|---|
   | LocalStack | ok. 0,5–1 GB |
   | PostgreSQL | ok. 0,2 GB |
   | AI Worker (ResNet-50, 4 żądania naraz) | ok. 1,5–2,5 GB |
   | brama (Go) | ok. 0,1 GB na hoście |
   | Jupyter + pandas | ok. 0,5–1 GB na hoście |
   | **Razem** | **ok. 3–5 GB**, bez redisa (K7) |

**Uruchomienie stosu:**
```bash
docker compose -f infra/docker/docker-compose.yml up --build -d localstack localstack-init postgres ai_worker
docker compose -f infra/docker/docker-compose.yml ps
docker compose -f infra/docker/docker-compose.yml logs -f ai_worker   # czekać na "ai_worker listening on port 50051"
docker compose -f infra/docker/docker-compose.yml exec ai_worker python -c "import torch;print(torch.__version__, torch.get_num_threads())"
```
Pierwsza budowa pobiera torch CPU (ok. 200 MB) i wagi SSCD, co zajmuje ok. 5–10 min.

**X4 (spójność host ↔ kontener, 10 min):** porównać wektory 20 obrazów z próby (ziarno 7). Host: `get_embedder().embed`. Kontener: `docker compose exec ai_worker python -c …` na tych samych plikach zamontowanych lub skopiowanych przez `docker cp`. Zapisać maks. |Δ| (oczekiwane < 1e-5 po K5) do `results/x4_embed_parity.json`. To uzasadnia zdanie `5:11`.

**eval_meta, tryby A i B (jeden przebieg notatnika, headless):**
```bash
cd services/ai_worker
uv run --with-requirements ../../scripts/requirements-tune.txt jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 ../../scripts/eval_meta.ipynb
```
- Parametry są w komórce 1 (`RUN_A`, `RUN_B`, `CHECK_DETERMINISM`).
- Komórka 6 (wykresy W5–W10) wymaga zarówno `A_DIRS`, jak i `B_DIR`. Uruchamiając tylko jeden tryb, trzeba mieć już katalog wyników drugiego, bo inaczej `glob` zwróci pusto.
- Bezpieczniej uruchomić całość naraz.
- Szacunek czasu na podstawie `bench_ai` (ok. 170 ms AI na obraz, sekwencyjnie):

  | Część | Szacunek |
  |---|---|
  | tryb A: 4 przebiegi × 1600 plików (1400 przez AI) | ok. 3–5 min na przebieg, razem ok. 20 min |
  | tryb B: 18 przebiegów (`workers=1`: ok. 6–7 min; `workers ≥ 4`: ok. 2,5–3,5 min) | ok. 70–90 min |
  | reset stanu i rozpakowanie | ok. 10 min |
  | **Razem** | **ok. 2–2,5 h** |

- Notatnik po każdej partii wywołuje `go run` (kompilacja jest cache'owana). Dla mniejszego szumu w trybie B można wcześniej zbudować binarkę, ale wymaga to zmiany w `evalrun.run_gateway`, co jest opcjonalne.
- Wyniki trafiają do `results/eval_meta/A/<ts>_s{7,11,13}/`, `…_s7_repeat/determinism.json`, `results/eval_meta/B/<ts>/throughput.csv`, `results/eval_meta/A/tables/*.csv` oraz wykresy `WUT-Thesis/tex/img/ch5/w5…w10`.
- Kryterium akceptacji E7: `identical_labels: true`.

**FinOps ze zmierzonymi udziałami (F2, F3, F5):**
```bash
cd services/ai_worker
uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/finops/finops.py --region eu-central-1 \
  --from-eval ../../results/eval_meta/A/<ts>_s7/summary.json ../../results/eval_meta/A/<ts>_s11/summary.json ../../results/eval_meta/A/<ts>_s13/summary.json \
  --sweep ../../results/finops/eu-central-1-measured --plot ../../results/finops/eu-central-1-measured \
  > ../../results/finops/report_eu-central-1-measured.txt
```
- Uwaga: `--from-eval` podstawia też średni rozmiar pliku z próby DISC (ok. 0,16 MB zamiast 2,5 MB). Zmienia to liczbę plików na GB, a więc koszty API na GB.
- X, Y i Z z trybu A wynikają z **projektu próby** (np. Y ≈ 200/1600 = 12,5% z `DUP_FRACTION`), a nie ze strumienia rzeczywistego. W tekście trzeba to wprost napisać (`5:215` już to częściowo robi).
- Lepsza wersja: X_eff = TPR systemu dla `augmented` × założony udział bliskich duplikatów.
- Do W12 dodać punkt zmierzonego R. Wykres skopiować do `tex/img/ch5/` albo uruchomić `--plot` bezpośrednio na tym katalogu.

**Opcjonalnie X5** (baseline przepustowości): skrypt z `boto3.put_object` 1600 plików do LocalStack, 3 powtórzenia, ok. 10 min.

Po przebiegach: `docker compose -f infra/docker/docker-compose.yml down` (wolumeny zostawić do ewentualnej powtórki; czyści je i tak `reset_state`).

#### 7.4. Tekst zależny od wyników (etap C)

| Krok | ID | Zakres |
|---|---|---|
| 1 | L5 / 5.2 | odkomentować W5 + tabela macierzy etykiet i TPR/FPR systemu (`5:103-112`); dodać tabelę X1 (FPR najbliższego sąsiada) i wynik X2; przeredagować rekomendację progu dla zdjęć produktów (`5:101`); uzupełnić `5:66` o „w próbie 1000 referencji”; opcjonalnie wynik X3 (pHash) jako punkt odniesienia |
| 2 | L5 / 5.3 | W6, W7, W8 (kontenerowy, z `resolve_ms`), W9, W10 + tabela median i p95 (`5:146-152`); uwaga o c = h dla plików < 512 KiB (#15); nadsubskrypcja wątków (#21); zastrzeżenie o LocalStack (już jest) |
| 3 | L5 / 5.4 | wyniki dla zmierzonych X/Y/Z obok scenariusza (`5:233-236`), punkt na W12 |
| 4 | L1.1 | streszczenie i abstrakt: zamiast „system uznał” użyć „model przy progu 0,60” (#3); dodać zdanie z TPR/FPR potoku z trybu A |
| 5 | L1.4 | Podsumowanie: wyniki potoku; kierunek „protokół dwufazowy” (pkt 4.3) |
| 6 | L1.5 | `tab:app-parametry` i `tab:app-wersje`: faktyczne przebiegi, wersja torcha w kontenerze po K5, `pgvector extversion` |
| 7 | — | zmiany wymuszone przez K2/K3/K4/K5/K6/K8/K9 (tabela w pkt 7.1, kolumna „Zmiana tekstu”) |
| 8 | G1–G6 | poprawki istniejących wykresów (pkt 5.1) w `evalplots.py`, ponowne rysowanie z CSV |
| 9 | — | kompilacja `latexmk -pdf main.tex`; `python -I scripts/thesis_check.py --compare before.json`; grep z §12.1 (wyjątek: „ViT-B/16” w `tab:sscd-uap`) |

**Ścieżka krytyczna:** K1 → (K5, K7, K11) → budowa obrazu → X4 → `eval_meta` A+B → F2 `--from-eval` → rozdz. 5 → streszczenie i Podsumowanie. Eksperymenty X1–X3 i testy K13 nie blokują ścieżki krytycznej i można je robić w trakcie przebiegów Dockera.
