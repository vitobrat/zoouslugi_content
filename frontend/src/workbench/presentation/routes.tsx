import { useParams, type RouteObject } from "react-router-dom";
import { Library } from "./views/Library";
import { NewGeneration } from "./views/NewGeneration";
import { GenerationPage } from "./views/GenerationPage";
import { IdeaPage } from "./views/IdeaPage";
import { CreativePage } from "./views/CreativePage";
import { paths } from "./paths";

/** Resets local editors and media selection when the entity identity changes. */
function routeWithId(Page: (props: { id: string }) => React.JSX.Element) {
  return function EntityRoute() {
    const { id = "" } = useParams();
    return <Page key={id} id={id} />;
  };
}

export const workbenchRoutes: RouteObject[] = [
  { index: true, Component: Library },
  { path: paths.newGeneration, Component: NewGeneration },
  { path: "generations/:id", Component: routeWithId(GenerationPage) },
  { path: "ideas/:id", Component: routeWithId(IdeaPage) },
  { path: "creatives/:id", Component: routeWithId(CreativePage) },
];
