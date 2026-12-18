package storagetest

import (
	"context"
	"fmt"
	"os"
	"sync"
	"time"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/storage"
)

// Incoming is an in-memory storage.IncomingClient. Keys are full S3 keys, so
// objects uploaded under incoming/ and copies under payloads/ share one map.
type Incoming struct {
	mu      sync.Mutex
	objects map[string][]byte
	calls   []string
	Fail    map[string]error
}

var _ storage.IncomingClient = (*Incoming)(nil)

func NewIncoming() *Incoming {
	return &Incoming{objects: map[string][]byte{}, Fail: map[string]error{}}
}

func (i *Incoming) call(method string) error {
	i.calls = append(i.calls, method)
	return i.Fail[method]
}

func (i *Incoming) Download(_ context.Context, key, dst string) (int64, error) {
	i.mu.Lock()
	defer i.mu.Unlock()
	if err := i.call("Download"); err != nil {
		return 0, err
	}
	data, ok := i.objects[key]
	if !ok {
		return 0, fmt.Errorf("get %s: %w", key, storage.ErrIncomingMissing)
	}
	if err := os.WriteFile(dst, data, 0o600); err != nil {
		return 0, err
	}
	return int64(len(data)), nil
}

func (i *Incoming) CopyToPayload(_ context.Context, srcKey, fileName string) error {
	i.mu.Lock()
	defer i.mu.Unlock()
	if err := i.call("CopyToPayload"); err != nil {
		return err
	}
	data, ok := i.objects[srcKey]
	if !ok {
		return fmt.Errorf("copy %s: %w", srcKey, storage.ErrIncomingMissing)
	}
	i.objects[constants.S3PayloadKeyPrefix+fileName] = append([]byte(nil), data...)
	return nil
}

func (i *Incoming) Delete(_ context.Context, key string) error {
	i.mu.Lock()
	defer i.mu.Unlock()
	if err := i.call("Delete"); err != nil {
		return err
	}
	delete(i.objects, key)
	return nil
}

// Seed stores an object under its full key without recording a call.
func (i *Incoming) Seed(key string, data []byte) {
	i.mu.Lock()
	defer i.mu.Unlock()
	i.objects[key] = append([]byte(nil), data...)
}

// Object returns the object stored under the full key.
func (i *Incoming) Object(key string) ([]byte, bool) {
	i.mu.Lock()
	defer i.mu.Unlock()
	data, ok := i.objects[key]
	return data, ok
}

func (i *Incoming) Calls() []string {
	i.mu.Lock()
	defer i.mu.Unlock()
	return append([]string(nil), i.calls...)
}

func (i *Incoming) CallCount(method string) int {
	return count(i.Calls(), method)
}

type claim struct {
	status     string
	leaseUntil time.Time
	expiresAt  time.Time
}

// Idempotency is an in-memory storage.IdempotencyClient with the same lease
// semantics as the DynamoDB condition: a claim is taken when absent or when it
// is IN_PROGRESS with LeaseUntil < now.
type Idempotency struct {
	mu     sync.Mutex
	claims map[string]claim
	calls  []string
	Fail   map[string]error
	// Now supplies the time recorded in ExpiresAt by Complete; defaults to
	// time.Now. Claim takes its own now argument, as the interface does.
	Now func() time.Time
}

var _ storage.IdempotencyClient = (*Idempotency)(nil)

func NewIdempotency() *Idempotency {
	return &Idempotency{claims: map[string]claim{}, Fail: map[string]error{}, Now: time.Now}
}

func (d *Idempotency) call(method string) error {
	d.calls = append(d.calls, method)
	return d.Fail[method]
}

func (d *Idempotency) Claim(_ context.Context, key string, now time.Time, lease time.Duration) (storage.ClaimResult, error) {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("Claim"); err != nil {
		return 0, err
	}
	if c, ok := d.claims[key]; ok {
		if c.status == constants.StatusDone {
			return storage.ClaimDone, nil
		}
		if !c.leaseUntil.Before(now) {
			return storage.ClaimInProgress, nil
		}
	}
	d.claims[key] = claim{
		status:     constants.StatusInProgress,
		leaseUntil: now.Add(lease),
		expiresAt:  now.Add(constants.IdempotencyTTL),
	}
	return storage.ClaimAcquired, nil
}

func (d *Idempotency) Complete(_ context.Context, key string) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("Complete"); err != nil {
		return err
	}
	c, ok := d.claims[key]
	if !ok {
		c.expiresAt = d.Now().Add(constants.IdempotencyTTL)
	}
	c.status = constants.StatusDone
	d.claims[key] = c
	return nil
}

// Release deletes an IN_PROGRESS claim, like the conditional DeleteItem; a
// DONE or missing claim is left alone without an error.
func (d *Idempotency) Release(_ context.Context, key string) error {
	d.mu.Lock()
	defer d.mu.Unlock()
	if err := d.call("Release"); err != nil {
		return err
	}
	if c, ok := d.claims[key]; ok && c.status == constants.StatusInProgress {
		delete(d.claims, key)
	}
	return nil
}

// Status returns the stored status ("IN_PROGRESS", "DONE") of a claim.
func (d *Idempotency) Status(key string) (string, bool) {
	d.mu.Lock()
	defer d.mu.Unlock()
	c, ok := d.claims[key]
	return c.status, ok
}

func (d *Idempotency) Calls() []string {
	d.mu.Lock()
	defer d.mu.Unlock()
	return append([]string(nil), d.calls...)
}

func (d *Idempotency) CallCount(method string) int {
	return count(d.Calls(), method)
}
