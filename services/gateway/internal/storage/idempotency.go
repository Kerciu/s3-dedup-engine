package storage

import (
	"context"
	"errors"
	"fmt"
	"strconv"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/dynamodb"
	"github.com/aws/aws-sdk-go-v2/service/dynamodb/types"

	"s3-dedup-engine/services/gateway/internal/constants"
)

// ClaimResult is the outcome of IdempotencyClient.Claim.
type ClaimResult int

const (
	// ClaimAcquired: this invocation owns the event and should process it.
	ClaimAcquired ClaimResult = iota
	// ClaimDone: the event was already processed; skip it.
	ClaimDone
	// ClaimInProgress: another invocation holds an unexpired lease.
	ClaimInProgress
)

func (r ClaimResult) String() string {
	switch r {
	case ClaimAcquired:
		return "acquired"
	case ClaimDone:
		return "done"
	case ClaimInProgress:
		return "in_progress"
	}
	return "unknown"
}

// IdempotencyClient guards at-least-once S3 event delivery. key identifies the
// event, e.g. "<bucket>/<object key>/<sequencer>".
type IdempotencyClient interface {
	// Claim takes the event if it is unseen or if an IN_PROGRESS claim has
	// a lease that expired before now (crashed invocation). The new lease
	// runs until now+lease.
	Claim(ctx context.Context, key string, now time.Time, lease time.Duration) (ClaimResult, error)
	// Complete marks the event DONE.
	Complete(ctx context.Context, key string) error
	// Release drops an IN_PROGRESS claim after a failed attempt so that the
	// next delivery can claim at once. A DONE or missing record is left alone.
	Release(ctx context.Context, key string) error
}

// IdempotencyStore keeps the claims in the dedup DynamoDB table under
// PK=EVENT#<key>, SK=EVENT.
type IdempotencyStore struct {
	client *dynamodb.Client
	table  string
}

var _ IdempotencyClient = (*IdempotencyStore)(nil)

func NewIdempotencyStore(client *dynamodb.Client, table string) *IdempotencyStore {
	return &IdempotencyStore{client: client, table: table}
}

func eventKey(key string) map[string]types.AttributeValue {
	return map[string]types.AttributeValue{
		constants.DynamoPKAttr: &types.AttributeValueMemberS{Value: constants.PrefixEvent + key},
		constants.DynamoSKAttr: &types.AttributeValueMemberS{Value: constants.DynamoSKEvent},
	}
}

func epoch(t time.Time) *types.AttributeValueMemberN {
	return &types.AttributeValueMemberN{Value: strconv.FormatInt(t.Unix(), 10)}
}

// claimInput builds the conditional PutItem that takes an event.
func claimInput(table, key string, now time.Time, lease time.Duration) *dynamodb.PutItemInput {
	item := eventKey(key)
	item[constants.DynamoStatusAttr] = &types.AttributeValueMemberS{Value: constants.StatusInProgress}
	item[constants.DynamoLeaseAttr] = epoch(now.Add(lease))
	item[constants.DynamoExpiresAttr] = epoch(now.Add(constants.IdempotencyTTL))
	return &dynamodb.PutItemInput{
		TableName:           aws.String(table),
		Item:                item,
		ConditionExpression: aws.String("attribute_not_exists(PK) OR (#s = :inprog AND #lease < :now)"),
		ExpressionAttributeNames: map[string]string{
			"#s":     constants.DynamoStatusAttr,
			"#lease": constants.DynamoLeaseAttr,
		},
		ExpressionAttributeValues: map[string]types.AttributeValue{
			":inprog": &types.AttributeValueMemberS{Value: constants.StatusInProgress},
			":now":    epoch(now),
		},
	}
}

// completeInput builds the UpdateItem that marks an event DONE.
func completeInput(table, key string) *dynamodb.UpdateItemInput {
	return &dynamodb.UpdateItemInput{
		TableName:        aws.String(table),
		Key:              eventKey(key),
		UpdateExpression: aws.String("SET #s = :done"),
		ExpressionAttributeNames: map[string]string{
			"#s": constants.DynamoStatusAttr,
		},
		ExpressionAttributeValues: map[string]types.AttributeValue{
			":done": &types.AttributeValueMemberS{Value: constants.StatusDone},
		},
	}
}

// releaseInput builds the DeleteItem that drops an IN_PROGRESS claim.
func releaseInput(table, key string) *dynamodb.DeleteItemInput {
	return &dynamodb.DeleteItemInput{
		TableName:           aws.String(table),
		Key:                 eventKey(key),
		ConditionExpression: aws.String("#s = :inprog"),
		ExpressionAttributeNames: map[string]string{
			"#s": constants.DynamoStatusAttr,
		},
		ExpressionAttributeValues: map[string]types.AttributeValue{
			":inprog": &types.AttributeValueMemberS{Value: constants.StatusInProgress},
		},
	}
}

func (s *IdempotencyStore) Claim(ctx context.Context, key string, now time.Time, lease time.Duration) (ClaimResult, error) {
	for range constants.IdempotencyMaxClaimAttempts {
		_, err := s.client.PutItem(ctx, claimInput(s.table, key, now, lease))
		if err == nil {
			return ClaimAcquired, nil
		}
		var ccf *types.ConditionalCheckFailedException
		if !errors.As(err, &ccf) {
			return 0, fmt.Errorf("dynamodb claim event: %w", err)
		}
		out, err := s.client.GetItem(ctx, &dynamodb.GetItemInput{
			TableName:      aws.String(s.table),
			Key:            eventKey(key),
			ConsistentRead: aws.Bool(true),
		})
		if err != nil {
			return 0, fmt.Errorf("dynamodb read event claim: %w", err)
		}
		if out.Item == nil {
			continue // vanished (TTL) between the two calls: try to claim again
		}
		if st, ok := out.Item[constants.DynamoStatusAttr].(*types.AttributeValueMemberS); ok && st.Value == constants.StatusDone {
			return ClaimDone, nil
		}
		if lu, ok := out.Item[constants.DynamoLeaseAttr].(*types.AttributeValueMemberN); ok {
			if until, perr := strconv.ParseInt(lu.Value, 10, 64); perr == nil && until < now.Unix() {
				continue // lease expired in the meantime: retry the takeover
			}
		}
		return ClaimInProgress, nil
	}
	return ClaimInProgress, nil
}

func (s *IdempotencyStore) Complete(ctx context.Context, key string) error {
	if _, err := s.client.UpdateItem(ctx, completeInput(s.table, key)); err != nil {
		return fmt.Errorf("dynamodb complete event: %w", err)
	}
	return nil
}

func (s *IdempotencyStore) Release(ctx context.Context, key string) error {
	_, err := s.client.DeleteItem(ctx, releaseInput(s.table, key))
	if err == nil {
		return nil
	}
	var ccf *types.ConditionalCheckFailedException
	if errors.As(err, &ccf) {
		return nil // already DONE or gone: nothing to release
	}
	return fmt.Errorf("dynamodb release event claim: %w", err)
}
