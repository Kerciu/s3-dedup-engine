package storage

import (
	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/dynamodb"
	"github.com/aws/aws-sdk-go-v2/service/s3"
)

// LambdaAdapters bundles every storage adapter the Lambda gateway uses.
type LambdaAdapters struct {
	Clients     *Clients
	Incoming    IncomingClient
	Idempotency IdempotencyClient
}

// NewLambdaAdapters builds the adapters from an already loaded aws.Config
// (Lambda's default credential chain, real AWS endpoints, no static keys).
func NewLambdaAdapters(cfg aws.Config, bucket, table string) *LambdaAdapters {
	s3Client := s3.NewFromConfig(cfg, func(o *s3.Options) {
		o.RequestChecksumCalculation = aws.RequestChecksumCalculationWhenRequired
		o.ResponseChecksumValidation = aws.ResponseChecksumValidationWhenRequired
	})
	dynamoClient := dynamodb.NewFromConfig(cfg)
	return &LambdaAdapters{
		Clients: &Clients{
			S3:     NewS3Store(s3Client, bucket),
			Dynamo: NewDynamoStore(dynamoClient, table),
		},
		Incoming:    NewIncomingStore(s3Client, bucket),
		Idempotency: NewIdempotencyStore(dynamoClient, table),
	}
}

// NewLambdaClients is the Lambda counterpart of NewClients: no endpoint
// override and no static credentials.
func NewLambdaClients(cfg aws.Config, bucket, table string) *Clients {
	return NewLambdaAdapters(cfg, bucket, table).Clients
}
