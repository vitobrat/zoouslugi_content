import { useState } from "react";
import type { Mode, Version } from "../../domain/workbench";
import { Download, numberLabel } from "./Common";

/** Displays files from exactly one version and preserves playback between polls. */
export function ResultGallery({ version, mode }: { version: Version; mode: Mode }) {
  const [index, setIndex] = useState(0);
  const images = version.images();
  const image = images[index];
  const video = version.video();
  return <section className="wb-panel wb-gallery" data-testid="result-gallery" data-version-id={version.id}>
    <div className="wb-section-head"><h2>Результат <span>· версия {version.number}</span></h2>
      <Download file={version.download(mode)} mode={mode} /></div>
    <div className="wb-result-body">
      {mode === "video" && video && <video className="wb-video" src={video.url} controls playsInline preload="metadata"
        data-testid="result-video" aria-label={`Видео, версия ${version.number}`} />}
      {mode === "carousel" && image && <div className="wb-slides">
        <div className="wb-stage"><a href={image.url} target="_blank" rel="noopener noreferrer" aria-label={`Открыть карточку ${index + 1} полностью`}>
          <img data-testid="slide-image" src={image.url} alt={`Карточка ${index + 1} из ${images.length}`} /></a></div>
        <div className="wb-slide-nav"><button disabled={index === 0} onClick={() => setIndex(index - 1)} aria-label="Предыдущая карточка">←</button>
          <span data-testid="slide-position" aria-live="polite">Карточка {index + 1} из {images.length}</span>
          <button data-testid="next-slide" disabled={index + 1 >= images.length} onClick={() => setIndex(index + 1)} aria-label="Следующая карточка">→</button></div>
        <div className="wb-strip" aria-label="Карточки по порядку">{images.map((file, i) => <button key={file.name}
          type="button" aria-label={`Показать карточку ${i + 1}`} aria-pressed={i === index} data-testid="slide-thumb"
          onClick={() => setIndex(i)}><img alt="" loading="lazy" src={file.url} /><span>{numberLabel(i + 1)}</span></button>)}</div>
      </div>}
      <div className="wb-caption"><h3>{mode === "video" ? "Описание видео" : "Подпись к карусели"}</h3>
        <p data-testid="version-description" className="preserve-lines">{version.description}</p></div>
    </div>
  </section>;
}
