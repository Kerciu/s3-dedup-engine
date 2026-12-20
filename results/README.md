# Pliki wyników

Katalog zawiera wyniki, z których pochodzą liczby, tabele i rysunki rozdziału 6 pracy („Ewaluacja, pomiary i analiza kosztów”). Kod i wyniki odpowiadają tagowi `v1.0-praca`. Numery tabel i rysunków mogą się przesunąć między wersjami pracy, więc obok numeru podano etykietę LaTeX.

| Tabela lub rysunek (etykieta) | Pliki źródłowe | Data przebiegu |
|---|---|---|
| Zbiory danych i kohorty (`tab:zbiory`) | `tune_threshold/crystal_metrics.json`, `tune_threshold/disc_metrics.json` | 28.11.2026 |
| Rozkład odległości SSCD, rysunek (`fig:rozklad-odleglosci`) | `tune_threshold/crystal_pairs.csv` (poza repozytorium, ponad 500 KB; odtwarza go deterministycznie notatnik strojenia progu), `tune_threshold/disc_pairs.csv` | 28.11.2026 |
| Rozkład odległości na Near Duplicate Dataset (`tab:tune-threshold`) | `tune_threshold/crystal_metrics.json` | 28.11.2026 |
| TPR i FPR w funkcji progu, rysunek (`fig:tpr-fpr`) | `tune_threshold/crystal_sweep.csv`, `tune_threshold/crystal_nn_sweep.csv`, `tune_threshold/disc_sweep.csv` | 28.11.2026 |
| TPR i FPR w progach raportowanych (`tab:progi-metryki`) | `tune_threshold/crystal_cv.json`, `tune_threshold/disc_metrics.json` | 28.11.2026 |
| Błędy na poziomie najbliższego sąsiada (`tab:najblizszy-sasiad`) | `tune_threshold/crystal_nn_metrics.json` | 28.11.2026 |
| Walidacja krzyżowa progu (tekst podrozdziału 6.2) | `tune_threshold/crystal_cv.json` | 28.11.2026 |
| Porównanie SSCD z pHash i dHash (`tab:phash-porownanie`) | `baseline_phash/comparison.csv`, `baseline_phash/metrics.json` | 28.11.2026 |
| TPR, FPR i precyzja systemu (`tab:potok-tpr-fpr`) | `eval_meta/A/tables/rates_per_seed.csv` | 29.11.2026 |
| Wynik potoku dla ziarna 7 (tekst podrozdziału 6.3) | `eval_meta/A/2026-11-29_01-10-27_s7/events_labeled.csv`, `eval_meta/A/tables/funnel_2026-11-29_01-10-27_s7.csv`, `eval_meta/A/tables/label_matrix_2026-11-29_01-10-27_s7.csv` | 29.11.2026 |
| Kierunek podmian i składniki InfoGain (tekst podrozdziału `subsec:kierunek-podmian`) | `eval_meta/A/tables/substitutions_summary.json`, `eval_meta/A/tables/substitutions_quality.csv` (skrypt `scripts/analyze_substitutions.py` na przebiegach ziaren 7, 11 i 13) | 20.12.2026 |
| Czas etapów bramy i kroków AI Workera (`tab:czasy-etapow`) | `eval_meta/A/tables/stage_times_all_seeds.csv`, `eval_meta/A/tables/ai_times_all_seeds.csv`, `bench_ai/summary.json` | 29.11.2026 i 22.11.2026 |
| Zgodność wektorów gospodarza i kontenera (tekst podrozdziału 6.1) | `x4_embed_parity/host_vs_container.json` | 22.11.2026 |
| Testy prototypu (`tab:testy-poc`) | `poc/tests_2026-12-18_final.json` | 18.12.2026 |
| Regresja bramy na LocalStack (tekst podrozdziału 6.4.1) | `poc/localstack_regression/summary.json` | 18.12.2026 |
| Eksperyment wyścigu (`tab:poc-wyscig`) | `poc/race_2026-12-18_01-42-25/summary.json`, `poc/race_2026-12-18_01-42-25/pairs.csv` | 18.12.2026 |
| Wywołania usług i koszt na plik (`tab:finops-wywolania`) | `finops/report_eu-central-1-aws-2026-12-18.txt` (sekcje 2 i 3), `finops/call_counts_lambdafn-aws-2026-12-18.txt` | cennik z 18.12.2026 |
| Opłacalność wariantów indeksu (`tab:finops-zwrot`) | `finops/report_eu-central-1-aws-2026-12-18.txt` (sekcje 3, 5, 6 i 7) | cennik z 18.12.2026 |
| Skumulowany wynik netto, rysunek (`fig:finops-wynik`) | `finops/eu-central-1-aws-2026-12-18/w11_ledger_eu-central-1.csv` | cennik z 18.12.2026 |
| Udziały zmierzone w ocenie potoku (tekst podrozdziału 6.5.2) | `finops/report_eu-central-1-measured-2.5mb-aws-2026-12-18.txt` | cennik z 18.12.2026 |
| Wrażliwość modelu kosztów (`tab:finops-wrazliwosc`) | `finops/eu-central-1-aws-2026-12-18/sweep_memory_eu-central-1.csv`, `finops/eu-central-1-aws-2026-12-18/sweep_assumptions_eu-central-1.csv`, `finops/us-east-1-aws-2026-12-18/sweep_assumptions_us-east-1.csv`, `finops/eu-central-1-aws-2026-12-18/sweep_R_eu-central-1.csv` | cennik z 18.12.2026 |

Katalogi `finops/eu-central-1`, `finops/eu-central-1-measured*` bez sufiksu `-aws-2026-12-18` i `finops/us-east-1` pochodzą z wcześniejszej wersji modelu kosztów (lokalny wariant bramy). W pracy nie są używane.

Podkatalogi `poc/localstack_regression/*` noszą skrócone identyfikatory wersji kodu, na których wykonano kolejne przebiegi regresji.
