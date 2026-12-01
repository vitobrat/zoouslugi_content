import { Link } from "react-router-dom";
import { paths } from "../../workbench/presentation/paths";

/** Unknown routes return to the single workspace without starting a request. */
export function NotFound() {
  return (
    <section className="panel">
      <h1>Страница не найдена</h1>
      <Link to={paths.home}>Вернуться в студию</Link>
    </section>
  );
}
