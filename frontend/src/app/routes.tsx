import { redirect, type RouteObject } from "react-router";
import { NotFound } from "@/components/feedback/not-found";
import { LoadingState } from "@/components/feedback/states";
import { BenchmarkLevels } from "@/features/inference/benchmark-levels";
import { Layout } from "./layout";
import { PAGES } from "./pages";
import { RouteError } from "./route-error";
import { UnavailablePage } from "./unavailable-page";

const missingPages: RouteObject[] = PAGES.flatMap(({ path, heading, missing }) =>
  missing
    ? [
        {
          path,
          element: (
            <UnavailablePage title={heading} missing={missing}>
              {path === "/inference" ? <BenchmarkLevels /> : undefined}
            </UnavailablePage>
          ),
        },
      ]
    : [],
);

/** The addresses of the first console, which can be in a pull request or in a bookmark. */
const movedPages: RouteObject[] = [
  { path: "registry", to: () => "/models" },
  { path: "registry/runs", to: () => "/models/runs" },
  { path: "registry/benchmarks", to: () => "/inference" },
  { path: "registry/versions/:id", to: (id: string) => `/models/versions/${id}` },
  { path: "registry/attempts/:id", to: (id: string) => `/models/attempts/${id}` },
].map(({ path, to }) => ({
  path,
  loader: ({ params, request }) =>
    redirect(to(encodeURIComponent(params["id"] ?? "")) + new URL(request.url).search),
}));

export const routesWith = (layout: RouteObject["element"], pages: RouteObject[]): RouteObject[] => [
  {
    path: "/",
    element: layout,
    // The menu stays when a page fails, unless the failure is in the menu.
    errorElement: <RouteError />,
    hydrateFallbackElement: <LoadingState label="Loading the console" />,
    children: [
      {
        errorElement: <RouteError />,
        children: [
          { index: true, lazy: () => import("@/routes/overview") },
          { path: "results", lazy: () => import("@/routes/results") },
          { path: "playground", lazy: () => import("@/routes/playground") },
          { path: "models", lazy: () => import("@/routes/models") },
          { path: "models/versions", lazy: () => import("@/routes/model-versions") },
          { path: "models/promotion", lazy: () => import("@/routes/model-promotion") },
          { path: "models/runs", lazy: () => import("@/routes/model-runs") },
          { path: "models/versions/:number", lazy: () => import("@/routes/model-version") },
          { path: "models/attempts/:id", lazy: () => import("@/routes/model-attempt") },
          ...pages,
          ...movedPages,
          {
            path: "*",
            element: <NotFound>This address does not belong to any page of the console.</NotFound>,
          },
        ],
      },
    ],
  },
];

async function designProfile(): Promise<RouteObject[]> {
  const { DesignLayout, designRoutes } = await import("./design-routes");
  return routesWith(<DesignLayout />, designRoutes);
}

/**
 * `--mode design-fixture` gives the design profile. In any other build this comparison is false
 * when it is built. The import is inside the branch, because a static one would leave the made-up
 * data in the files. e2e/design.spec.ts checks it.
 */
export const routes: RouteObject[] =
  import.meta.env.MODE === "design-fixture"
    ? await designProfile()
    : routesWith(<Layout />, missingPages);
