package storage

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"strings"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
	"github.com/aws/smithy-go"

	"s3-dedup-engine/services/gateway/internal/constants"
)

// ErrIncomingMissing is returned when the object under incoming/ no longer
// exists (S3 NoSuchKey). The Lambda treats it as a final outcome, not a retry.
var ErrIncomingMissing = errors.New("incoming object missing")

// IncomingClient reads objects uploaded under incoming/ and moves them to
// payloads/. Keys are full S3 keys (including the incoming/ prefix).
type IncomingClient interface {
	// Download streams the object to the file dst and returns the bytes written.
	Download(ctx context.Context, key, dst string) (int64, error)
	// CopyToPayload copies srcKey to payloads/<fileName>.
	CopyToPayload(ctx context.Context, srcKey, fileName string) error
	Delete(ctx context.Context, key string) error
}

// IncomingStore is the S3-backed IncomingClient.
type IncomingStore struct {
	client *s3.Client
	bucket string
}

var _ IncomingClient = (*IncomingStore)(nil)

func NewIncomingStore(client *s3.Client, bucket string) *IncomingStore {
	return &IncomingStore{client: client, bucket: bucket}
}

func (s *IncomingStore) Download(ctx context.Context, key, dst string) (int64, error) {
	out, err := s.client.GetObject(ctx, &s3.GetObjectInput{
		Bucket: aws.String(s.bucket),
		Key:    aws.String(key),
	})
	if err != nil {
		return 0, wrapIncoming("s3 get", key, err)
	}
	defer out.Body.Close()

	f, err := os.Create(dst)
	if err != nil {
		return 0, fmt.Errorf("create %s: %w", dst, err)
	}
	n, copyErr := io.Copy(f, out.Body)
	closeErr := f.Close()
	if copyErr != nil {
		return n, fmt.Errorf("s3 get %s: %w", key, copyErr)
	}
	if closeErr != nil {
		return n, fmt.Errorf("close %s: %w", dst, closeErr)
	}
	return n, nil
}

// CopyToPayload also maps a missing source to ErrIncomingMissing, so a retry
// after the incoming object was already moved is recognisable.
func (s *IncomingStore) CopyToPayload(ctx context.Context, srcKey, fileName string) error {
	dstKey := constants.S3PayloadKeyPrefix + fileName
	_, err := s.client.CopyObject(ctx, &s3.CopyObjectInput{
		Bucket:     aws.String(s.bucket),
		Key:        aws.String(dstKey),
		CopySource: aws.String(copySource(s.bucket, srcKey)),
	})
	if err != nil {
		return wrapIncoming("s3 copy "+srcKey+" to", dstKey, err)
	}
	return nil
}

func (s *IncomingStore) Delete(ctx context.Context, key string) error {
	_, err := s.client.DeleteObject(ctx, &s3.DeleteObjectInput{
		Bucket: aws.String(s.bucket),
		Key:    aws.String(key),
	})
	if err != nil {
		return fmt.Errorf("s3 delete %s: %w", key, err)
	}
	return nil
}

// copySource builds the CopySource value "bucket/key" with every path segment
// URL-escaped, since keys may contain spaces, parentheses and similar.
func copySource(bucket, key string) string {
	segs := strings.Split(key, "/")
	for i, seg := range segs {
		// PathEscape leaves '+' alone, but S3 decodes CopySource as a query
		// string where '+' means a space, so it must be escaped explicitly.
		segs[i] = strings.ReplaceAll(url.PathEscape(seg), "+", "%2B")
	}
	return bucket + "/" + strings.Join(segs, "/")
}

func wrapIncoming(op, key string, err error) error {
	var nsk *types.NoSuchKey
	var apiErr smithy.APIError
	// The SDK models NoSuchKey only for GetObject; CopyObject surfaces it as a
	// generic API error with the same code.
	if errors.As(err, &nsk) || (errors.As(err, &apiErr) && apiErr.ErrorCode() == "NoSuchKey") {
		return fmt.Errorf("%s %s: %w", op, key, errors.Join(ErrIncomingMissing, err))
	}
	return fmt.Errorf("%s %s: %w", op, key, err)
}
