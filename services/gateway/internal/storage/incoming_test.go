package storage

import (
	"context"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"

	"github.com/aws/aws-sdk-go-v2/aws"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/s3"
)

func TestCopySourceEscapesEachSegment(t *testing.T) {
	cases := map[string]string{
		"incoming/1 (1) clone.jpg": "bkt/incoming/1%20%281%29%20clone.jpg",
		"incoming/a/b.png":         "bkt/incoming/a/b.png",
		"incoming/zażółć+x.jpg":    "bkt/incoming/za%C5%BC%C3%B3%C5%82%C4%87%2Bx.jpg",
	}
	for key, want := range cases {
		got := copySource("bkt", key)
		if got != want {
			t.Errorf("copySource(%q) = %q, want %q", key, got, want)
		}
	}
}

func newTestS3(t *testing.T, h http.HandlerFunc) *IncomingStore {
	t.Helper()
	srv := httptest.NewServer(h)
	t.Cleanup(srv.Close)
	client := s3.New(s3.Options{
		Region:       "eu-central-1",
		BaseEndpoint: aws.String(srv.URL),
		UsePathStyle: true,
		Credentials:  credentials.NewStaticCredentialsProvider("k", "s", ""),
		Retryer:      aws.NopRetryer{},
	})
	return NewIncomingStore(client, "bkt")
}

func TestDownloadNoSuchKeyIsSentinel(t *testing.T) {
	store := newTestS3(t, func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/xml")
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`<?xml version="1.0" encoding="UTF-8"?><Error><Code>NoSuchKey</Code><Message>missing</Message></Error>`))
	})
	_, err := store.Download(context.Background(), "incoming/x.jpg", filepath.Join(t.TempDir(), "x.jpg"))
	if !errors.Is(err, ErrIncomingMissing) {
		t.Fatalf("err = %v, want ErrIncomingMissing", err)
	}
}

func TestCopyToPayloadNoSuchKeyIsSentinel(t *testing.T) {
	store := newTestS3(t, func(w http.ResponseWriter, _ *http.Request) {
		w.Header().Set("Content-Type", "application/xml")
		w.WriteHeader(http.StatusNotFound)
		_, _ = w.Write([]byte(`<?xml version="1.0" encoding="UTF-8"?><Error><Code>NoSuchKey</Code><Message>missing</Message></Error>`))
	})
	err := store.CopyToPayload(context.Background(), "incoming/x.jpg", "x.jpg")
	if !errors.Is(err, ErrIncomingMissing) {
		t.Fatalf("err = %v, want ErrIncomingMissing", err)
	}
}

func TestDownloadWritesFile(t *testing.T) {
	store := newTestS3(t, func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/bkt/incoming/a b.jpg" {
			t.Errorf("path = %q", r.URL.Path)
		}
		_, _ = w.Write([]byte("hello"))
	})
	dst := filepath.Join(t.TempDir(), "a.jpg")
	n, err := store.Download(context.Background(), "incoming/a b.jpg", dst)
	if err != nil || n != 5 {
		t.Fatalf("n=%d err=%v", n, err)
	}
	if b, _ := os.ReadFile(dst); string(b) != "hello" {
		t.Fatalf("file = %q", b)
	}
}

func TestCopyToPayloadSendsEscapedSourceAndPayloadKey(t *testing.T) {
	var gotSource, gotPath string
	store := newTestS3(t, func(w http.ResponseWriter, r *http.Request) {
		gotSource = r.Header.Get("X-Amz-Copy-Source")
		gotPath = r.URL.Path
		w.Header().Set("Content-Type", "application/xml")
		_, _ = w.Write([]byte(`<?xml version="1.0" encoding="UTF-8"?><CopyObjectResult><ETag>"e"</ETag></CopyObjectResult>`))
	})
	if err := store.CopyToPayload(context.Background(), "incoming/1 (1) clone.jpg", "1 (1) clone.jpg"); err != nil {
		t.Fatal(err)
	}
	if want := "bkt/incoming/1%20%281%29%20clone.jpg"; gotSource != want {
		t.Errorf("copy source = %q, want %q", gotSource, want)
	}
	if want := "/bkt/payloads/1 (1) clone.jpg"; gotPath != want {
		t.Errorf("dest path = %q, want %q", gotPath, want)
	}
}
