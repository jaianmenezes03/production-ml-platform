import { Radio } from "lucide-react";
import { useDesignFixture } from "@/components/data/design-profile";
import { FixtureBadge } from "@/components/data/fixture-badge";
import { PageHeader } from "@/components/data/page-header";
import { InTopBar } from "@/components/data/top-bar";
import { Badge } from "@/components/ui/badge";
import { ExternalLink } from "@/components/ui/text-link";
import { Playground } from "@/features/playground/playground";
import { ServiceCheck } from "@/features/playground/service-check";
import { API_GUIDE_URL } from "@/lib/links";

export function Component() {
  const fixture = useDesignFixture();
  return (
    <>
      <PageHeader
        title="Fraud playground"
        description={
          fixture ? (
            "The form is the one of the real contract, and the answer is made up."
          ) : (
            <>
              Sends a made-up transaction to the prediction API on this machine.{" "}
              <ExternalLink href={API_GUIDE_URL}>How to start the API</ExternalLink>
            </>
          )
        }
      >
        {!fixture && <ServiceCheck />}
      </PageHeader>
      <InTopBar>
        {fixture ? (
          <FixtureBadge />
        ) : (
          <Badge tone="accent" className="rounded-full px-2.5 py-1">
            <Radio className="size-3.5" aria-hidden />
            <span>Live</span>
            <span aria-hidden>·</span>
            <span>Local service</span>
          </Badge>
        )}
      </InTopBar>
      <Playground />
    </>
  );
}
