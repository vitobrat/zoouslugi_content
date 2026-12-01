import { createBrowserRouter } from "react-router-dom";
import { requestsRoutes } from "./creation/presentation/requests-routes";
import { requestsPaths } from "./creation/presentation/requests-paths";
import { Layout } from "./shared/presentation/Layout";
import { NotFound } from "./shared/presentation/NotFound";

/** Context routes are composed here; the shell has no request orchestration. */
export const router = createBrowserRouter([
  {
    path: requestsPaths.studio(),
    Component: Layout,
    children: [...requestsRoutes, { path: "*", Component: NotFound }],
  },
]);
