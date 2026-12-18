"""RDS Data API, decisions-table and resume-retry constants for ai-worker-fn."""

from typing import Final

DATA_API_SERVICE: Final[str] = "rds-data"
# AWS recommends SDK timeouts of at least one minute: the Data API cancels a
# statement itself after 45 s, so a shorter client timeout could resend it.
DATA_API_READ_TIMEOUT_SECONDS: Final[float] = 60.0
DATA_API_CONNECT_TIMEOUT_SECONDS: Final[float] = 10.0

# A paused (0 ACU) Aurora cluster answers DatabaseResumingException while it
# resumes (~15 s, 30 s+ after more than 24 h). Exponential backoff from 1 s
# within a 45 s budget covers both cases.
DATA_API_RESUMING_ERROR: Final[str] = "DatabaseResumingException"
DATA_API_RETRY_INITIAL_DELAY_SECONDS: Final[float] = 1.0
DATA_API_RETRY_BACKOFF: Final[float] = 2.0
DATA_API_RETRY_BUDGET_SECONDS: Final[float] = 45.0

PG_DECISIONS_TABLE: Final[str] = "dedup_decisions"

# ai-worker-fn configuration, set on the function by the infrastructure code.
LAMBDA_DB_CLUSTER_ARN_ENV: Final[str] = "DB_CLUSTER_ARN"
LAMBDA_DB_SECRET_ARN_ENV: Final[str] = "DB_SECRET_ARN"
LAMBDA_DB_NAME_ENV: Final[str] = "DB_NAME"
LAMBDA_RESULTS_QUEUE_URL_ENV: Final[str] = "RESULTS_QUEUE_URL"
# Set by the Lambda runtime and by the Runtime Interface Emulator. When it is
# present at import time, the module is being loaded in the INIT phase.
LAMBDA_FUNCTION_NAME_ENV: Final[str] = "AWS_LAMBDA_FUNCTION_NAME"
# An execution environment handles one invocation, and the handler takes the
# SQS records of a batch one after another.
LAMBDA_CONCURRENT_IMAGES: Final[int] = 1
