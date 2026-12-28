import type { RouteObject } from "react-router";
import { DesignProfile } from "@/components/data/design-profile";
import { DESIGN_FIXTURE } from "@/fixtures/console";
import { Layout } from "./layout";

/** The same shell, with made-up values for the parts that have no source. */
export function DesignLayout() {
  return (
    <DesignProfile value={DESIGN_FIXTURE}>
      <Layout />
    </DesignProfile>
  );
}

/** The pages that have no source in the real console. */
export const designRoutes: RouteObject[] = [
  { path: "reviews/:caseId?", lazy: () => import("@/routes/reviews") },
  { path: "inference", lazy: () => import("@/routes/inference") },
  { path: "monitoring", lazy: () => import("@/routes/monitoring") },
  { path: "incidents", lazy: () => import("@/routes/incidents") },
  { path: "incidents/:incidentId", lazy: () => import("@/routes/incident") },
  { path: "evaluations", lazy: () => import("@/routes/evaluations") },
  { path: "deployments", lazy: () => import("@/routes/deployments") },
];
