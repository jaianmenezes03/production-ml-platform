import { useParams } from "react-router";
import { UnavailableWorkspace } from "@/app/unavailable-workspace";
import { PAGES } from "@/app/pages";
import { NotFound } from "@/components/feedback/not-found";
import { UnavailableState } from "@/components/feedback/states";
import { Panel } from "@/components/ui/panel";

const page = PAGES.find((item) => item.path === "/evaluations");

export function Component() {
  const { runId } = useParams();
  if (!page?.missing) throw new Error("The evaluation page has no missing source");
  if (runId) {
    return (
      <NotFound title="Evaluation not found" to="/evaluations" back="Go to the evaluation studio">
        Nothing was evaluated, so this address has no run.
      </NotFound>
    );
  }
  return (
    <UnavailableWorkspace
      title="Evaluation Studio"
      description="Judge comparison and case drill-down, from recorded evaluation runs only."
      missing={page.missing}
    >
      <Panel title="Judge comparison">
        <UnavailableState title="No judge was run" phase="the reliability extension">
          <p>
            Deterministic checks, Jev, an LLM judge and the hybrid appear only when recorded. A
            provider that is unavailable is not evaluated, and never shown as passing.
          </p>
        </UnavailableState>
      </Panel>
      <Panel title="Evaluation matrix">
        <UnavailableState title="No criteria results" phase="the reliability extension">
          <p>
            Pass, fail, needs review, blocked, not evaluated and provider unavailable stay distinct.
          </p>
        </UnavailableState>
      </Panel>
    </UnavailableWorkspace>
  );
}
