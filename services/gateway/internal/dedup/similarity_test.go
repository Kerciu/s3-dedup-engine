package dedup

import (
	"bytes"
	"context"
	"errors"
	"testing"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/domain"
	"s3-dedup-engine/services/gateway/internal/grpcclient"
	"s3-dedup-engine/services/gateway/internal/storage/storagetest"
)

func TestApplySemanticStatusTable(t *testing.T) {
	cases := []struct {
		status      string
		decision    DedupDecision
		softDedup   bool
		replaceFlag bool
	}{
		{constants.StatusInserted, DecisionAcceptFull, false, false},
		{constants.StatusReplaced, DecisionAcceptFull, false, true},
		{constants.StatusDuplicateRejected, DecisionSoftDedup, true, false},
	}
	for _, tc := range cases {
		img := &domain.ImageRecord{SoftDedup: !tc.softDedup, ReplaceExisting: !tc.replaceFlag}
		decision, err := applySemanticStatus(img, tc.status)
		if err != nil {
			t.Fatalf("%s: %v", tc.status, err)
		}
		if decision != tc.decision || img.SoftDedup != tc.softDedup || img.ReplaceExisting != tc.replaceFlag {
			t.Fatalf("%s: decision %v, soft %v, replace %v", tc.status, decision, img.SoftDedup, img.ReplaceExisting)
		}
	}
	if _, err := applySemanticStatus(&domain.ImageRecord{}, "maybe"); err == nil {
		t.Fatal("unknown status accepted")
	}
}

func runSimilarity(t *testing.T, result grpcclient.DedupResult, s3 *storagetest.S3, img *domain.ImageRecord) (*fakeDeduper, DedupDecision, error) {
	t.Helper()
	ai := &fakeDeduper{result: result}
	decision, err := NewSimilarityPipeline(ai, s3, 0.60).Process(context.Background(), img)
	return ai, decision, err
}

func TestSimilarityForwardsKeySizeThresholdAndBody(t *testing.T) {
	data := []byte("image body sent to the worker")
	img := imageFile(t, "a.jpg", data)
	ai, _, err := runSimilarity(t, grpcclient.DedupResult{Status: constants.StatusInserted, Distance: 0.8, QualityScore: 0.4}, storagetest.NewS3(), img)
	if err != nil {
		t.Fatal(err)
	}
	if ai.key != "a.jpg" || ai.size != int64(len(data)) || ai.threshold != float32(0.60) || !bytes.Equal(ai.body, data) {
		t.Fatalf("sent key=%q size=%d threshold=%v body=%q", ai.key, ai.size, ai.threshold, ai.body)
	}
	if img.SemanticDistance != 0.8 || img.QualityScore != 0.4 {
		t.Fatalf("distance %v, quality %v", img.SemanticDistance, img.QualityScore)
	}
}

func TestSimilarityRPCErrorIsReturned(t *testing.T) {
	boom := errors.New("worker down")
	img := imageFile(t, "a.jpg", []byte("x"))
	ai := &fakeDeduper{err: boom}
	if _, err := NewSimilarityPipeline(ai, storagetest.NewS3(), 0.60).Process(context.Background(), img); !errors.Is(err, boom) {
		t.Fatalf("err = %v, want wrapped %v", err, boom)
	}
}

func TestReplacedWithoutExistingKeyFails(t *testing.T) {
	img := imageFile(t, "a.jpg", []byte("x"))
	if _, _, err := runSimilarity(t, grpcclient.DedupResult{Status: constants.StatusReplaced}, storagetest.NewS3(), img); err == nil {
		t.Fatal("replaced without existing_image_key accepted")
	}
}

// eq:deleted-bytes: the same key frees only the size difference, if positive.
func TestDeletedBytesSameKeyUsesPositiveDifference(t *testing.T) {
	for _, tc := range []struct{ stored, upload, want int }{{1000, 600, 400}, {500, 600, 0}} {
		s3 := storagetest.NewS3()
		s3.SeedPayload("a.jpg", make([]byte, tc.stored))
		img := imageFile(t, "a.jpg", make([]byte, tc.upload))
		_, _, err := runSimilarity(t, grpcclient.DedupResult{Status: constants.StatusReplaced, ExistingImageKey: "a.jpg"}, s3, img)
		if err != nil {
			t.Fatal(err)
		}
		if img.DeletedBytes != int64(tc.want) {
			t.Fatalf("stored %d, upload %d: deleted = %d, want %d", tc.stored, tc.upload, img.DeletedBytes, tc.want)
		}
	}
}

func TestDeletedBytesOtherKeyUsesIncumbentSize(t *testing.T) {
	s3 := storagetest.NewS3()
	s3.SeedPayload("old.jpg", make([]byte, 1000))
	img := imageFile(t, "new.jpg", make([]byte, 600))
	_, decision, err := runSimilarity(t, grpcclient.DedupResult{Status: constants.StatusReplaced, ExistingImageKey: "old.jpg"}, s3, img)
	if err != nil {
		t.Fatal(err)
	}
	if decision != DecisionAcceptFull || !img.ReplaceExisting || img.DeletedBytes != 1000 {
		t.Fatalf("decision %v, replace %v, deleted %d", decision, img.ReplaceExisting, img.DeletedBytes)
	}
}

func TestDeletedBytesZeroWhenHeadFails(t *testing.T) {
	img := imageFile(t, "new.jpg", make([]byte, 600))
	_, _, err := runSimilarity(t, grpcclient.DedupResult{Status: constants.StatusReplaced, ExistingImageKey: "gone.jpg"}, storagetest.NewS3(), img)
	if err != nil {
		t.Fatal(err)
	}
	if img.DeletedBytes != 0 || !img.ReplaceExisting {
		t.Fatalf("deleted %d, replace %v", img.DeletedBytes, img.ReplaceExisting)
	}
}
