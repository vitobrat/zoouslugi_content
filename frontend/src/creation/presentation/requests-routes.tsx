import type { RouteObject } from "react-router-dom";
import { StudioView } from "./views/StudioView";
import { requestsPaths } from "./requests-paths";

/** Mounts the request workspace as a routed smart view. */
export const requestsRoutes: RouteObject[] = [
  { path: requestsPaths.studio(), Component: StudioView },
];
