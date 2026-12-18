// Command gateway-lambda is gateway-fn, the AWS Lambda (provided.al2023,
// arm64) variant of the dedup gateway. Build:
//
//	GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -tags lambda.norpc -o bootstrap ./cmd/gateway-lambda
package main

import (
	"context"
	"log/slog"
	"os"

	"github.com/aws/aws-lambda-go/lambda"
	"github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/service/sqs"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/lambdafn"
	"s3-dedup-engine/services/gateway/internal/storage"
)

func main() {
	slog.SetDefault(slog.New(slog.NewJSONHandler(os.Stderr, nil)))

	cfg, err := lambdafn.LoadConfig(os.Getenv)
	if err != nil {
		slog.Error("invalid configuration", "error", err)
		os.Exit(1)
	}

	var opts []func(*config.LoadOptions) error
	if region := os.Getenv(constants.EnvAWSRegion); region != "" {
		opts = append(opts, config.WithRegion(region))
	}
	awsCfg, err := config.LoadDefaultConfig(context.Background(), opts...)
	if err != nil {
		slog.Error("load aws config", "error", err)
		os.Exit(1)
	}

	adapters := storage.NewLambdaAdapters(awsCfg, cfg.Bucket, cfg.Table)
	handler := lambdafn.NewHandler(cfg, adapters, sqs.NewFromConfig(awsCfg))
	lambda.Start(handler.Handle)
}
