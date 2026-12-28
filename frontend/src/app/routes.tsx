import type { RouteObject } from "react-router";
import { LoadingState } from "@/components/feedback/states";
import { NotFound } from "@/components/feedback/not-found";
import { Layout } from "./layout";
import { RouteError } from "./route-error";

export const routes: RouteObject[] = [
  {
    path: "/",
    element: <Layout />,
    // The menu stays when a page fails, unless the failure is in the menu.
    errorElement: <RouteError />,
    hydrateFallbackElement: <LoadingState label="Loading the console" />,
    children: [
      {
        errorElement: <RouteError />,
        children: [
          { index: true, lazy: () => import("@/routes/overview") },
          { path: "playground", lazy: () => import("@/routes/playground") },
          { path: "reviews", lazy: () => import("@/routes/reviews") },
          { path: "reviews/:caseId", lazy: () => import("@/routes/reviews") },
          { path: "models", lazy: () => import("@/routes/registry") },
          { path: "models/runs", lazy: () => import("@/routes/registry-runs") },
          { path: "models/versions/:number", lazy: () => import("@/routes/registry-version") },
          { path: "models/attempts/:id", lazy: () => import("@/routes/registry-attempt") },
          { path: "registry", lazy: () => import("@/routes/registry") },
          { path: "registry/runs", lazy: () => import("@/routes/registry-runs") },
          { path: "registry/benchmarks", lazy: () => import("@/routes/registry-benchmarks") },
          { path: "registry/versions/:number", lazy: () => import("@/routes/registry-version") },
          { path: "registry/attempts/:id", lazy: () => import("@/routes/registry-attempt") },
          { path: "inference", lazy: () => import("@/routes/inference") },
          { path: "inference/:benchmarkId", lazy: () => import("@/routes/inference") },
          { path: "monitoring", lazy: () => import("@/routes/monitoring") },
          { path: "incidents", lazy: () => import("@/routes/incidents") },
          { path: "incidents/:incidentId", lazy: () => import("@/routes/incidents") },
          { path: "evaluations", lazy: () => import("@/routes/evaluations") },
          { path: "evaluations/:runId", lazy: () => import("@/routes/evaluations") },
          { path: "deployments", lazy: () => import("@/routes/deployments") },
          { path: "deployments/:releaseId", lazy: () => import("@/routes/deployments") },
          {
            path: "*",
            element: <NotFound>This address does not belong to any page of the console.</NotFound>,
          },
        ],
      },
    ],
  },
];
