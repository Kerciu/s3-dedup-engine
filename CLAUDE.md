# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Engineering thesis project (WUT EiTI): a gateway that does visual soft-deduplication of images before they land in S3. Three parts:

- `services/gateway`: a Go CLI (not a server) that runs each image through a chain of dedup stages and writes to S3/DynamoDB.
- `services/ai_worker`: a Python gRPC server that computes SSCD embeddings and a quality score, then decides the verdict against pgvector.
- `WUT-Thesis/`: the LaTeX thesis (in Polish), built on the PW WUT-Thesis template. `scripts/` holds the evaluation and FinOps code that produces the thesis's numbers and figures into `results/`.

`README.md` documents worker internals (typing conventions, SQL builder, server lifecycle, quality score) in detail. Read it before changing `services/ai_worker`.

## Commands

Local stack (LocalStack S3+DynamoDB on :4566, pgvector Postgres on host port :55432 because a host PostgreSQL holds 5432, AI worker on :50051):
```bash
docker compose -f infra/docker/docker-compose.yml up --build -d
docker compose -f infra/docker/docker-compose.yml down -v   # reset state; volumes persist the indexes between runs
```
Compose has only `localstack`, `localstack-init`, `postgres` and `ai_worker` (tags pinned). The worker image is built from `uv.lock` (torch from the CPU index via `[tool.uv.sources]`). After `uv lock`, check that no `nvidia-*` package appears and that torch stays at the version the results were computed with (`uv lock -P torch==<v>`). The gateway runs on the host:
```bash
cd services/gateway
go run ./cmd/gateway --image photo.jpg [--verbose]
go run ./cmd/gateway --dir imgs/ | --list paths.txt  [--workers 10] [--threshold 0.60]
```
Exactly one of `--image`, `--dir` or `--list` is required. Each run writes `dedup-log/<dd-mm-yyyy_hh-mm-ss>/` (`saved.log`, `events.jsonl`, `metrics.yaml`, `summary.json`) relative to the cwd. Exit code 1 means at least one image `failed`, not that the run crashed.

Gateway tests: `cd services/gateway && go test ./...` (single: `go test ./internal/analytics -run TestName`).

AI worker (from `services/ai_worker`, uv-managed, Python ≥3.12):
```bash
uv run python -m pytest                                   # all tests; no network/Postgres/model weights needed
uv run python -m pytest tests/test_sql.py::test_name      # single test
uv run ruff check --fix . && uv run ruff format .
uv run python -m mypy .
uv run pre-commit run --all-files                         # hooks: whitespace, ruff, mypy
```

Evaluation scripts need torch from the worker venv plus the notebook deps. On this Windows machine the system Python's pandas is broken, so always run them through uv from `services/ai_worker`:
```bash
cd services/ai_worker
uv run --with-requirements ../../scripts/requirements-tune.txt python -m pytest ../../scripts/tests ../../scripts/finops
uv run --with-requirements ../../scripts/requirements-tune.txt python ../../scripts/bench_ai.py
uv run --with-requirements ../../scripts/requirements-tune.txt jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=-1 ../../scripts/eval_meta.ipynb
python ../../scripts/finops/finops.py --region eu-central-1   # also --from-eval, --sweep, --plot
```

Thesis: `cd WUT-Thesis && latexmk -pdf main.tex` (MiKTeX with biber). `python -I scripts/thesis_check.py --snapshot before.json` and then `--compare before.json [--log ...]` check that no `\label`/`\cite` was lost and flag forbidden phrases. `scripts/style_stats.py` prints sentence statistics per chapter.

Regenerating protobuf stubs: see README. After regenerating, change the import in `pb/dedup_pb2_grpc.py` to `from . import dedup_pb2 as dedup__pb2` by hand.

## Architecture

**Gateway chain** (`internal/dedup`): `DedupChain` runs `DedupPipeline` stages in order until one returns something other than `DecisionContinue`. `cmd/gateway/main.go` wires the chain:
1. `ChunkPipeline`: SHA-256 of the first CDC chunk (restic chunker). Probes `PK=CHUNK#<c>`.
2. `FullHashPipeline`: runs only when there are chunk candidates. Full SHA-256 against `SK=FULL#<h>`. A bit-identical match returns `soft_dedup` and the AI worker is never called.
3. `SimilarityPipeline` (terminal): streams the file over gRPC in 2 MiB chunks and maps the worker's status to a decision.

The `PK=FILE#<name>, SK=META` record is not a stage. `ingest.IndexImage` (`internal/ingest`, called by `uploadImage` in the CLI and by the Lambda final stage) writes it, and only `ingest.RetireReplaced` reads it (`GetFileByName`) to delete the incumbent's `CHUNK#/FULL#` entry, so it must stay. Unit tests use the in-memory fakes in `internal/storage/storagetest`.

**AWS prototype** (code only, never deployed): `cmd/gateway-lambda` + `internal/lambdafn` are gateway-fn (binary stage on `dedup-incoming`, final writes on `dedup-results`), `services/ai_worker/lambda_handler.py` is ai-worker-fn (same `db.decide` over the RDS Data API), and `deploy/` is the CDK stack (`cd deploy && uv run pytest`).

**Worker verdict** (`services/ai_worker/db.py::resolve`): one Postgres transaction under a global advisory lock. It finds the nearest neighbour by cosine distance (`<=>`, HNSW, `vector_cosine_ops`):
- no neighbour, or `distance > threshold` → `inserted`
- the new quality score is ≤ the incumbent's (ties reject) → `duplicate_rejected` → gateway `soft_dedup`
- the new quality score is higher → `replaced` → gateway `accept_full` with `ReplaceExisting`. After the upload, `ingest.RetireReplaced` deletes the incumbent's S3 objects if its key differs.

The threshold is the gateway's `--threshold` value (default `0.60`, the maximum cosine distance) and is sent in each `ImageChunk.threshold`.

Model: SSCD `sscd_disc_mixup` (ResNet-50, 512-d, L2-normalised) loaded as TorchScript from HF `m3/sscd-copy-detection` at a pinned revision with a SHA-256 check (`const/sscd.py`), CPU only. Quality is `Q = 0.5·resolution + 0.3·sharpness + 0.2·contrast` (`quality/score.py`). It is not CLIP, ViT or BRISQUE, and the thesis must never call it that.

**Outputs:** soft-dedup always writes `metadata/<file>.json`. `payloads/<file>` is uploaded only when `SoftDedup == false`. Gateway event `outcome` values: `inserted`, `hash_duplicate`, `semantic_duplicate`, `replaced`, `failed`. The worker also appends to `AI_EVENTS_PATH`, which compose mounts at `services/gateway/dedup-log/ai-events.jsonl`.

**Config:** the gateway reads env vars and falls back to the LocalStack defaults in `internal/constants/const.go` (region `eu-central-1`, bucket `raw-tickets-bucket`, table `ticket-hashes`, endpoint `localhost:4566`). The worker uses `PG_DSN`, `AI_EVENTS_PATH`, `AI_WORKER_TORCH_THREADS` (default CPUs // 4), `LOG_LEVEL`, `LOG_FORCE_COLOR` and `LOG_TRACEBACK_LOCALS`. Worker constants live in `const/`, split by domain. Classes bind them as `ClassVar`s, and SQL is built through frozen PyPika dataclasses in `sql.py`, never by inlining strings.

**Evaluation code** (`scripts/`): `evalkit.py` holds the pure, unit-tested logic (DISC2021 sampling with seed 7, labelling events by equivalence group, Wilson intervals). `evalrun.py` drives the external systems: it clears LocalStack and `image_embeddings`, calls `go run ./cmd/gateway --list`, and writes `results/eval_meta/<mode>/<ts>/`. `evalplots.py` draws the thesis figures from those CSVs only (PDF plus 300 DPI PNG, Polish labels, decimal comma, no title in the image). Datasets are fetched by hand into the git-ignored `.datasets/`. `scripts/fetch_dataset.py` only verifies them.

## Thesis-revision work

The current branch `thesis/eval-and-revisions` follows `.claude/Instrukcja dla agenta kod ewaluacyjny i poprawki pracy dyplomowej (s3-dedup-engi.md` (task IDs E/T/F/L/R/S; refer to these IDs in commits). Rules from that doc:
- Never remove or rename an existing `\label` or `\cite` key; when you move text, move its label with it. Don't touch the template class or preamble. Draw diagrams in TikZ. Every figure or table needs a `\label`, a caption naming its source and at least one `\ref`.
- Every number in chapter 5 must come from a results file written by the scripts or notebooks.
