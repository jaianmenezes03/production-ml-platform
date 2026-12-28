import { FixtureBadge } from "@/components/data/fixture-badge";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { ReviewQueue } from "@/features/reviews/review-queue";
import { REVIEW_CASES, REVIEW_CLOCK } from "@/fixtures/reviews";

export function Component() {
  return (
    <>
      <PageHeader
        title="Review queue"
        description="Investigate and decide on transactions that the model sent to a person."
      />
      <InTopBar>
        <FixtureBadge />
      </InTopBar>
      <ReviewQueue initial={REVIEW_CASES} now={REVIEW_CLOCK} />
    </>
  );
}
