import { PageHeader } from "@/components/data/page-header";
import { UnavailableState } from "@/components/feedback/states";
import { ExternalLink } from "@/components/ui/text-link";
import { ROADMAP_URL } from "@/lib/links";

export function UnavailablePage({
  title,
  phase,
  reason,
}: {
  title: string;
  phase: string;
  reason: string;
}) {
  return (
    <>
      <PageHeader title={title} />
      <div className="border-grid bg-panel rounded-lg border p-4 sm:p-5">
        <UnavailableState title="This page has no source yet" phase={phase}>
          <p>{reason}</p>
          <p>
            <ExternalLink href={ROADMAP_URL}>Roadmap of the platform</ExternalLink>
          </p>
        </UnavailableState>
      </div>
    </>
  );
}
