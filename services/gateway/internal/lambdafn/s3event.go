package lambdafn

import (
	"encoding/json"
	"fmt"
	"log/slog"
	"path"
	"strings"

	"github.com/aws/aws-lambda-go/events"

	"s3-dedup-engine/services/gateway/internal/constants"
)

// ObjectEvent is one s3:ObjectCreated:* record for an object under incoming/.
type ObjectEvent struct {
	Bucket string
	// Key is the decoded object key, e.g. "incoming/red flower.jpg".
	Key string
	// FileName is the last path element of Key; the payload and metadata
	// keys and the FILE# record use it, as in the CLI.
	FileName  string
	Sequencer string
	Size      int64
}

// IdempotencyKey identifies one S3 event: a duplicate notification of the
// same object event carries the same bucket, key and sequencer.
func (e ObjectEvent) IdempotencyKey() string {
	return e.Bucket + "/" + e.Key + "/" + e.Sequencer
}

// s3TestEvent is the body S3 sends when a notification configuration is
// saved. It has no Records array.
type s3TestEvent struct {
	Event string `json:"Event"`
}

// ParseS3Notification returns the incoming/ objects a dedup-incoming message
// announces. An s3:TestEvent yields no objects and no error. Records of other
// event types, other prefixes or folder markers are skipped. Keys arrive
// URL-encoded ("red+flower.jpg"); events.S3Object decodes them with
// url.QueryUnescape into URLDecodedKey.
func ParseS3Notification(body string) ([]ObjectEvent, error) {
	var probe s3TestEvent
	if err := json.Unmarshal([]byte(body), &probe); err != nil {
		return nil, fmt.Errorf("decode s3 notification: %w", err)
	}
	if probe.Event == constants.S3TestEventName {
		slog.Info("skipping s3 test event")
		return nil, nil
	}

	var notification events.S3Event
	if err := json.Unmarshal([]byte(body), &notification); err != nil {
		return nil, fmt.Errorf("decode s3 notification: %w", err)
	}
	if len(notification.Records) == 0 {
		return nil, fmt.Errorf("s3 notification has no records")
	}

	objects := make([]ObjectEvent, 0, len(notification.Records))
	for _, rec := range notification.Records {
		key := rec.S3.Object.URLDecodedKey
		if !strings.HasPrefix(rec.EventName, constants.S3ObjectCreatedPrefix) {
			slog.Warn("skipping s3 record that is not ObjectCreated", "event", rec.EventName, "key", key)
			continue
		}
		if !strings.HasPrefix(key, constants.S3IncomingKeyPrefix) || strings.HasSuffix(key, "/") {
			slog.Warn("skipping s3 record outside incoming/", "key", key)
			continue
		}
		if rec.S3.Bucket.Name == "" || rec.S3.Object.Sequencer == "" {
			return nil, fmt.Errorf("s3 record for %q lacks bucket or sequencer", key)
		}
		objects = append(objects, ObjectEvent{
			Bucket:    rec.S3.Bucket.Name,
			Key:       key,
			FileName:  path.Base(key),
			Sequencer: rec.S3.Object.Sequencer,
			Size:      rec.S3.Object.Size,
		})
	}
	return objects, nil
}
