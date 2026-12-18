package dedup

import (
	"testing"

	"s3-dedup-engine/services/gateway/internal/constants"
	"s3-dedup-engine/services/gateway/internal/domain"
)

func TestApplySemanticStatus(t *testing.T) {
	cases := []struct {
		status   string
		decision DedupDecision
		soft     bool
		replace  bool
	}{
		{constants.StatusInserted, DecisionAcceptFull, false, false},
		{constants.StatusReplaced, DecisionAcceptFull, false, true},
		{constants.StatusDuplicateRejected, DecisionSoftDedup, true, false},
	}
	for _, tc := range cases {
		t.Run(tc.status, func(t *testing.T) {
			img := &domain.ImageRecord{SoftDedup: !tc.soft, ReplaceExisting: !tc.replace}
			got, err := ApplySemanticStatus(img, tc.status)
			if err != nil {
				t.Fatal(err)
			}
			if got != tc.decision || img.SoftDedup != tc.soft || img.ReplaceExisting != tc.replace {
				t.Fatalf("got %v soft=%v replace=%v", got, img.SoftDedup, img.ReplaceExisting)
			}
		})
	}
	if _, err := ApplySemanticStatus(&domain.ImageRecord{}, "bogus"); err == nil {
		t.Fatal("unknown status must fail")
	}
}
