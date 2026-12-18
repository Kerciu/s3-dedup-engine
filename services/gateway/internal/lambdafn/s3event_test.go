package lambdafn

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestParseS3NotificationDecodesKey(t *testing.T) {
	body := s3Body(t, "bkt", s3Record{"ObjectCreated:Put", "incoming/red+flower+%281%29.jpg", "0055AED6DCD90281E5"})
	objects, err := ParseS3Notification(body)
	if err != nil {
		t.Fatal(err)
	}
	if len(objects) != 1 {
		t.Fatalf("got %d objects", len(objects))
	}
	got := objects[0]
	if got.Key != "incoming/red flower (1).jpg" || got.FileName != "red flower (1).jpg" {
		t.Fatalf("key %q file %q", got.Key, got.FileName)
	}
	if want := "bkt/incoming/red flower (1).jpg/0055AED6DCD90281E5"; got.IdempotencyKey() != want {
		t.Fatalf("idempotency key %q, want %q", got.IdempotencyKey(), want)
	}
}

func TestParseS3NotificationTestEvent(t *testing.T) {
	body := `{"Service":"Amazon S3","Event":"s3:TestEvent","Time":"2026-12-18T10:00:00.000Z","Bucket":"bkt","RequestId":"r","HostId":"h"}`
	objects, err := ParseS3Notification(body)
	if err != nil || len(objects) != 0 {
		t.Fatalf("objects %v err %v", objects, err)
	}
}

func TestParseS3NotificationSeveralRecordsAndSkips(t *testing.T) {
	body := s3Body(t, "bkt",
		s3Record{"ObjectCreated:Put", "incoming/a.png", "01"},
		s3Record{"ObjectRemoved:Delete", "incoming/b.png", "02"},
		s3Record{"ObjectCreated:Copy", "payloads/c.png", "03"},
		s3Record{"ObjectCreated:Put", "incoming/", "04"},
		s3Record{"ObjectCreated:CompleteMultipartUpload", "incoming/d.png", "05"},
	)
	objects, err := ParseS3Notification(body)
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, o := range objects {
		names = append(names, o.FileName)
	}
	if strings.Join(names, ",") != "a.png,d.png" {
		t.Fatalf("got %v", names)
	}
}

func TestParseS3NotificationRejectsMalformed(t *testing.T) {
	for name, body := range map[string]string{
		"not json":     `{"Records":`,
		"no records":   `{"Records":[]}`,
		"bad encoding": s3Body(t, "bkt", s3Record{"ObjectCreated:Put", "incoming/%zz.png", "01"}),
		"no sequencer": s3Body(t, "bkt", s3Record{"ObjectCreated:Put", "incoming/a.png", ""}),
	} {
		if _, err := ParseS3Notification(body); err == nil {
			t.Errorf("%s: expected an error", name)
		}
	}
}

type s3Record struct {
	event, key, sequencer string
}

// s3Body builds an S3 notification as S3 puts it on the queue (raw key).
func s3Body(t *testing.T, bucket string, records ...s3Record) string {
	t.Helper()
	type object struct {
		Key       string `json:"key"`
		Size      int64  `json:"size"`
		Sequencer string `json:"sequencer"`
	}
	type entity struct {
		Bucket struct {
			Name string `json:"name"`
		} `json:"bucket"`
		Object object `json:"object"`
	}
	type record struct {
		EventVersion string `json:"eventVersion"`
		EventSource  string `json:"eventSource"`
		EventName    string `json:"eventName"`
		S3           entity `json:"s3"`
	}
	out := struct {
		Records []record `json:"Records"`
	}{}
	for _, r := range records {
		rec := record{EventVersion: "2.7", EventSource: "aws:s3", EventName: r.event}
		rec.S3.Bucket.Name = bucket
		rec.S3.Object = object{Key: r.key, Size: 1, Sequencer: r.sequencer}
		out.Records = append(out.Records, rec)
	}
	data, err := json.Marshal(out)
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}
