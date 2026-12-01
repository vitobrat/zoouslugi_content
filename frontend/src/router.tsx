import { createHashRouter } from "react-router-dom";
import { requestsRoutes } from "./creation/presentation/requests-routes";
import { paths } from "./workbench/presentation/paths";
import { workbenchRoutes } from "./workbench/presentation/routes";
import { Layout } from "./shared/presentation/Layout";
import { NotFound } from "./shared/presentation/NotFound";

/** Context routes are composed here; the shell has no request orchestration. */
export const router = createHashRouter([
  {
    path: paths.home,
    Component: Layout,
    children: [...workbenchRoutes, ...requestsRoutes, { path: "*", Component: NotFound }],
  },
]);
