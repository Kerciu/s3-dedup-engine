# Eksperymenty PoC (AWS)

## race_local.py

Lokalny pomiar wyścigu „sprawdź, potem wstaw” w decyzji deduplikacji (środowisko referencyjne, nie AWS).

- Wariant `locked`: `EmbeddingRepository.resolve` z `services/ai_worker/db.py` na tabeli `image_embeddings`
  (blokada `pg_advisory_xact_lock(74821001)` i `SELECT ... FOR UPDATE`).
- Wariant `unlocked`: ta sama funkcja `db.decide` na tymczasowej tabeli `race_control_embeddings`,
  z `lock()` niczego niedziałającym i `lock_quality` bez `FOR UPDATE`; każde wywołanie w osobnej transakcji.
  Kod kontrolny jest tylko w tym skrypcie.
- Pary: DISC2021 przez `evalkit.build_sample` (ziarno 7), odległość `<=>` ≤ 0,60; wektory SSCD i jakość
  z istniejącego embeddera i scorera. Wektory są zapisywane w pamięci podręcznej
  `.datasets/meta/.eval_work/race_pairs_n<N>_s<seed>.npz`.
- Para po parze; dwa wątki startują razem przez `threading.Barrier(2)`. Naruszenie to para z dwoma `inserted`.
- Skrypt czyści `image_embeddings` przed wariantem `locked` i po nim.
- Katalog zbiorów danych: domyślnie `<katalog repozytorium>/.datasets`. Nadpisuje go zmienna
  środowiskowa `DATASETS_DIR` lub opcja `--datasets` (np. w drzewie roboczym git, gdy `.datasets/`
  leży w głównym checkoucie).

Uruchomienie (z `services/ai_worker`, działa postgres z compose):

```bash
docker compose -f infra/docker/docker-compose.yml up -d postgres
uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/aws_experiments/race_local.py --pairs 200 --seed 7
uv run --with-requirements ../../scripts/requirements-tune.txt python -m pytest ../../scripts/tests/test_race_local.py
```

Wyniki: `results/poc/race_<data>/{pairs.csv,summary.json}`.
