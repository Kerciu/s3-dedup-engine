package storage

import (
	"strconv"
	"testing"
	"time"

	"github.com/aws/aws-sdk-go-v2/service/dynamodb/types"
)

func TestClaimInput(t *testing.T) {
	now := time.Unix(1_800_000_000, 0)
	in := claimInput("tbl", "bkt/incoming/a.jpg/0055", now, 5*time.Minute)

	if *in.TableName != "tbl" {
		t.Errorf("table = %q", *in.TableName)
	}
	wantCond := "attribute_not_exists(PK) OR (#s = :inprog AND #lease < :now)"
	if *in.ConditionExpression != wantCond {
		t.Errorf("condition = %q", *in.ConditionExpression)
	}
	if in.ExpressionAttributeNames["#s"] != "Status" || in.ExpressionAttributeNames["#lease"] != "LeaseUntil" {
		t.Errorf("names = %v", in.ExpressionAttributeNames)
	}
	str := func(m map[string]types.AttributeValue, k string) string {
		switch v := m[k].(type) {
		case *types.AttributeValueMemberS:
			return v.Value
		case *types.AttributeValueMemberN:
			return v.Value
		}
		t.Fatalf("attribute %s missing or wrong type", k)
		return ""
	}
	if got := str(in.ExpressionAttributeValues, ":inprog"); got != "IN_PROGRESS" {
		t.Errorf(":inprog = %q", got)
	}
	if got := str(in.ExpressionAttributeValues, ":now"); got != "1800000000" {
		t.Errorf(":now = %q", got)
	}
	if got := str(in.Item, "PK"); got != "EVENT#bkt/incoming/a.jpg/0055" {
		t.Errorf("PK = %q", got)
	}
	if got := str(in.Item, "SK"); got != "EVENT" {
		t.Errorf("SK = %q", got)
	}
	if got := str(in.Item, "Status"); got != "IN_PROGRESS" {
		t.Errorf("Status = %q", got)
	}
	if got := str(in.Item, "LeaseUntil"); got != strconv.FormatInt(now.Add(5*time.Minute).Unix(), 10) {
		t.Errorf("LeaseUntil = %q", got)
	}
	wantExp := strconv.FormatInt(now.Unix()+14*24*3600, 10)
	if got := str(in.Item, "ExpiresAt"); got != wantExp {
		t.Errorf("ExpiresAt = %q, want %q", got, wantExp)
	}
}

func TestCompleteInput(t *testing.T) {
	in := completeInput("tbl", "k")
	if *in.UpdateExpression != "SET #s = :done" {
		t.Errorf("update = %q", *in.UpdateExpression)
	}
	if v := in.ExpressionAttributeValues[":done"].(*types.AttributeValueMemberS).Value; v != "DONE" {
		t.Errorf(":done = %q", v)
	}
	if v := in.Key["PK"].(*types.AttributeValueMemberS).Value; v != "EVENT#k" {
		t.Errorf("PK = %q", v)
	}
}

func TestReleaseInput(t *testing.T) {
	in := releaseInput("tbl", "bkt/incoming/a.jpg/0055")
	if *in.TableName != "tbl" {
		t.Errorf("table = %q", *in.TableName)
	}
	if *in.ConditionExpression != "#s = :inprog" {
		t.Errorf("condition = %q", *in.ConditionExpression)
	}
	if in.ExpressionAttributeNames["#s"] != "Status" {
		t.Errorf("names = %v", in.ExpressionAttributeNames)
	}
	if v := in.ExpressionAttributeValues[":inprog"].(*types.AttributeValueMemberS).Value; v != "IN_PROGRESS" {
		t.Errorf(":inprog = %q", v)
	}
	if v := in.Key["PK"].(*types.AttributeValueMemberS).Value; v != "EVENT#bkt/incoming/a.jpg/0055" {
		t.Errorf("PK = %q", v)
	}
	if v := in.Key["SK"].(*types.AttributeValueMemberS).Value; v != "EVENT" {
		t.Errorf("SK = %q", v)
	}
}

func TestClaimResultString(t *testing.T) {
	if ClaimAcquired.String() != "acquired" || ClaimDone.String() != "done" || ClaimInProgress.String() != "in_progress" {
		t.Fatal("unexpected ClaimResult strings")
	}
}
