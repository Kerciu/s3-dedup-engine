#!/usr/bin/env python3
"""
Kalkulator FinOps i progu rentowności architektury docelowej s3-dedup-engine w AWS.

Model porównuje dwa światy:
  * BASELINE  - klient zapisuje każdy plik bezpośrednio do Amazon S3
                (1 x PutObject, pełne przechowywanie),
  * NARZĘDZIE - architektura docelowa (zaimplementowana w kodzie, niewdrożona):
                PutObject klienta do ``incoming/`` -> powiadomienie S3 -> SQS
                ``dedup-incoming`` -> Lambda ``gateway-fn`` (Go, arm64: GetObject,
                CDC + SHA-256, DynamoDB, roszczenie idempotencji) -> SQS
                ``dedup-semantic`` -> Lambda ``ai-worker-fn`` (obraz kontenera,
                Python: SSCD + InfoGain, transakcja RDS Data API na Aurora
                PostgreSQL Serverless v2 + pgvector) -> SQS ``dedup-results`` ->
                ``gateway-fn`` (metadane, CopyObject do ``payloads/``, DynamoDB,
                usunięcie zastąpionego pliku, DeleteObject ``incoming/``).

Liczby wywołań na plik dla czterech wyników (inserted, hash_duplicate,
semantic_duplicate, replaced) wynikają z kodu: services/gateway/internal/lambdafn,
internal/ingest, internal/storage, services/ai_worker/lambda_handler.py
i data_api.py. Czasy trwania funkcji Lambda nie są zmierzone w AWS (brak
wdrożenia): domyślne wartości to mediany pomiarów lokalnych z
results/eval_meta/A/tables/ (stała LOCAL_MEDIANS_MS).

Warianty indeksu wektorowego: Aurora Serverless v2 z min. 0 ACU (auto-pauza),
Aurora z min. 0,5 ACU, Aurora z RDS Proxy (Lambda w VPC, interfejsowe punkty
końcowe VPC, brak auto-pauzy) oraz Amazon S3 Vectors (bez transakcji).

Cennik: stawki on-demand z AWS Price List API (pliki ofert opublikowane
2026-12-10 do 2026-12-17, dostęp 2026-12-18) dla eu-central-1 (domyślny)
i us-east-1; źródło każdej stawki (SKU, usageType) opisuje raport_finops.md.
Bezpłatne progi (free tier) są pominięte, z wyjątkiem opcji --ddb-free-tier.

Tryby dodatkowe:
  --from-eval summary.json [...]  udziały X, Y, Z, średni rozmiar pliku i stosunek
                                  rozmiarów przy podmianie z przebiegu eval_meta,
  --sweep KATALOG                 analizy wrażliwości do CSV,
  --plot KATALOG                  wykresy (PDF + PNG 300 DPI) rysowane z CSV.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path

PRICING_DATE = "2026-12-18"
OUTPUT_TAG = "aws-2026-12-18"
DEFAULT_REGION = "eu-central-1"
GIB = 1024.0**3
TIB = 1024.0**4
DAYS_PER_MONTH = 30.4375
HORIZONS = (1, 3, 6, 12, 24, 36)
OUTCOMES = ("new", "exact", "similar", "substituted")
BACKENDS = ("aurora_pause", "aurora_min", "aurora_proxy", "s3vectors")
AURORA_BACKENDS = ("aurora_pause", "aurora_min", "aurora_proxy")
BACKEND_NAMES = {
    "aurora_pause": "Aurora Serverless v2, min. 0 ACU (auto-pauza), Data API",
    "aurora_min": "Aurora Serverless v2, min. 0,5 ACU, Data API",
    "aurora_proxy": "Aurora Serverless v2, min. 0,5 ACU, RDS Proxy + VPC",
    "s3vectors": "Amazon S3 Vectors (bez transakcji)",
}

# Mediany pomiarów lokalnych [ms] (results/eval_meta/A/tables/, trzy przebiegi
# trybu A, LocalStack + pgvector na laptopie, nie AWS Lambda):
#   stage_times_all_seeds.csv: chunk, full_hash, upload, retire (kolumna mediana),
#   ai_times_all_seeds.csv: score_ms, embed_ms, resolve_ms (wiersz 50%).
LOCAL_MEDIANS_MS = {
    "chunk": 53.7555,
    "full_hash": 267.6825,
    "upload": 188.399,
    "retire": 459.95,
    "score": 6.439,
    "embed": 211.584,
    "resolve": 24.2745,
}
# Rozmiar obrazu ai-worker-fn:poc po kompresji gzip (docker save | gzip -6),
# zmierzony 2026-12-18: 685 922 758 B. ECR przechowuje warstwy skompresowane.
ECR_IMAGE_BYTES_MEASURED = 685_922_758
AI_MS_LOCAL = (
    LOCAL_MEDIANS_MS["score"] + LOCAL_MEDIANS_MS["embed"] + LOCAL_MEDIANS_MS["resolve"]
)
# INIT REPORT emulatora RIE (raport zadania 6): 3885, 2820, 2284 ms -> mediana.
RIE_INIT_MS_MEDIAN = 2820.0


# ---------------------------------------------------------------------------
# Cennik
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Pricing:
    region: str
    # Amazon S3 Standard: (szerokość progu w GB, $/GB-miesiąc)
    s3_tiers: tuple
    s3_put_per_1k: float  # PUT, COPY, POST, LIST
    s3_get_per_1k: float  # GET, HEAD i pozostałe
    # Amazon DynamoDB on-demand, klasa Standard
    ddb_wru_per_m: float
    ddb_rru_per_m: float
    ddb_storage_gb_month: float
    # Amazon S3 Vectors
    s3v_storage_gb_month: float
    s3v_put_per_gb: float
    s3v_query_per_m: float
    s3v_proc_tiers: tuple  # (liczba wektorów w progu, $/TB)
    s3v_other_per_1k: float
    # Amazon Aurora PostgreSQL (Standard), RDS Data API, RDS Proxy
    aurora_acu_hour: float
    aurora_storage_gb_month: float
    aurora_io_per_m: float
    data_api_per_m: float
    proxy_acu_hour: float
    # AWS Lambda (pierwszy próg GB-s), Amazon SQS standard (pierwszy próg)
    lambda_x86_gbs: float
    lambda_arm_gbs: float
    lambda_req_per_m: float
    sqs_req_per_m: float
    # koszty stałe i pomocnicze
    secret_month: float
    secret_api_per_10k: float
    logs_ingest_gb: float
    logs_storage_gb_month: float
    alarm_month: float
    ecr_gb_month: float
    vpce_hour: float
    vpce_gb: float
    # reguły niezależne od regionu
    s3_delete_per_1k: float = 0.0  # DELETE bezpłatne (cennik S3)
    ddb_rru_per_read: float = 0.5  # odczyt ostatecznie spójny = 0,5 RRU
    ddb_free_storage_gb: float = 25.0
    ddb_item_overhead_bytes: int = 100
    s3v_put_min_kb: float = 128.0  # minimum 128 KB na PutVectors
    data_api_unit_kb: float = 32.0  # ładunek Data API liczony w jednostkach 32 KB
    hours_per_month: float = 730.0

    # --- pochodne ---
    @property
    def s3_put(self) -> float:
        return self.s3_put_per_1k / 1000.0

    @property
    def s3_get(self) -> float:
        return self.s3_get_per_1k / 1000.0

    @property
    def s3_delete(self) -> float:
        return self.s3_delete_per_1k / 1000.0

    @property
    def ddb_read(self) -> float:
        return self.ddb_rru_per_m / 1e6 * self.ddb_rru_per_read

    @property
    def ddb_write(self) -> float:
        return self.ddb_wru_per_m / 1e6

    def lambda_gbs(self, arch: str) -> float:
        if arch == "arm64":
            return self.lambda_arm_gbs
        if arch == "x86_64":
            return self.lambda_x86_gbs
        raise ValueError(f"nieznana architektura {arch}")

    def s3_storage_cost(self, gb: float) -> float:
        """Miesięczny koszt S3 Standard z progami cenowymi."""
        cost, left = 0.0, max(0.0, gb)
        for width, rate in self.s3_tiers:
            take = min(left, width)
            cost += take * rate
            left -= take
            if left <= 0:
                break
        return cost

    def s3v_processed_cost_per_query(
        self, n_vectors: float, bytes_per_vector: float
    ) -> float:
        """Opłata za dane przetworzone przez jedno QueryVectors przy indeksie n_vectors."""
        cost, left = 0.0, max(0.0, n_vectors)
        for width, rate in self.s3v_proc_tiers:
            take = min(left, width)
            cost += take * bytes_per_vector / TIB * rate
            left -= take
            if left <= 0:
                break
        return cost


# Stawki on-demand z AWS Price List API (dostęp 2026-12-18). SKU i usageType
# każdej stawki: raport_finops.md, sekcja 1. Progi S3 Vectors (100 tys. / 10 mln
# wektorów) pochodzą ze strony cennika S3 (plik oferty podaje tylko stawki).
REGION_PRICES: dict[str, dict] = {
    "us-east-1": {
        "s3_tiers": ((50 * 1024.0, 0.023), (450 * 1024.0, 0.022), (math.inf, 0.021)),
        "s3_put_per_1k": 0.005,
        "s3_get_per_1k": 0.0004,
        "ddb_wru_per_m": 0.625,
        "ddb_rru_per_m": 0.125,
        "ddb_storage_gb_month": 0.25,
        "s3v_storage_gb_month": 0.06,
        "s3v_put_per_gb": 0.20,
        "s3v_query_per_m": 2.50,
        "s3v_proc_tiers": ((100_000, 0.004), (9_900_000, 0.002), (math.inf, 0.0004)),
        "s3v_other_per_1k": 0.055,
        "aurora_acu_hour": 0.12,
        "aurora_storage_gb_month": 0.10,
        "aurora_io_per_m": 0.20,
        "data_api_per_m": 0.35,
        "proxy_acu_hour": 0.015,
        "lambda_x86_gbs": 0.0000166667,
        "lambda_arm_gbs": 0.0000133334,
        "lambda_req_per_m": 0.20,
        "sqs_req_per_m": 0.40,
        "secret_month": 0.40,
        "secret_api_per_10k": 0.05,
        "logs_ingest_gb": 0.50,
        "logs_storage_gb_month": 0.03,
        "alarm_month": 0.10,
        "ecr_gb_month": 0.10,
        "vpce_hour": 0.01,
        "vpce_gb": 0.01,
    },
    "eu-central-1": {
        "s3_tiers": ((50 * 1024.0, 0.0245), (450 * 1024.0, 0.0235), (math.inf, 0.0225)),
        "s3_put_per_1k": 0.0054,
        "s3_get_per_1k": 0.00043,
        "ddb_wru_per_m": 0.7625,
        "ddb_rru_per_m": 0.1525,
        "ddb_storage_gb_month": 0.306,
        "s3v_storage_gb_month": 0.064,
        "s3v_put_per_gb": 0.214,
        "s3v_query_per_m": 2.70,
        "s3v_proc_tiers": (
            (100_000, 0.004285),
            (9_900_000, 0.002143),
            (math.inf, 0.000429),
        ),
        "s3v_other_per_1k": 0.059,
        "aurora_acu_hour": 0.14,
        "aurora_storage_gb_month": 0.119,
        "aurora_io_per_m": 0.22,
        "data_api_per_m": 0.42,
        "proxy_acu_hour": 0.018,
        "lambda_x86_gbs": 0.0000166667,
        "lambda_arm_gbs": 0.0000133334,
        "lambda_req_per_m": 0.20,
        "sqs_req_per_m": 0.40,
        "secret_month": 0.40,
        "secret_api_per_10k": 0.05,
        "logs_ingest_gb": 0.63,
        "logs_storage_gb_month": 0.0324,
        "alarm_month": 0.10,
        "ecr_gb_month": 0.10,
        "vpce_hour": 0.012,
        "vpce_gb": 0.01,
    },
}


def pricing_for(region: str = DEFAULT_REGION, strong_reads: bool = False) -> Pricing:
    """Zwraca cennik regionu (eu-central-1 albo us-east-1)."""
    if region not in REGION_PRICES:
        raise ValueError(f"nieobsługiwany region {region}")
    return Pricing(
        region=region,
        ddb_rru_per_read=1.0 if strong_reads else 0.5,
        **REGION_PRICES[region],
    )


# ---------------------------------------------------------------------------
# Scenariusze wywołań (zgodnie z kodem handlerów)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Scenario:
    """Wywołania usług AWS wykonywane dla jednego pliku o danym wyniku."""

    key: str
    name: str
    s3_put: float  # PutObject: klient do incoming/ + metadata/<plik>.json
    s3_copy: float  # CopyObject incoming/ -> payloads/
    s3_get: float  # GetObject (gateway-fn, ai-worker-fn)
    s3_head: float  # HeadObject (s3transfer w ai-worker-fn)
    s3_delete: float  # DeleteObject (incoming/, zastąpiony obraz i JSON)
    ddb_reads: float  # Query CHUNK#, GetItem CHUNK#/FULL#, GetItem FILE#
    ddb_writes: float  # PutItem/UpdateItem/DeleteItem, w tym roszczenie idempotencji
    sqs_incoming: float  # wiadomości w dedup-incoming
    sqs_semantic: float  # wiadomości w dedup-semantic
    sqs_results: float  # wiadomości w dedup-results
    gw_binary: float  # wywołania gateway-fn, etap binarny
    gw_final: float  # wywołania gateway-fn, zapisy końcowe
    ai_calls: float  # wywołania ai-worker-fn
    data_api: float  # żądania RDS Data API (Begin + Execute + Commit)
    data_api_vector: float  # w tym żądania niosące wektor (nearest, upsert/update)
    pg_statements: float  # ExecuteStatement (instrukcje SQL)
    s3v_query: float
    s3v_put: float
    s3v_delete: float
    chunk_hit: float = 0.0  # udział plików, dla których liczony jest pełny skrót

    @property
    def s3_tier1(self) -> float:
        """Żądania płatne stawką PUT/COPY."""
        return self.s3_put + self.s3_copy

    @property
    def s3_tier2(self) -> float:
        """Żądania płatne stawką GET i pozostałe."""
        return self.s3_get + self.s3_head

    @property
    def sqs_messages(self) -> float:
        return self.sqs_incoming + self.sqs_semantic + self.sqs_results

    @property
    def invocations(self) -> float:
        return self.gw_binary + self.gw_final + self.ai_calls


def build_scenarios(similar_chunk_hit: float = 0.0) -> dict[str, Scenario]:
    """
    Wywołania na plik według handlerów Lambda (model bazowy: bez ponowień,
    bez Release roszczenia i bez odczytu roszczenia po konflikcie).

    Wspólne dla każdego wyniku: PutObject klienta do incoming/, GetObject
    w gateway-fn, Query CHUNK#, roszczenie (PutItem warunkowy) i Complete
    (UpdateItem), PutObject metadata/<plik>.json, DeleteObject incoming/.

    similar_chunk_hit: odsetek bliskich duplikatów, których pierwszy fragment CDC
                       trafia w indeks (dochodzi GetItem CHUNK#/FULL# bez trafienia
                       i czas pełnego skrótu w gateway-fn).
    """
    h = similar_chunk_hit
    return {
        "new": Scenario(
            "new",
            "Nowy plik (inserted)",
            s3_put=2,
            s3_copy=1,
            s3_get=2,
            s3_head=1,
            s3_delete=1,
            ddb_reads=1,  # Query CHUNK#
            ddb_writes=4,  # Claim + PutItem FILE# + PutItem CHUNK#/FULL# + Complete
            sqs_incoming=1,
            sqs_semantic=1,
            sqs_results=1,
            gw_binary=1,
            gw_final=1,
            ai_calls=1,
            # Begin, lock, SELECT decyzji, nearest, upsert, INSERT decyzji, Commit
            data_api=7,
            data_api_vector=2,
            pg_statements=5,
            s3v_query=1,
            s3v_put=1,
            s3v_delete=0,
        ),
        "exact": Scenario(
            "exact",
            "Dokładna kopia, odrzucona (Y)",
            s3_put=2,  # klient + JSON
            s3_copy=0,
            s3_get=1,
            s3_head=0,
            s3_delete=1,
            ddb_reads=2,  # Query CHUNK# + GetItem CHUNK#/FULL#
            ddb_writes=2,  # Claim + Complete
            sqs_incoming=1,
            sqs_semantic=0,
            sqs_results=0,
            gw_binary=1,
            gw_final=0,
            ai_calls=0,
            data_api=0,
            data_api_vector=0,
            pg_statements=0,
            s3v_query=0,
            s3v_put=0,
            s3v_delete=0,
            chunk_hit=1.0,
        ),
        "similar": Scenario(
            "similar",
            "Podobny, odrzucony (X)",
            s3_put=2,
            s3_copy=0,
            s3_get=2,
            s3_head=1,
            s3_delete=1,
            ddb_reads=1 + h,
            ddb_writes=2,  # Claim + Complete
            sqs_incoming=1,
            sqs_semantic=1,
            sqs_results=1,
            gw_binary=1,
            gw_final=1,
            ai_calls=1,
            # Begin, lock, SELECT decyzji, nearest, FOR UPDATE, INSERT decyzji, Commit
            data_api=7,
            data_api_vector=1,
            pg_statements=5,
            s3v_query=1,
            s3v_put=0,
            s3v_delete=0,
            chunk_hit=h,
        ),
        "substituted": Scenario(
            "substituted",
            "Podobny, lepszy, podmieniony (Z)",
            s3_put=2,
            s3_copy=1,
            s3_get=2,
            s3_head=1,
            s3_delete=3,  # incoming/ + obraz i JSON zastąpionego pliku
            ddb_reads=2 + h,  # Query CHUNK# + GetItem FILE# (RetireReplaced)
            ddb_writes=6,  # Claim + 2 x PutItem + 2 x DeleteItem + Complete
            sqs_incoming=1,
            sqs_semantic=1,
            sqs_results=1,
            gw_binary=1,
            gw_final=1,
            ai_calls=1,
            # ... nearest, FOR UPDATE, UPDATE, INSERT decyzji, Commit
            data_api=8,
            data_api_vector=2,
            pg_statements=6,
            s3v_query=1,
            s3v_put=1,
            s3v_delete=1,
            chunk_hit=h,
        ),
    }


# ---------------------------------------------------------------------------
# Rozmiary rekordów (reguły AWS: nazwa atrybutu + wartość, +100 B narzutu na element)
# ---------------------------------------------------------------------------
def _ddb_str(name: str, value: str) -> int:
    return len(name.encode()) + len(value.encode())


def _ddb_num(name: str, value: int) -> int:
    digits = str(abs(int(value))).strip("0") or "0"
    return len(name.encode()) + math.ceil(len(digits) / 2) + 1


@dataclass(frozen=True)
class Workload:
    x_semantic: float = 0.25  # X - duplikaty semantyczne odrzucone
    y_full: float = 0.25  # Y - duplikaty binarne odrzucone
    z_substituted: float = 0.0  # Z - bliskie duplikaty lepszej jakości (podmiana)
    avg_file_mb: float = 2.5
    file_name_len: int = 23  # np. IMG_20260101_123456.jpg
    width: int = 4032
    height: int = 3024
    similar_chunk_hit: float = 0.0
    z_size_ratio: float = 1.0  # rozmiar nowej wersji / rozmiar zastępowanej
    bucket_name_len: int = 40  # nazwa zasobnika nadana przez CDK (założenie)
    sequencer_len: int = 18  # pole sequencer powiadomienia S3
    source: str = "scenariusz"  # "scenariusz" albo "zmierzone: <plik>"

    @property
    def w_new(self) -> float:
        rest = 1.0 - self.x_semantic - self.y_full - self.z_substituted
        if rest < -1e-9:
            raise ValueError("X + Y + Z nie może przekraczać 1,0")
        return max(0.0, rest)

    @property
    def r_storage(self) -> float:
        """Odsetek wolumenu wejściowego, który nie zajmuje S3 (X + Y + Z / ratio)."""
        if self.z_size_ratio <= 0:
            raise ValueError("z_size_ratio musi być dodatni")
        return self.x_semantic + self.y_full + self.z_substituted / self.z_size_ratio

    @property
    def files_per_gb(self) -> float:
        return 1024.0 / self.avg_file_mb

    def shares(self) -> dict[str, float]:
        return {
            "new": self.w_new,
            "exact": self.y_full,
            "similar": self.x_semantic,
            "substituted": self.z_substituted,
        }

    # --- rozmiary ---
    def _name(self) -> str:
        return "x" * self.file_name_len

    def ddb_file_item_bytes(self) -> int:
        fn = self._name()
        size_bytes = int(self.avg_file_mb * 1024 * 1024)
        return (
            _ddb_str("PK", "FILE#" + fn)
            + _ddb_str("SK", "META")
            + _ddb_str("S3Key", "payloads/" + fn)
            + _ddb_num("Width", self.width)
            + _ddb_num("Height", self.height)
            + _ddb_num("SizeBytes", size_bytes)
            + _ddb_str("ChunkHash", "h" * 64)
            + _ddb_str("FullHash", "h" * 64)
        )

    def ddb_chunk_item_bytes(self) -> int:
        fn = self._name()
        return (
            _ddb_str("PK", "CHUNK#" + "h" * 64)
            + _ddb_str("SK", "FULL#" + "h" * 64)
            + _ddb_str("S3Key", "payloads/" + fn)
            + _ddb_str("FileName", fn)
        )

    def idempotency_key(self) -> str:
        """<bucket>/incoming/<plik>/<sequencer> (lambdafn.ObjectEvent.IdempotencyKey)."""
        return (
            "b" * self.bucket_name_len
            + "/incoming/"
            + self._name()
            + "/"
            + "0" * self.sequencer_len
        )

    def ddb_event_item_bytes(self) -> int:
        """Rekord EVENT#<klucz>/EVENT po Complete (storage.IdempotencyStore)."""
        return (
            _ddb_str("PK", "EVENT#" + self.idempotency_key())
            + _ddb_str("SK", "EVENT")
            + _ddb_str("Status", "DONE")
            + _ddb_num("LeaseUntil", 1_797_000_000)
            + _ddb_num("ExpiresAt", 1_797_000_000)
        )

    def json_bytes(self, scenario: str) -> int:
        fn = self._name()
        rec = {
            "id": fn,
            "file_name": fn,
            "width": self.width,
            "height": self.height,
            "size_bytes": int(self.avg_file_mb * 1024 * 1024),
            "chunk_hash": "h" * 64,
        }
        if scenario == "exact":
            rec["full_hash"] = "h" * 64
        rec["soft_dedup"] = scenario in ("exact", "similar")
        rec["replace_existing"] = scenario == "substituted"
        if scenario in ("new", "similar", "substituted"):
            rec["quality_score"] = 0.8734512
            rec["semantic_distance"] = 0.1234567
        if scenario in ("similar", "substituted"):
            rec["existing_image_key"] = fn
        return len(json.dumps(rec, separators=(",", ":")))

    def avg_json_bytes_stored(self) -> float:
        """Średni przyrost JSON w S3 na plik (podmiana usuwa stary JSON -> przyrost ~0)."""
        s = self.shares()
        return (
            s["new"] * self.json_bytes("new")
            + s["exact"] * self.json_bytes("exact")
            + s["similar"] * self.json_bytes("similar")
        )


@dataclass(frozen=True)
class Infra:
    backend: str = "aurora_pause"
    # --- Lambda (deploy/dedup_stack/config.py; czasy: LOCAL_MEDIANS_MS) ---
    gw_memory_mb: int = 512
    ai_memory_mb: int = 3008
    gw_arch: str = "arm64"
    ai_arch: str = "x86_64"
    # Mediany lokalne są dolną granicą czasu w Lambdzie: nie obejmują GetObject
    # z S3 (CLI czytało plik z dysku) ani żądań HTTPS Data API (resolve_ms to
    # jedno połączenie psycopg); ASSUMPTION_SWEEP mnoży je x2 i x4.
    gw_binary_ms: float = LOCAL_MEDIANS_MS["chunk"]
    gw_full_hash_ms: float = LOCAL_MEDIANS_MS["full_hash"]
    gw_final_ms: float = LOCAL_MEDIANS_MS["upload"]
    gw_retire_ms: float = LOCAL_MEDIANS_MS["retire"]
    ai_ms: float = AI_MS_LOCAL
    ai_cold_start_share: float = 0.0  # udział wywołań z zimnym startem (założenie)
    ai_init_ms: float = RIE_INIT_MS_MEDIAN
    msgs_per_invocation: float = 1.0  # średnia liczba wiadomości w paczce ESM
    # --- SQS ---
    # wiadomości na ReceiveMessage / DeleteMessageBatch
    sqs_msgs_per_receive: float = 1.0
    sqs_empty_receives_month: float = 0.0  # puste odbiory long-pollingu (założenie: 0)
    # --- logi, obraz, alarmy, sekret ---
    log_bytes_per_message: float = 1024.0  # założenie
    log_retention_days: float = 14.0
    ecr_image_gb: float = ECR_IMAGE_BYTES_MEASURED / GIB
    n_alarms: int = 3  # alarmy głębokości trzech DLQ
    n_secrets: int = 1  # sekret bazy (warianty Aurora)
    secrets_api_per_file: float = 0.0  # odczyty sekretu poza Data API (założenie)
    idempotency_ttl_days: float = 14.0  # constants.IdempotencyTTL
    # --- indeks wektorowy ---
    embedding_dims: int = 512  # SSCD disc_mixup
    vector_chars_per_dim: float = 12.0  # "%.8f," z db.to_vector_literal (górna granica)
    data_api_overhead_bytes: float = 1024.0  # ARN-y, SQL, transactionId (założenie)
    s3v_metadata_bytes: int = 21  # {"quality_score": float}
    s3v_put_batch: int = 1
    pg_bytes_per_vector: int = 4608  # wiersz + HNSW + B-tree (szacunek)
    pg_bytes_per_decision: int = 256  # wiersz dedup_decisions + klucz główny (szacunek)
    pg_io_per_statement: float = 1.0  # Aurora Standard: I/O na instrukcję (szacunek)
    aurora_active_acu: float = 1.0
    ingest_files_per_hour: float = 3600.0
    aurora_pause_bursts_month: float = 0.0  # wybudzenia z pauzy w miesiącu (założenie)
    aurora_pause_after_s: float = 300.0  # SecondsUntilAutoPause (minimum)
    aurora_min_acu: float = 0.5
    proxy_min_billed_acu: float = 0.0  # minimum 8 ACU niepotwierdzone w cenniku
    vpc_endpoints: int = 2  # SQS + Secrets Manager (interfejsowe)
    vpc_azs: int = 2  # deploy/dedup_stack/database.py: max_azs=2
    # wiadomość wynikowa SQS przez endpoint (założenie)
    vpce_bytes_per_file: float = 2048.0
    ddb_free_tier: bool = False

    def s3v_vector_bytes(self, file_name_len: int) -> int:
        return self.embedding_dims * 4 + file_name_len + self.s3v_metadata_bytes

    @property
    def min_acu(self) -> float:
        if self.backend in ("aurora_min", "aurora_proxy"):
            return self.aurora_min_acu
        return 0.0

    @property
    def uses_data_api(self) -> bool:
        return self.backend in ("aurora_pause", "aurora_min")


def data_api_units(payload_bytes: float, unit_kb: float = 32.0) -> int:
    """Liczba żądań rozliczeniowych Data API dla jednego wywołania (jednostki 32 KB)."""
    return max(1, math.ceil(payload_bytes / (unit_kb * 1024.0)))


def vector_request_bytes(infra: Infra) -> float:
    """Ładunek żądania z literałem wektora '[v1,...,vn]' i stałym narzutem."""
    return (
        infra.embedding_dims * infra.vector_chars_per_dim
        + 2
        + infra.data_api_overhead_bytes
    )


def data_api_billed_requests(sc: Scenario, infra: Infra, p: Pricing) -> float:
    """Żądania Data API po przeliczeniu ładunku na jednostki 32 KB."""
    vec_units = data_api_units(vector_request_bytes(infra), p.data_api_unit_kb)
    plain_units = data_api_units(infra.data_api_overhead_bytes, p.data_api_unit_kb)
    return (
        sc.data_api_vector * vec_units
        + (sc.data_api - sc.data_api_vector) * plain_units
    )


def s3_ai_gets(avg_file_mb: float) -> float:
    """GetObject w ai-worker-fn: s3transfer pobiera plik >= 8 MiB w częściach po 8 MiB."""
    return 1.0 if avg_file_mb < 8.0 else float(math.ceil(avg_file_mb / 8.0))


# ---------------------------------------------------------------------------
# Koszty jednostkowe
# ---------------------------------------------------------------------------
def lambda_gb_seconds(sc: Scenario, infra: Infra) -> tuple[float, float]:
    """(GB-s gateway-fn, GB-s ai-worker-fn) na jeden plik o wyniku sc."""
    gw_ms = sc.gw_binary * (infra.gw_binary_ms + sc.chunk_hit * infra.gw_full_hash_ms)
    gw_ms += sc.gw_final * infra.gw_final_ms
    if sc.key == "substituted":
        gw_ms += infra.gw_retire_ms
    ai_ms = sc.ai_calls * (infra.ai_ms + infra.ai_cold_start_share * infra.ai_init_ms)
    return (
        gw_ms / 1000.0 * infra.gw_memory_mb / 1024.0,
        ai_ms / 1000.0 * infra.ai_memory_mb / 1024.0,
    )


def sqs_requests(sc: Scenario, infra: Infra) -> float:
    """SendMessage + ReceiveMessage + DeleteMessage(Batch) na trzech kolejkach."""
    per_msg = 1.0 + 2.0 / max(1.0, infra.sqs_msgs_per_receive)
    return sc.sqs_messages * per_msg


COST_CATEGORIES = (
    "s3_api",
    "dynamodb_api",
    "sqs",
    "lambda_gateway",
    "lambda_ai",
    "data_api",
    "aurora_io",
    "aurora_acu",
    "rds_proxy",
    "s3_vectors",
    "vpc_endpoint_gb",
    "logs",
    "secrets_api",
    "ddb_events",
)
CATEGORY_NAMES = {
    "s3_api": "S3 (żądania)",
    "dynamodb_api": "DynamoDB (żądania)",
    "sqs": "SQS",
    "lambda_gateway": "Lambda gateway-fn",
    "lambda_ai": "Lambda ai-worker-fn",
    "data_api": "RDS Data API",
    "aurora_io": "Aurora I/O",
    "aurora_acu": "Aurora ACU (aktywność)",
    "rds_proxy": "RDS Proxy (aktywność)",
    "s3_vectors": "S3 Vectors (żądania)",
    "vpc_endpoint_gb": "punkty końcowe VPC (GB)",
    "logs": "CloudWatch Logs",
    "secrets_api": "Secrets Manager (żądania)",
    "ddb_events": "DynamoDB (rekordy EVENT#)",
}
FIXED_NAMES = {
    "ecr": "ECR (obraz ai-worker-fn)",
    "alarms": "CloudWatch (alarmy DLQ)",
    "sqs_empty_receives": "SQS (puste odbiory)",
    "secrets": "Secrets Manager (sekret)",
    "aurora_min_acu": "Aurora (minimum ACU)",
    "aurora_pause_tail": "Aurora (czas do pauzy)",
    "rds_proxy": "RDS Proxy (minimum)",
    "vpc_endpoints": "punkty końcowe VPC (godziny)",
}


def once_costs(
    sc: Scenario,
    wl: Workload,
    infra: Infra,
    p: Pricing,
    n_vectors: float = 0.0,
) -> dict[str, float]:
    """Jednorazowe koszty przetworzenia jednego pliku o wyniku sc, wg kategorii."""
    out = dict.fromkeys(COST_CATEGORIES, 0.0)
    extra_gets = sc.ai_calls * (s3_ai_gets(wl.avg_file_mb) - 1.0)
    out["s3_api"] = (
        sc.s3_tier1 * p.s3_put
        + (sc.s3_tier2 + extra_gets) * p.s3_get
        + sc.s3_delete * p.s3_delete
    )
    out["dynamodb_api"] = sc.ddb_reads * p.ddb_read + sc.ddb_writes * p.ddb_write
    out["sqs"] = sqs_requests(sc, infra) * p.sqs_req_per_m / 1e6
    gw_gbs, ai_gbs = lambda_gb_seconds(sc, infra)
    per_inv = p.lambda_req_per_m / 1e6 / max(1.0, infra.msgs_per_invocation)
    out["lambda_gateway"] = (
        gw_gbs * p.lambda_gbs(infra.gw_arch) + (sc.gw_binary + sc.gw_final) * per_inv
    )
    out["lambda_ai"] = ai_gbs * p.lambda_gbs(infra.ai_arch) + sc.ai_calls * per_inv
    log_gb = sc.invocations * infra.log_bytes_per_message / GIB
    out["logs"] = log_gb * p.logs_ingest_gb + log_gb * p.logs_storage_gb_month * (
        infra.log_retention_days / DAYS_PER_MONTH
    )
    event_gb = (wl.ddb_event_item_bytes() + p.ddb_item_overhead_bytes) / GIB
    out["ddb_events"] = (
        event_gb * p.ddb_storage_gb_month * infra.idempotency_ttl_days / DAYS_PER_MONTH
    )
    if infra.backend in AURORA_BACKENDS:
        if infra.uses_data_api:
            out["data_api"] = (
                data_api_billed_requests(sc, infra, p) * p.data_api_per_m / 1e6
            )
            out["secrets_api"] = (
                sc.ai_calls * infra.secrets_api_per_file * p.secret_api_per_10k / 1e4
            )
        out["aurora_io"] = (
            sc.pg_statements * infra.pg_io_per_statement * p.aurora_io_per_m / 1e6
        )
        active_h = sc.ai_calls / infra.ingest_files_per_hour
        extra_acu = max(0.0, infra.aurora_active_acu - infra.min_acu)
        out["aurora_acu"] = extra_acu * active_h * p.aurora_acu_hour
        if infra.backend == "aurora_proxy":
            floor = max(infra.min_acu, infra.proxy_min_billed_acu)
            extra_proxy = max(0.0, max(infra.aurora_active_acu, floor) - floor)
            out["rds_proxy"] = extra_proxy * active_h * p.proxy_acu_hour
            out["vpc_endpoint_gb"] = (
                sc.ai_calls * infra.vpce_bytes_per_file / GIB * p.vpce_gb
            )
    elif infra.backend == "s3vectors":
        vec_bytes = infra.s3v_vector_bytes(wl.file_name_len)
        b = max(1, infra.s3v_put_batch)
        put_bytes = max(p.s3v_put_min_kb * 1024, b * vec_bytes) / b
        out["s3_vectors"] = (
            sc.s3v_query * p.s3v_query_per_m / 1e6
            + sc.s3v_query * p.s3v_processed_cost_per_query(n_vectors, vec_bytes)
            + sc.s3v_put * put_bytes / GIB * p.s3v_put_per_gb
            + sc.s3v_delete * p.s3v_other_per_1k / 1000.0
        )
    else:
        raise ValueError(infra.backend)
    return out


def fixed_month_costs(
    infra: Infra, p: Pricing, active: bool = False
) -> dict[str, float]:
    """Miesięczne koszty stałe; active - miesiąc z napływem plików (wybudzenia Aurory)."""
    h = p.hours_per_month
    out = {
        "ecr": infra.ecr_image_gb * p.ecr_gb_month,
        "alarms": infra.n_alarms * p.alarm_month,
        "sqs_empty_receives": infra.sqs_empty_receives_month * p.sqs_req_per_m / 1e6,
        "secrets": 0.0,
        "aurora_min_acu": 0.0,
        "aurora_pause_tail": 0.0,
        "rds_proxy": 0.0,
        "vpc_endpoints": 0.0,
    }
    if infra.backend in AURORA_BACKENDS:
        out["secrets"] = infra.n_secrets * p.secret_month
        out["aurora_min_acu"] = infra.min_acu * h * p.aurora_acu_hour
        if infra.backend == "aurora_pause" and active:
            out["aurora_pause_tail"] = (
                infra.aurora_pause_bursts_month
                * infra.aurora_pause_after_s
                / 3600.0
                * infra.aurora_active_acu
                * p.aurora_acu_hour
            )
        if infra.backend == "aurora_proxy":
            floor = max(infra.min_acu, infra.proxy_min_billed_acu)
            out["rds_proxy"] = floor * h * p.proxy_acu_hour
            out["vpc_endpoints"] = infra.vpc_endpoints * infra.vpc_azs * h * p.vpce_hour
    return out


def per_file_once(
    wl: Workload, infra: Infra, p: Pricing, n_vectors: float = 0.0
) -> dict[str, float]:
    """Średni koszt jednorazowy na plik (ważony udziałami wyników), wg kategorii."""
    sc = build_scenarios(wl.similar_chunk_hit)
    out = dict.fromkeys(COST_CATEGORIES, 0.0)
    for k, share in wl.shares().items():
        for cat, val in once_costs(sc[k], wl, infra, p, n_vectors).items():
            out[cat] += share * val
    return out


# ---------------------------------------------------------------------------
# Symulacja miesiąc po miesiącu
# ---------------------------------------------------------------------------
def simulate(
    volumes_gb: list[float], wl: Workload, infra: Infra, p: Pricing
) -> list[dict]:
    """
    volumes_gb[m] - wolumen wgrany na początku miesiąca m+1.
    Zwraca listę miesięcznych zapisów z kosztami baseline i narzędzia.
    """
    sc = build_scenarios(wl.similar_chunk_hit)
    shares = wl.shares()
    fpg = wl.files_per_gb
    ddb_unique_bytes = (
        wl.ddb_file_item_bytes()
        + wl.ddb_chunk_item_bytes()
        + 2 * p.ddb_item_overhead_bytes
    )
    vec_bytes = infra.s3v_vector_bytes(wl.file_name_len)

    base_gb = tool_payload_gb = json_gb = ddb_gb = 0.0
    n_vectors = n_decisions = 0.0
    cum = 0.0
    ledger = []
    for m, v in enumerate(volumes_gb, start=1):
        files = v * fpg
        cnt = {k: files * s for k, s in shares.items()}
        n_start = n_vectors
        n_vectors += cnt["new"]  # podmiana aktualizuje wiersz w miejscu
        n_decisions += cnt["new"] + cnt["similar"] + cnt["substituted"]
        n_avg = (n_start + n_vectors) / 2.0

        once = dict.fromkeys(COST_CATEGORIES, 0.0)
        for k in sc:
            if cnt[k] == 0:
                continue
            for cat, val in once_costs(sc[k], wl, infra, p, n_avg).items():
                once[cat] += cnt[k] * val
        fixed = fixed_month_costs(infra, p, active=files > 0)

        base_once = files * p.s3_put
        base_gb += v
        tool_payload_gb += v * (1.0 - wl.r_storage)
        json_gb += files * wl.avg_json_bytes_stored() / GIB
        ddb_gb += cnt["new"] * ddb_unique_bytes / GIB

        if infra.backend == "s3vectors":
            vec_storage = n_vectors * vec_bytes / GIB * p.s3v_storage_gb_month
        else:
            pg_gb = (
                n_vectors * infra.pg_bytes_per_vector
                + n_decisions * infra.pg_bytes_per_decision
            ) / GIB
            vec_storage = pg_gb * p.aurora_storage_gb_month

        base_storage = p.s3_storage_cost(base_gb)
        tool_s3 = p.s3_storage_cost(tool_payload_gb + json_gb)
        free_ddb = p.ddb_free_storage_gb if infra.ddb_free_tier else 0.0
        tool_ddb = max(0.0, ddb_gb - free_ddb) * p.ddb_storage_gb_month
        fixed_total = sum(fixed.values())

        tool_once = sum(once.values())
        tool_rec = tool_s3 + tool_ddb + vec_storage + fixed_total
        net_once = base_once - tool_once
        net_rec = base_storage - tool_rec
        cum_start = cum + net_once
        cum = cum_start + net_rec
        row = {
            "month": m,
            "volume_gb": v,
            "files": files,
            "base_once": base_once,
            "base_rec": base_storage,
            "tool_once": tool_once,
            "tool_s3": tool_s3,
            "tool_ddb": tool_ddb,
            "vec_storage": vec_storage,
            "fixed": fixed_total,
            "tool_rec": tool_rec,
            "net_once": net_once,
            "net_rec": net_rec,
            "net_month": net_once + net_rec,
            "cum_start": cum_start,
            "cum": cum,
            "ddb_gb": ddb_gb,
            "json_gb": json_gb,
            "n_vectors": n_vectors,
            "n_decisions": n_decisions,
            "base_gb": base_gb,
            "tool_payload_gb": tool_payload_gb,
        }
        row.update({f"once_{k}": val for k, val in once.items()})
        row.update({f"fixed_{k}": val for k, val in fixed.items()})
        ledger.append(row)
    return ledger


def payback_months(ledger: list[dict]) -> float:
    """Ułamkowy miesiąc, w którym skumulowany wynik przechodzi przez zero (inf - nigdy)."""
    prev = 0.0
    for row in ledger:
        start = prev + row["net_once"]
        if start >= 0:
            return row["month"] - 1.0
        if row["net_rec"] > 0 and start + row["net_rec"] >= 0:
            return row["month"] - 1.0 + (-start) / row["net_rec"]
        prev = row["cum"]
    return math.inf


def _bisect(
    f, lo: float = 1e-3, hi: float = 1e6, iters: int = 80, grid: int = 120
) -> float:
    """Najmniejsze x z [lo, hi], dla którego f(x) >= 0 (0.0 oznacza: każdy dodatni wolumen).

    f nie musi być monotoniczna (S3 Vectors: opłata za przeszukane dane rośnie
    z rozmiarem indeksu), więc pierwszy przedział ze zmianą znaku jest szukany
    na siatce logarytmicznej, a dopiero potem zawężany bisekcją.
    """
    if f(lo) >= 0:
        return 0.0
    ratio = (hi / lo) ** (1.0 / grid)
    prev = lo
    for step in range(1, grid + 1):
        x = lo * ratio**step
        if f(x) >= 0:
            lo, hi = prev, x
            break
        prev = x
    else:
        return math.inf
    for _ in range(iters):
        mid = (lo + hi) / 2
        if f(mid) >= 0:
            hi = mid
        else:
            lo = mid
    return hi


def static_breakeven_volume(months: int, wl, infra, p) -> float:
    return _bisect(
        lambda v: simulate([v] + [0.0] * (months - 1), wl, infra, p)[-1]["cum"]
    )


def static_viability_volume(wl, infra, p) -> float:
    """Minimalny zbiór, przy którym miesięczne utrzymanie po wgraniu jest na plus."""
    return _bisect(lambda v: simulate([v, 0.0], wl, infra, p)[-1]["net_rec"])


def continuous_breakeven_monthly(months: int, wl, infra, p) -> float:
    return _bisect(lambda v: simulate([v] * months, wl, infra, p)[-1]["cum"])


# ---------------------------------------------------------------------------
# Wzory zamknięte (warianty Aurora, płaska stawka S3, bez free tier i wybudzeń)
# ---------------------------------------------------------------------------
def closed_form(wl: Workload, infra: Infra, p: Pricing) -> dict:
    """I [$/GB], S [$/GB-mies.], F [$/mies.] oraz progi V_min, V_A, v_B."""
    if infra.backend not in AURORA_BACKENDS:
        raise ValueError("wzory zamknięte dotyczą wariantów Aurora (koszt liniowy)")
    fpg = wl.files_per_gb
    sh = wl.shares()
    c_s3 = p.s3_tiers[0][1]
    once_per_file = sum(per_file_once(wl, infra, p).values())
    c_tool = fpg * once_per_file
    c_base = fpg * p.s3_put
    i = c_tool - c_base
    ddb_unique = (
        wl.ddb_file_item_bytes()
        + wl.ddb_chunk_item_bytes()
        + 2 * p.ddb_item_overhead_bytes
    )
    h_json = fpg * wl.avg_json_bytes_stored() / GIB
    h_ddb = fpg * sh["new"] * ddb_unique / GIB
    decided = sh["new"] + sh["similar"] + sh["substituted"]
    h_pg = (
        fpg
        * (
            sh["new"] * infra.pg_bytes_per_vector
            + decided * infra.pg_bytes_per_decision
        )
        / GIB
    )
    gross = wl.r_storage * c_s3
    maint = (
        h_json * c_s3
        + h_ddb * p.ddb_storage_gb_month
        + h_pg * p.aurora_storage_gb_month
    )
    s = gross - maint
    F = sum(fixed_month_costs(infra, p, active=False).values())
    out = {
        "c_s3": c_s3,
        "once_per_file": once_per_file,
        "c_tool": c_tool,
        "c_base": c_base,
        "i": i,
        "h_json": h_json,
        "h_ddb": h_ddb,
        "h_pg": h_pg,
        "gross": gross,
        "maint": maint,
        "s": s,
        "F": F,
    }
    out["V_min"] = (F / s) if s > 0 else math.inf
    out["V_A"] = {
        M: (M * F / (M * s - i)) if M * s - i > 0 else math.inf for M in HORIZONS
    }
    out["v_B"] = {
        M: (F / (s * (M + 1) / 2 - i)) if s * (M + 1) / 2 - i > 0 else math.inf
        for M in HORIZONS
    }
    return out


def payback_closed_form(volume_gb: float, cf: dict) -> float:
    """T_A = V I / (V S - F) dla wsadu V wgranego w pierwszym miesiącu."""
    denom = volume_gb * cf["s"] - cf["F"]
    return volume_gb * cf["i"] / denom if denom > 0 else math.inf


# ---------------------------------------------------------------------------
# Raport terminalowy
# ---------------------------------------------------------------------------
def fmt_money(x: float, d: int = 4) -> str:
    return "nigdy" if math.isinf(x) else f"${x:,.{d}f}"


def fmt_gb(x: float) -> str:
    if math.isinf(x):
        return "nieosiągalny"
    if x == 0.0:
        return ">0 GB (każdy)"
    return f"{x:,.2f} GB"


def fmt_cell(x: float, dec: int = 0) -> str:
    if math.isinf(x):
        return "∞"
    if x == 0.0:
        return ">0 (każdy)"
    return f"{x:,.{dec}f}"


def fmt_months(x: float) -> str:
    if math.isinf(x):
        return "nigdy (w horyzoncie)"
    return f"{x:,.2f} mies. (~{x * DAYS_PER_MONTH:,.1f} dni)"


def cost_per_1000_rows(
    wl: Workload, infra: Infra, p: Pricing, dataset_gb: float
) -> list[dict]:
    """Koszt jednorazowy na 1000 plików wg wariantu i kategorii (miesiąc 1 wariantu A)."""
    rows = []
    for b in BACKENDS:
        inf = replace(infra, backend=b)
        led = simulate([dataset_gb], wl, inf, p)[0]
        files = led["files"]
        row: dict = {"backend": b, "region": p.region, "ai_memory_mb": inf.ai_memory_mb}
        for cat in COST_CATEGORIES:
            row[cat] = round(led[f"once_{cat}"] / files * 1000.0, 8)
        row["total_tool"] = round(led["tool_once"] / files * 1000.0, 8)
        row["baseline_put"] = round(p.s3_put * 1000.0, 8)
        row["fixed_month"] = round(led["fixed"], 6)
        rows.append(row)
    return rows


def print_report(args, wl: Workload, base_infra: Infra, p: Pricing) -> None:
    sc = build_scenarios(wl.similar_chunk_hit)
    inf = base_infra
    line = "=" * 108
    sub = "-" * 108
    print(line)
    print(
        " RAPORT FINOPS: architektura docelowa s3-dedup-engine w AWS"
        f" | cennik {p.region} z dnia {PRICING_DATE}"
    )
    print(line)

    # [1] Parametry
    print(f"\n[1] PARAMETRY ({wl.source})")
    print(f"    X (semantyczne, odrzucone)    : {wl.x_semantic:.2%}")
    print(f"    Y (binarne 1:1, odrzucone)    : {wl.y_full:.2%}")
    print(f"    Z (podmiana lepszą jakością)  : {wl.z_substituted:.2%}")
    print(f"    Nowe unikalne (1-X-Y-Z)       : {wl.w_new:.2%}")
    print(
        f"    R_s = X+Y+Z/ratio             : {wl.r_storage:.2%} (ratio {wl.z_size_ratio:.3f})"
    )
    print(
        f"    Średni plik                   : {wl.avg_file_mb:.2f} MB -> {wl.files_per_gb:,.1f} plików/GB"
    )
    print(f"    gateway-fn                    : {inf.gw_memory_mb} MB, {inf.gw_arch}")
    print(f"    ai-worker-fn                  : {inf.ai_memory_mb} MB, {inf.ai_arch}")
    print(
        f"    Czasy [ms] (dolna granica)    : etap binarny {inf.gw_binary_ms:.1f}"
        f" (+ pełny skrót {inf.gw_full_hash_ms:.1f}), zapisy końcowe {inf.gw_final_ms:.1f}"
        f" (+ podmiana {inf.gw_retire_ms:.1f}), ai-worker-fn {inf.ai_ms:.1f}"
    )
    print(
        f"    Wiadomości na wywołanie/odbiór: {inf.msgs_per_invocation:g} / {inf.sqs_msgs_per_receive:g};"
        f" puste odbiory SQS: {inf.sqs_empty_receives_month:g}/mies. (założenie)"
    )
    print(
        f"    Zimne starty ai-worker-fn     : {inf.ai_cold_start_share:.2%} x {inf.ai_init_ms:.0f} ms"
    )
    print(
        f"    Logi                          : {inf.log_bytes_per_message:.0f} B/wiadomość,"
        f" retencja {inf.log_retention_days:.0f} dni"
    )
    print(f"    Obraz ECR                     : {inf.ecr_image_gb:.3f} GiB")
    print(
        f"    DynamoDB free tier 25 GB      : {'tak' if inf.ddb_free_tier else 'nie'}"
    )

    # [2] Scenariusze
    print("\n[2] WYWOŁANIA NA JEDEN PLIK (wg kodu handlerów Lambda)")
    print(
        f"    {'Wynik':<34}{'PUT':>4}{'COPY':>5}{'GET':>4}{'HEAD':>5}{'DEL':>4}{'DDB R':>6}"
        f"{'DDB W':>6}{'SQS msg':>8}{'SQS req':>8}{'λ gw':>5}{'λ ai':>5}{'DataAPI':>8}{'SQL':>4}"
    )
    for s in sc.values():
        gets = s.s3_get + (s3_ai_gets(wl.avg_file_mb) - 1) * s.ai_calls
        print(
            f"    {s.name:<34}{s.s3_put:>4.0f}{s.s3_copy:>5.0f}{gets:>4.0f}{s.s3_head:>5.0f}"
            f"{s.s3_delete:>4.0f}{s.ddb_reads:>6.2f}{s.ddb_writes:>6.0f}{s.sqs_messages:>8.0f}"
            f"{sqs_requests(s, inf):>8.0f}{s.gw_binary + s.gw_final:>5.0f}{s.ai_calls:>5.0f}"
            f"{s.data_api:>8.0f}{s.pg_statements:>4.0f}"
        )
    print(f"    {'Baseline: bezpośredni PutObject':<34}{1:>4}")

    # [3] Koszt na 1000 plików
    V = args.dataset_gb
    print(
        "\n[3] KOSZT JEDNORAZOWY NA 1000 PLIKÓW [USD] (mieszanka wyników, miesiąc 1 wariantu A)"
    )
    rows = cost_per_1000_rows(wl, inf, p, V)
    print(f"    {'Kategoria':<30}" + "".join(f"{b:>15}" for b in BACKENDS))
    for cat in COST_CATEGORIES:
        if all(r[cat] == 0 for r in rows):
            continue
        print(
            f"    {CATEGORY_NAMES[cat]:<30}" + "".join(f"{r[cat]:>15.6f}" for r in rows)
        )
    print(
        f"    {'RAZEM narzędzie':<30}"
        + "".join(f"{r['total_tool']:>15.6f}" for r in rows)
    )
    print(
        f"    {'Baseline (1 PutObject)':<30}"
        + "".join(f"{r['baseline_put']:>15.6f}" for r in rows)
    )
    print("    Na 1000 plików jednego wyniku (aurora_pause):")
    for k in OUTCOMES:
        c = sum(once_costs(sc[k], wl, replace(inf, backend="aurora_pause"), p).values())
        print(f"      {sc[k].name:<34}: {c * 1000:.6f}")

    # [4] Rekordy
    print("\n[4] REKORDY PRZECHOWYWANE")
    fi, ci = wl.ddb_file_item_bytes(), wl.ddb_chunk_item_bytes()
    ei = wl.ddb_event_item_bytes()
    print(f"    DynamoDB FILE#<nazwa>/META               : {fi} B + 100 B narzutu")
    print(f"    DynamoDB CHUNK#<sha256>/FULL#<sha256>    : {ci} B + 100 B narzutu")
    print(f"    DynamoDB EVENT#<klucz>/EVENT (TTL 14 dni): {ei} B + 100 B narzutu")
    for k in OUTCOMES:
        print(f"    S3 metadata/<plik>.json ({sc[k].name:<34}): {wl.json_bytes(k)} B")
    print(
        f"    Wektor S3 Vectors                        : {inf.s3v_vector_bytes(wl.file_name_len)} B"
    )
    print(f"    Wektor w Aurora (wiersz + HNSW, szacunek): {inf.pg_bytes_per_vector} B")
    print(
        f"    Wiersz dedup_decisions (szacunek)        : {inf.pg_bytes_per_decision} B"
    )
    vb = vector_request_bytes(inf)
    print(
        f"    Ładunek żądania Data API z wektorem      : {vb:.0f} B ->"
        f" {data_api_units(vb, p.data_api_unit_kb)} jedn. po 32 KB"
    )

    # [5] Koszty stałe
    print("\n[5] KOSZTY STAŁE [USD/mies.] (miesiąc bez ruchu)")
    fixed_by_b = {b: fixed_month_costs(replace(inf, backend=b), p) for b in BACKENDS}
    print(f"    {'Składnik':<30}" + "".join(f"{b:>15}" for b in BACKENDS))
    for key, name in FIXED_NAMES.items():
        if all(fixed_by_b[b][key] == 0 for b in BACKENDS):
            continue
        print(
            f"    {name:<30}"
            + "".join(f"{fixed_by_b[b][key]:>15.4f}" for b in BACKENDS)
        )
    print(
        f"    {'RAZEM':<30}"
        + "".join(f"{sum(fixed_by_b[b].values()):>15.4f}" for b in BACKENDS)
    )

    # [6] Wariant A
    print("\n" + sub)
    print(f" [6] WARIANT A: zbiór {V:,.0f} GB wgrany raz, potem nic nie przybywa")
    print(sub)
    print(
        f"    {'Wariant indeksu':<58}{'mies. 1 (jedn.)':>16}{'utrzym./mies.':>14}{'zwrot':>26}{'V_min':>16}"
    )
    for b in BACKENDS:
        inf_b = replace(inf, backend=b)
        led = simulate([V] + [0.0] * 119, wl, inf_b, p)
        print(
            f"    {BACKEND_NAMES[b]:<58}{fmt_money(led[0]['tool_once'], 2):>16}"
            f"{fmt_money(led[1]['tool_rec'], 2):>14}{fmt_months(payback_months(led)):>26}"
            f"{fmt_gb(static_viability_volume(wl, inf_b, p)):>16}"
        )
    print(
        f"    Baseline: PutObject {fmt_money(V * wl.files_per_gb * p.s3_put, 2)},"
        f" S3 {fmt_money(p.s3_storage_cost(V), 2)}/mies."
    )
    print(
        "\n    Minimalny jednorazowy zbiór V [GB], aby po M miesiącach wyjść na zero:"
    )
    print(
        f"    {'Wariant indeksu':<58}"
        + "".join(f"{'M=' + str(M):>11}" for M in HORIZONS)
    )
    for b in BACKENDS:
        inf_b = replace(inf, backend=b)
        vals = [static_breakeven_volume(M, wl, inf_b, p) for M in HORIZONS]
        print(
            f"    {BACKEND_NAMES[b]:<58}"
            + "".join(f"{fmt_cell(x, 0):>11}" for x in vals)
        )

    # [7] Wariant B
    vm = args.monthly_gb
    print("\n" + sub)
    print(f" [7] WARIANT B: napływ {vm:,.0f} GB / mies.")
    print(sub)
    for b in BACKENDS:
        inf_b = replace(inf, backend=b)
        led = simulate([vm] * 120, wl, inf_b, p)
        first_pos = next((r["month"] for r in led if r["net_month"] > 0), math.inf)
        print(
            f"    {BACKEND_NAMES[b]:<58} zwrot: {fmt_months(payback_months(led)):<28}"
            f" pierwszy miesiąc na plus: {first_pos}"
        )
    print(
        "\n    Minimalny miesięczny napływ v [GB/mies.], aby po M miesiącach wyjść na zero:"
    )
    print(
        f"    {'Wariant indeksu':<58}"
        + "".join(f"{'M=' + str(M):>11}" for M in HORIZONS)
    )
    for b in BACKENDS:
        inf_b = replace(inf, backend=b)
        vals = [continuous_breakeven_monthly(M, wl, inf_b, p) for M in HORIZONS]
        print(
            f"    {BACKEND_NAMES[b]:<58}"
            + "".join(f"{fmt_cell(x, 1):>11}" for x in vals)
        )

    # [8] Wzory zamknięte
    flat = replace(p, s3_tiers=((math.inf, p.s3_tiers[0][1]),))
    print("\n[8] WZORY ZAMKNIĘTE (płaska stawka S3 pierwszego progu, bez wybudzeń)")
    for b in AURORA_BACKENDS:
        cf = closed_form(
            wl, replace(inf, backend=b, aurora_pause_bursts_month=0.0), flat
        )
        print(
            f"    {b:<13} I = {cf['i']:.6f} $/GB, S = {cf['s']:.6f} $/GB-mies.,"
            f" F = {cf['F']:.4f} $/mies., V_min = F/S = {fmt_gb(cf['V_min'])},"
            f" T_A(V) = V I/(V S - F) = {fmt_months(payback_closed_form(V, cf))}"
        )

    # [9] Pamięć ai-worker-fn
    print("\n[9] WRAŻLIWOŚĆ: PAMIĘĆ ai-worker-fn (czas trwania stały, mediana lokalna)")
    print(f"    {'MB':>6}" + "".join(f"{b + ' $/1000':>24}" for b in BACKENDS))
    for mem in SWEEP_MEMORY:
        r = cost_per_1000_rows(wl, replace(inf, ai_memory_mb=mem), p, V)
        print(f"    {mem:>6}" + "".join(f"{x['total_tool']:>24.6f}" for x in r))
    print(line)


# ---------------------------------------------------------------------------
# Parametry z przebiegu eval_meta
# ---------------------------------------------------------------------------
def load_eval_inputs(paths: list[str]) -> dict:
    """Łączy ``finops_inputs`` z jednego lub kilku plików summary.json (wagi = liczba plików)."""
    total = 0
    acc = {"x_semantic": 0.0, "y_full": 0.0, "z_substituted": 0.0, "avg_file_mb": 0.0}
    new_bytes = old_bytes = 0.0
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        inp = data.get("finops_inputs") or {}
        n = int(inp.get("files") or 0)
        if n <= 0:
            raise ValueError(f"{path}: brak finops_inputs")
        total += n
        for key in acc:
            acc[key] += float(inp[key]) * n
        replaced = int(inp.get("replaced_files") or 0)
        ratio = float(inp.get("z_size_ratio") or 1.0)
        new_bytes += replaced * ratio
        old_bytes += replaced
    out = {key: value / total for key, value in acc.items()}
    out["z_size_ratio"] = new_bytes / old_bytes if old_bytes > 0 else 1.0
    out["files"] = total
    out["source"] = "zmierzone: " + ", ".join(Path(p).parent.name for p in paths)
    return out


# ---------------------------------------------------------------------------
# Wrażliwość
# ---------------------------------------------------------------------------
SWEEP_R = [round(0.01 * i, 2) for i in range(1, 81)]
SWEEP_MEMORY = (1769, 3008, 10240)
SWEEP_HORIZON = 12
ASSUMPTION_SWEEP = (
    ("proxy_min_billed_acu", (0.0, 8.0)),
    ("log_bytes_per_message", (512.0, 1024.0, 4096.0)),
    ("msgs_per_invocation", (1.0, 10.0)),
    ("sqs_msgs_per_receive", (1.0, 10.0)),
    ("ai_cold_start_share", (0.0, 0.01)),
    ("aurora_pause_bursts_month", (0.0, 30.0)),
    # czasy Lambdy: mediany lokalne (dolna granica) x1, x2, x4
    ("ai_ms", tuple(round(AI_MS_LOCAL * k, 4) for k in (1, 2, 4))),
    ("gw_binary_ms", tuple(round(LOCAL_MEDIANS_MS["chunk"] * k, 4) for k in (1, 2, 4))),
    # aktywność Aurory: 2, 1 albo 0,5 s pracy bazy na plik
    ("ingest_files_per_hour", (1800.0, 3600.0, 7200.0)),
)


def _num(x: float) -> str:
    return "inf" if math.isinf(x) else f"{x:.6f}"


def sweep_r_rows(
    wl: Workload, infra: Infra, p: Pricing, horizon: int = SWEEP_HORIZON
) -> list[dict]:
    """V_min, V_A(horizon) i T_A (1000 GB) w funkcji R = X + Y (X = Y = R/2, Z = 0)."""
    rows = []
    for r in SWEEP_R:
        w = replace(wl, x_semantic=r / 2, y_full=r / 2, z_substituted=0.0)
        for b in BACKENDS:
            inf = replace(infra, backend=b)
            led = simulate([1000.0] + [0.0] * 119, w, inf, p)
            rows.append(
                {
                    "R": r,
                    "backend": b,
                    "V_min_gb": _num(static_viability_volume(w, inf, p)),
                    f"V_A_{horizon}_gb": _num(
                        static_breakeven_volume(horizon, w, inf, p)
                    ),
                    "T_A_months_1000gb": _num(payback_months(led)),
                }
            )
    return rows


def sweep_memory_rows(
    wl: Workload, infra: Infra, p: Pricing, dataset_gb: float, monthly_gb: float
) -> list[dict]:
    """Koszt na 1000 plików i czasy zwrotu w funkcji pamięci ai-worker-fn."""
    rows = []
    for mem in SWEEP_MEMORY:
        inf_m = replace(infra, ai_memory_mb=mem)
        per1000 = {
            r["backend"]: r for r in cost_per_1000_rows(wl, inf_m, p, dataset_gb)
        }
        for b in BACKENDS:
            inf = replace(inf_m, backend=b)
            led_a = simulate([dataset_gb] + [0.0] * 119, wl, inf, p)
            led_b = simulate([monthly_gb] * 120, wl, inf, p)
            rows.append(
                {
                    "ai_memory_mb": mem,
                    "backend": b,
                    "lambda_ai_per_1000": per1000[b]["lambda_ai"],
                    "tool_per_1000": per1000[b]["total_tool"],
                    "T_A_months": _num(payback_months(led_a)),
                    "T_B_months": _num(payback_months(led_b)),
                    "V_min_gb": _num(static_viability_volume(wl, inf, p)),
                }
            )
    return rows


def sweep_assumption_rows(
    wl: Workload, infra: Infra, p: Pricing, dataset_gb: float, monthly_gb: float
) -> list[dict]:
    """Wpływ założeń, których nie da się zmierzyć bez wdrożenia."""
    rows = []
    for name, values in ASSUMPTION_SWEEP:
        for value in values:
            inf_v = replace(infra, **{name: value})
            per1000 = {
                r["backend"]: r for r in cost_per_1000_rows(wl, inf_v, p, dataset_gb)
            }
            for b in BACKENDS:
                inf = replace(inf_v, backend=b)
                led_a = simulate([dataset_gb] + [0.0] * 119, wl, inf, p)
                led_b = simulate([monthly_gb] * 120, wl, inf, p)
                rows.append(
                    {
                        "parameter": name,
                        "value": value,
                        "backend": b,
                        "tool_per_1000": per1000[b]["total_tool"],
                        "fixed_month": round(
                            sum(fixed_month_costs(inf, p, active=True).values()), 6
                        ),
                        "T_A_months": _num(payback_months(led_a)),
                        "T_B_months": _num(payback_months(led_b)),
                    }
                )
    return rows


def ledger_rows(
    wl: Workload,
    infra: Infra,
    p: Pricing,
    dataset_gb: float,
    monthly_gb: float,
    months: int = 24,
) -> list[dict]:
    """Skumulowany wynik netto miesiąc po miesiącu dla wariantów A i B (dane W11)."""
    rows = []
    for b in BACKENDS:
        inf = replace(infra, backend=b)
        for variant, volumes in (
            ("A", [dataset_gb] + [0.0] * (months - 1)),
            ("B", [monthly_gb] * months),
        ):
            led = simulate(volumes, wl, inf, p)
            pb = _num(payback_months(led))
            rows.append(
                {
                    "variant": variant,
                    "backend": b,
                    "month": 0,
                    "cum_usd": 0.0,
                    "payback_months": pb,
                }
            )
            for row in led:
                rows.append(
                    {
                        "variant": variant,
                        "backend": b,
                        "month": row["month"],
                        "cum_usd": round(row["cum"], 6),
                        "payback_months": pb,
                    }
                )
    return rows


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields: list[str] = []
    for row in rows:
        for key in row:
            if key not in fields:
                fields.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


# ---------------------------------------------------------------------------
# Wykresy W11, W12, W13 (rysowane z CSV)
# ---------------------------------------------------------------------------
PLOT_COLORS = {
    "aurora_pause": "#1baf7a",
    "aurora_min": "#eda100",
    "aurora_proxy": "#8a5cc2",
    "s3vectors": "#eb6834",
}
PLOT_STYLES = {
    "aurora_pause": "-",
    "aurora_min": "--",
    "aurora_proxy": "-.",
    "s3vectors": ":",
}
PLOT_NAMES = {
    "aurora_pause": "Aurora, min. 0 ACU, Data API",
    "aurora_min": "Aurora, min. 0,5 ACU, Data API",
    "aurora_proxy": "Aurora, min. 0,5 ACU, RDS Proxy + VPC",
    "s3vectors": "Amazon S3 Vectors",
}
CATEGORY_COLORS = {
    "s3_api": "#2a78d6",
    "dynamodb_api": "#7fb0e8",
    "sqs": "#52514e",
    "lambda_gateway": "#a8a7a2",
    "lambda_ai": "#eb6834",
    "data_api": "#1baf7a",
    "aurora_io": "#8fd6b9",
    "aurora_acu": "#0f7a52",
    "rds_proxy": "#8a5cc2",
    "s3_vectors": "#eda100",
    "vpc_endpoint_gb": "#c9b3e6",
    "logs": "#e87ba4",
    "secrets_api": "#d9d8d4",
    "ddb_events": "#b9d4f2",
}
FIG_W11 = f"w11-wynik-skumulowany-{OUTPUT_TAG}"
FIG_W12 = f"w12-wolumen-progowy-{OUTPUT_TAG}"
FIG_W13 = f"w13-koszt-1000-plikow-{OUTPUT_TAG}"


def _pl(x: float, digits: int | None = None) -> str:
    text = f"{x:.{digits}f}" if digits is not None else f"{x:g}"
    return text.replace(".", ",").replace("-", "−")


def _pl_int(x: float) -> str:
    """Liczba całkowita z odstępem tysięcy (konwencja polska)."""
    return f"{x:,.0f}".replace(",", " ").replace("-", "−")


def _plot_style() -> None:
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "font.size": 9,
            "axes.labelsize": 9,
            "xtick.labelsize": 8.5,
            "ytick.labelsize": 8.5,
            "legend.fontsize": 8,
            "axes.edgecolor": "#52514e",
            "xtick.color": "#52514e",
            "ytick.color": "#52514e",
            "pdf.fonttype": 42,
        }
    )


def _save(fig, out_dir: Path, name: str) -> None:
    for ext in ("pdf", "png"):
        fig.savefig(
            out_dir / f"{name}.{ext}", dpi=300, bbox_inches="tight", facecolor="white"
        )


def plot_w11(
    csv_path: Path, out_dir: Path, dataset_gb: float, monthly_gb: float
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    _plot_style()
    rows = read_csv(csv_path)
    fig, axes = plt.subplots(1, 2, figsize=(155 / 25.4, 3.2))
    titles = {
        "A": f"wariant A: {_pl(dataset_gb, 0)} GB jednorazowo",
        "B": f"wariant B: {_pl(monthly_gb, 0)} GB/mies.",
    }
    for ax, variant in zip(axes, ("A", "B")):
        for b in BACKENDS:
            pts = [r for r in rows if r["variant"] == variant and r["backend"] == b]
            xs = [int(r["month"]) for r in pts]
            ys = [float(r["cum_usd"]) for r in pts]
            ax.plot(
                xs,
                ys,
                color=PLOT_COLORS[b],
                linestyle=PLOT_STYLES[b],
                lw=1.5,
                label=PLOT_NAMES[b],
            )
            pb = (
                math.inf
                if pts[0]["payback_months"] == "inf"
                else float(pts[0]["payback_months"])
            )
            if math.isfinite(pb) and pb <= max(xs):
                ax.plot(
                    [pb],
                    [0.0],
                    marker="o",
                    ms=5,
                    color=PLOT_COLORS[b],
                    mec="white",
                    mew=1.0,
                    zorder=5,
                )
        ax.axhline(0.0, color="#0b0b0b", lw=0.8)
        ax.set_xlabel("miesiąc")
        ax.set_title(titles[variant], fontsize=8.5, loc="left")
        ax.grid(True, color="#d9d8d4", lw=0.6)
        ax.spines[["top", "right"]].set_visible(False)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: _pl_int(v)))
    axes[0].set_ylabel("skumulowany wynik netto [USD]")
    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        ncol=2,
        fontsize=7.5,
        frameon=False,
        bbox_to_anchor=(0.5, -0.08),
    )
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    _save(fig, out_dir, FIG_W11)
    plt.close(fig)


def plot_w12(
    csv_path: Path, out_dir: Path, measured_r: float | None, r_label: str
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    _plot_style()
    rows = read_csv(csv_path)
    col = f"V_A_{SWEEP_HORIZON}_gb"
    fig, ax = plt.subplots(figsize=(155 / 25.4, 3.3))
    for b in BACKENDS:
        xs, ys = [], []
        for r in rows:
            if r["backend"] != b:
                continue
            v = math.inf if r[col] == "inf" else float(r[col])
            if 0.0 < v < math.inf:
                xs.append(float(r["R"]))
                ys.append(v)
        if xs:
            ax.plot(
                xs,
                ys,
                color=PLOT_COLORS[b],
                linestyle=PLOT_STYLES[b],
                lw=1.5,
                label=PLOT_NAMES[b],
            )
    if measured_r is not None:
        ax.axvline(measured_r, color="#0b0b0b", lw=1.0)
        ax.annotate(
            r_label,
            (measured_r, 0.97),
            xycoords=("data", "axes fraction"),
            xytext=(4, 0),
            textcoords="offset points",
            va="top",
            fontsize=8,
        )
    ax.set_yscale("log")
    ax.set_xlim(0, 0.8)
    ax.set_xlabel("łączny udział duplikatów R = X + Y")
    ax.set_ylabel(f"wolumen progowy V\n(zwrot w {SWEEP_HORIZON} mies.) [GB]")
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: _pl(round(v, 6))))
    ax.yaxis.set_major_formatter(
        FuncFormatter(lambda v, _p: _pl_int(v) if v >= 1 else _pl(round(v, 3)))
    )
    ax.grid(True, color="#d9d8d4", lw=0.6)
    ax.spines[["top", "right"]].set_visible(False)
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        ncol=2,
        fontsize=7.5,
        frameon=False,
        bbox_to_anchor=(0.5, -0.02),
    )
    fig.tight_layout(rect=(0, 0.14, 1, 1))
    _save(fig, out_dir, FIG_W12)
    plt.close(fig)


def plot_w13(csv_path: Path, out_dir: Path) -> None:
    """Skumulowane słupki: koszt jednorazowy na 1000 plików wg usługi i wariantu."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    _plot_style()
    rows = read_csv(csv_path)
    fig, ax = plt.subplots(figsize=(155 / 25.4, 3.6))
    ypos = list(range(len(rows)))[::-1]
    left = [0.0] * len(rows)
    for cat in COST_CATEGORIES:
        vals = [float(r[cat]) for r in rows]
        if all(v == 0 for v in vals):
            continue
        ax.barh(
            ypos,
            vals,
            left=left,
            color=CATEGORY_COLORS[cat],
            height=0.6,
            label=CATEGORY_NAMES[cat],
            edgecolor="white",
            lw=0.4,
        )
        left = [a + b for a, b in zip(left, vals)]
    base = float(rows[0]["baseline_put"])
    ax.axvline(
        base,
        color="#0b0b0b",
        lw=1.0,
        linestyle=(0, (4, 2)),
        label="bez narzędzia (1 PutObject)",
    )
    ax.set_yticks(ypos)
    ax.set_yticklabels([PLOT_NAMES[r["backend"]] for r in rows])
    ax.set_xlabel("koszt jednorazowy na 1000 plików [USD]")
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _p: _pl(round(v, 4))))
    ax.grid(True, axis="x", color="#d9d8d4", lw=0.6)
    ax.spines[["top", "right"]].set_visible(False)
    handles, labels = ax.get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="lower center",
        ncol=3,
        fontsize=7,
        frameon=False,
        bbox_to_anchor=(0.5, -0.02),
    )
    fig.tight_layout(rect=(0, 0.24, 1, 1))
    _save(fig, out_dir, FIG_W13)
    plt.close(fig)


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(
        description="FinOps architektury docelowej s3-dedup-engine w AWS"
    )
    ap.add_argument("--region", choices=sorted(REGION_PRICES), default=DEFAULT_REGION)
    ap.add_argument("--from-eval", nargs="+", metavar="SUMMARY_JSON")
    ap.add_argument("--z-size-ratio", type=float, default=None)
    ap.add_argument(
        "--sweep", metavar="KATALOG", help="zapisz analizy wrażliwości do CSV"
    )
    ap.add_argument(
        "--plot", metavar="KATALOG", help="zapisz wykresy W11-W13 (PDF + PNG)"
    )
    ap.add_argument("--fig-dir", metavar="KATALOG", help="skopiuj wykresy także tutaj")
    ap.add_argument("-x", "--semantic-dups", type=float, default=0.25)
    ap.add_argument("-y", "--full-dups", type=float, default=0.25)
    ap.add_argument("-z", "--substituted", type=float, default=0.0)
    ap.add_argument(
        "--size-mb", type=float, default=None, help="średni plik [MB], domyślnie 2,5"
    )
    ap.add_argument("--name-len", type=int, default=23)
    ap.add_argument(
        "--dataset-gb", type=float, default=1000.0, help="V: wsad wariantu A [GB]"
    )
    ap.add_argument(
        "--monthly-gb",
        type=float,
        default=100.0,
        help="v: napływ wariantu B [GB/mies.]",
    )
    ap.add_argument("--similar-chunk-hit", type=float, default=0.0)
    ap.add_argument("--strong-reads", action="store_true")
    ap.add_argument("--ddb-free-tier", action="store_true")
    ap.add_argument("--gw-memory-mb", type=int, default=512)
    ap.add_argument("--ai-memory-mb", type=int, default=3008)
    ap.add_argument("--ai-arch", choices=("x86_64", "arm64"), default="x86_64")
    ap.add_argument("--ai-ms", type=float, default=None, help="czas ai-worker-fn [ms]")
    ap.add_argument("--msgs-per-invocation", type=float, default=1.0)
    ap.add_argument("--sqs-msgs-per-receive", type=float, default=1.0)
    ap.add_argument(
        "--sqs-empty-receives", type=float, default=0.0, help="puste odbiory / mies."
    )
    ap.add_argument(
        "--log-bytes", type=float, default=1024.0, help="bajty logów na wiadomość"
    )
    ap.add_argument("--cold-start-share", type=float, default=0.0)
    ap.add_argument("--proxy-min-acu", type=float, default=0.0)
    ap.add_argument(
        "--pause-bursts", type=float, default=0.0, help="wybudzenia Aurory / mies."
    )
    ap.add_argument("--s3v-batch", type=int, default=1)
    ap.add_argument("--pg-bytes-per-vector", type=int, default=4608)
    ap.add_argument("--ingest-files-per-hour", type=float, default=3600.0)
    ap.add_argument("--aurora-active-acu", type=float, default=1.0)
    args = ap.parse_args()

    p = pricing_for(args.region, args.strong_reads)
    wl = Workload(
        x_semantic=args.semantic_dups,
        y_full=args.full_dups,
        z_substituted=args.substituted,
        avg_file_mb=args.size_mb if args.size_mb is not None else 2.5,
        file_name_len=args.name_len,
        similar_chunk_hit=args.similar_chunk_hit,
        z_size_ratio=args.z_size_ratio if args.z_size_ratio is not None else 1.0,
    )
    measured = None
    if args.from_eval:
        measured = load_eval_inputs(args.from_eval)
        wl = replace(
            wl,
            x_semantic=measured["x_semantic"],
            y_full=measured["y_full"],
            z_substituted=measured["z_substituted"],
            avg_file_mb=(
                args.size_mb if args.size_mb is not None else measured["avg_file_mb"]
            ),
            z_size_ratio=(
                args.z_size_ratio
                if args.z_size_ratio is not None
                else measured["z_size_ratio"]
            ),
            source=measured["source"],
        )
    infra = Infra(
        gw_memory_mb=args.gw_memory_mb,
        ai_memory_mb=args.ai_memory_mb,
        ai_arch=args.ai_arch,
        msgs_per_invocation=args.msgs_per_invocation,
        sqs_msgs_per_receive=args.sqs_msgs_per_receive,
        sqs_empty_receives_month=args.sqs_empty_receives,
        log_bytes_per_message=args.log_bytes,
        ai_cold_start_share=args.cold_start_share,
        proxy_min_billed_acu=args.proxy_min_acu,
        aurora_pause_bursts_month=args.pause_bursts,
        s3v_put_batch=args.s3v_batch,
        pg_bytes_per_vector=args.pg_bytes_per_vector,
        ingest_files_per_hour=args.ingest_files_per_hour,
        aurora_active_acu=args.aurora_active_acu,
        ddb_free_tier=args.ddb_free_tier,
    )
    if args.ai_ms is not None:
        infra = replace(infra, ai_ms=args.ai_ms)
    print_report(args, wl, infra, p)

    if args.sweep or args.plot:
        out = Path(args.sweep or args.plot)
        out.mkdir(parents=True, exist_ok=True)
        tag = p.region
        per1000_path = out / f"koszt_1000_plikow_{tag}.csv"
        write_csv(per1000_path, cost_per_1000_rows(wl, infra, p, args.dataset_gb))
        sweep_r_path = out / f"sweep_R_{tag}.csv"
        write_csv(sweep_r_path, sweep_r_rows(wl, infra, p))
        write_csv(
            out / f"sweep_memory_{tag}.csv",
            sweep_memory_rows(wl, infra, p, args.dataset_gb, args.monthly_gb),
        )
        write_csv(
            out / f"sweep_assumptions_{tag}.csv",
            sweep_assumption_rows(wl, infra, p, args.dataset_gb, args.monthly_gb),
        )
        ledger_path = out / f"w11_ledger_{tag}.csv"
        write_csv(
            ledger_path, ledger_rows(wl, infra, p, args.dataset_gb, args.monthly_gb)
        )
        meta = {
            "region": p.region,
            "pricing_date": PRICING_DATE,
            "parameters_source": wl.source,
            "x_semantic": wl.x_semantic,
            "y_full": wl.y_full,
            "z_substituted": wl.z_substituted,
            "z_size_ratio": wl.z_size_ratio,
            "r_storage": wl.r_storage,
            "avg_file_mb": wl.avg_file_mb,
            "dataset_gb": args.dataset_gb,
            "monthly_gb": args.monthly_gb,
            "horizon_months": SWEEP_HORIZON,
            "infra": asdict(infra),
            "local_medians_ms": LOCAL_MEDIANS_MS,
            "measured_inputs": measured,
        }
        (out / f"finops_meta_{tag}.json").write_text(
            json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"\nzapisano CSV w {out}")
        if args.plot:
            plot_w11(ledger_path, out, args.dataset_gb, args.monthly_gb)
            label = ("R zmierzone = " if measured else "R scenariusza = ") + _pl(
                round(wl.r_storage, 3)
            )
            plot_w12(sweep_r_path, out, wl.r_storage, label)
            plot_w13(per1000_path, out)
            print(f"zapisano wykresy W11-W13 w {out}")
            if args.fig_dir:
                import shutil

                fig_dir = Path(args.fig_dir)
                fig_dir.mkdir(parents=True, exist_ok=True)
                for name in (FIG_W11, FIG_W12, FIG_W13):
                    for ext in ("pdf", "png"):
                        shutil.copyfile(
                            out / f"{name}.{ext}", fig_dir / f"{name}.{ext}"
                        )
                print(f"skopiowano wykresy do {fig_dir}")


if __name__ == "__main__":
    main()
