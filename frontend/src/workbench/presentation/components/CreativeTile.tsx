import { Link } from "react-router-dom";
import type { Creative, CreativeRow, Mode } from "../../domain/workbench";
import { paths } from "../paths";
import { publicError } from "../publicError";
import "../creative.css";
import { Download, numberLabel, StatusChip } from "./Common";

interface Props {
  row: CreativeRow;
  mode: Mode;
  detail?: Creative;
  locked: boolean;
  favorite: () => void;
}

/** Separates a complete execution from the individual cards inside its carousel. */
export function CreativeTile({ row, mode, detail, locked, favorite }: Props) {
  const version = detail?.versions.find((v) => v.id === row.currentId);
  const image = version?.images()[0];
  const video = version?.video();
  return <article className="wb-tile publication-tile" data-testid="creative-tile" data-id={row.id} data-status={row.status} data-slot={row.slot}>
    <Link to={paths.creative(row.id)} className="wb-tile-link" data-testid="open-creative">
      <div className={`wb-thumb wb-thumb--${mode}`} aria-hidden="true">
        {image ? <img src={image.url} loading="lazy" alt="" /> : video ? <video muted playsInline preload="metadata" src={video.url} />
          : <span>{numberLabel(row.slot)}</span>}
      </div>
      <div className="wb-tile-body"><StatusChip value={row.status} />
        <h3>{row.planningCount ? "Подготовка серии" : row.title || `Вариант ${row.slot}`}</h3>
        {row.error && <p className="wb-tile-error">{publicError(row.error)}</p>}</div>
    </Link>
    <div className="wb-tile-actions"><button className="wb-link" type="button" data-testid="favorite"
      aria-pressed={row.favorite} disabled={locked} onClick={favorite}>{row.favorite ? "★ Отмечен" : "☆ Отметить"}</button>
      <Download file={version?.download(mode)} mode={mode} /></div>
  </article>;
}
