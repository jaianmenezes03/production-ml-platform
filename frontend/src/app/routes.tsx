import type { RouteObject } from "react-router";
import { LoadingState } from "@/components/feedback/states";
import { NotFound } from "@/components/feedback/not-found";
import { Layout } from "./layout";
import { PAGES } from "./pages";
import { RouteError } from "./route-error";
import { UnavailablePage } from "./unavailable-page";

const missingPages: RouteObject[] = PAGES.flatMap(({ path, title, missing }) =>
  missing ? [{ path, element: <UnavailablePage title={title} missing={missing} /> }] : [],
);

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
          { path: "registry", lazy: () => import("@/routes/registry") },
          { path: "registry/runs", lazy: () => import("@/routes/registry-runs") },
          { path: "registry/benchmarks", lazy: () => import("@/routes/registry-benchmarks") },
          { path: "registry/versions/:number", lazy: () => import("@/routes/registry-version") },
          { path: "registry/attempts/:id", lazy: () => import("@/routes/registry-attempt") },
          { path: "playground", lazy: () => import("@/routes/playground") },
          ...missingPages,
          {
            path: "*",
            element: <NotFound>This address does not belong to any page of the console.</NotFound>,
          },
        ],
      },
    ],
  },
];
