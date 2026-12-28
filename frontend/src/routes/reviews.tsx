import { useParams } from "react-router";
import { UnavailableWorkspace } from "@/app/unavailable-workspace";
import { PAGES } from "@/app/pages";
import { NotFound } from "@/components/feedback/not-found";
import { EmptyState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";

const page = PAGES.find((item) => item.path === "/reviews");

export function Component() {
  const { caseId } = useParams();
  if (!page?.missing) throw new Error("The review page has no missing source");
  if (caseId) {
    return (
      <NotFound title="Case not found" to="/reviews" back="Go to the review queue">
        No review service exists, so this address has no case.
      </NotFound>
    );
  }
  return (
    <UnavailableWorkspace
      title="Review Queue"
      description="Human review of suspicious transactions. Read only until a review contract exists."
      missing={page.missing}
    >
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <Panel
          title="Pending reviews"
          description="A queue comes from the server, never from this page."
        >
          <EmptyState title="There is no queue to show">
            <p>No count is shown, because the backend does not provide one.</p>
          </EmptyState>
        </Panel>
        <Panel title="Selected case">
          <EmptyState title="No case is selected">
            <p>
              Approve and decline stay unavailable. A click here would not create a confirmed fraud
              label.
            </p>
          </EmptyState>
        </Panel>
      </div>
    </UnavailableWorkspace>
  );
}
