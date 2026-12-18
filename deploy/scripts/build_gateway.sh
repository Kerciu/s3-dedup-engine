#!/usr/bin/env bash
# Builds the gateway-fn binary (Go, linux/arm64, provided.al2023) into
# deploy/build/gateway-fn/bootstrap, the asset directory the stack zips.
set -euo pipefail

deploy_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
out_dir="${deploy_dir}/build/gateway-fn"
mkdir -p "${out_dir}"

cd "${deploy_dir}/../services/gateway"
GOOS=linux GOARCH=arm64 CGO_ENABLED=0 \
  go build -tags lambda.norpc -trimpath -ldflags="-s -w" \
  -o "${out_dir}/bootstrap" ./cmd/gateway-lambda

echo "built ${out_dir}/bootstrap"
