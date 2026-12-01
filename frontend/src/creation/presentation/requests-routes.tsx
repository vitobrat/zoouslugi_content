import type { RouteObject } from "react-router-dom";
import { StudioView } from "./views/StudioView";

/** Mounts the request workspace as a routed smart view. */
export const requestsRoutes: RouteObject[] = [
  { index: true, Component: StudioView },
];
