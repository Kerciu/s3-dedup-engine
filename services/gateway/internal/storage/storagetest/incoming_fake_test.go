package storagetest

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"s3-dedup-engine/services/gateway/internal/storage"
)

func TestIncomingDownloadCopyDelete(t *testing.T) {
	ctx := context.Background()
	inc := NewIncoming()
	inc.Seed("incoming/a b.jpg", []byte("data"))

	dst := filepath.Join(t.TempDir(), "a.jpg")
	n, err := inc.Download(ctx, "incoming/a b.jpg", dst)
	if err != nil || n != 4 {
		t.Fatalf("n=%d err=%v", n, err)
	}
	if b, _ := os.ReadFile(dst); string(b) != "data" {
		t.Fatalf("file = %q", b)
	}

	if err := inc.CopyToPayload(ctx, "incoming/a b.jpg", "a b.jpg"); err != nil {
		t.Fatal(err)
	}
	if b, ok := inc.Object("payloads/a b.jpg"); !ok || string(b) != "data" {
		t.Fatalf("payload = %q ok=%v", b, ok)
	}
	if err := inc.Delete(ctx, "incoming/a b.jpg"); err != nil {
		t.Fatal(err)
	}
	if _, ok := inc.Object("incoming/a b.jpg"); ok {
		t.Fatal("incoming object not deleted")
	}
	if got := inc.CallCount("Download"); got != 1 {
		t.Fatalf("Download calls = %d", got)
	}
}

func TestIncomingMissingAndFail(t *testing.T) {
	ctx := context.Background()
	inc := NewIncoming()
	_, err := inc.Download(ctx, "incoming/none.jpg", filepath.Join(t.TempDir(), "x"))
	if !errors.Is(err, storage.ErrIncomingMissing) {
		t.Fatalf("err = %v", err)
	}
	if err := inc.CopyToPayload(ctx, "incoming/none.jpg", "none.jpg"); !errors.Is(err, storage.ErrIncomingMissing) {
		t.Fatalf("copy err = %v", err)
	}
	boom := errors.New("boom")
	inc.Fail["Delete"] = boom
	if err := inc.Delete(ctx, "incoming/x"); !errors.Is(err, boom) {
		t.Fatalf("delete err = %v", err)
	}
}

func TestIdempotencyLeaseSemantics(t *testing.T) {
	ctx := context.Background()
	idem := NewIdempotency()
	t0 := time.Unix(1_800_000_000, 0)
	lease := 5 * time.Minute

	claim := func(now time.Time) storage.ClaimResult {
		t.Helper()
		res, err := idem.Claim(ctx, "k", now, lease)
		if err != nil {
			t.Fatal(err)
		}
		return res
	}

	if got := claim(t0); got != storage.ClaimAcquired {
		t.Fatalf("first claim = %v", got)
	}
	if got := claim(t0.Add(time.Minute)); got != storage.ClaimInProgress {
		t.Fatalf("claim within lease = %v", got)
	}
	if got := claim(t0.Add(lease)); got != storage.ClaimInProgress {
		t.Fatalf("claim at lease boundary = %v", got)
	}
	if got := claim(t0.Add(lease + time.Second)); got != storage.ClaimAcquired {
		t.Fatalf("takeover after expired lease = %v", got)
	}
	// takeover renewed the lease
	if got := claim(t0.Add(lease + 2*time.Second)); got != storage.ClaimInProgress {
		t.Fatalf("claim after takeover = %v", got)
	}

	if err := idem.Complete(ctx, "k"); err != nil {
		t.Fatal(err)
	}
	if st, _ := idem.Status("k"); st != "DONE" {
		t.Fatalf("status = %q", st)
	}
	// DONE is final, even long after the lease.
	if got := claim(t0.Add(24 * time.Hour)); got != storage.ClaimDone {
		t.Fatalf("claim after done = %v", got)
	}
}

func TestIdempotencyRelease(t *testing.T) {
	ctx := context.Background()
	idem := NewIdempotency()
	now := time.Now()
	if _, err := idem.Claim(ctx, "k", now, time.Hour); err != nil {
		t.Fatal(err)
	}
	if err := idem.Release(ctx, "k"); err != nil {
		t.Fatal(err)
	}
	if _, ok := idem.Status("k"); ok {
		t.Fatal("released claim still stored")
	}
	if got, _ := idem.Claim(ctx, "k", now, time.Hour); got != storage.ClaimAcquired {
		t.Fatalf("claim after release = %v", got)
	}

	if err := idem.Complete(ctx, "k"); err != nil {
		t.Fatal(err)
	}
	if err := idem.Release(ctx, "k"); err != nil {
		t.Fatal(err)
	}
	if st, _ := idem.Status("k"); st != "DONE" {
		t.Fatalf("release removed a DONE record: %q", st)
	}
	if err := idem.Release(ctx, "missing"); err != nil {
		t.Fatalf("release of a missing claim: %v", err)
	}
}

func TestIdempotencyFail(t *testing.T) {
	idem := NewIdempotency()
	boom := errors.New("boom")
	idem.Fail["Claim"] = boom
	if _, err := idem.Claim(context.Background(), "k", time.Now(), time.Minute); !errors.Is(err, boom) {
		t.Fatalf("err = %v", err)
	}
	if idem.CallCount("Claim") != 1 {
		t.Fatal("call not recorded")
	}
}
