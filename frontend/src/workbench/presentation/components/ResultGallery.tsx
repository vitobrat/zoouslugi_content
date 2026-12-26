import { type ReactNode, useRef, useState } from "react";
import type { Mode, Version, VersionFile } from "../../domain/workbench";
import { Download, numberLabel } from "./Common";

function Caption({ text, mode }: { text: string; mode: Mode }) {
  const [notice, setNotice] = useState("");
  const caption = useRef<HTMLParagraphElement>(null);
  async function copy() {
    setNotice("");
    try {
      await navigator.clipboard.writeText(text);
      setNotice("Скопировано");
    } catch {
      if (!caption.current) return;
      window.getSelection()?.selectAllChildren(caption.current);
      setNotice("Не удалось скопировать. Скопируйте выделенный текст вручную.");
    }
  }
  return <div className="wb-caption">
    <div className="wb-actions">
      <h3>{mode === "video" ? "Описание видео" : "Подпись к карусели"}</h3>
      <button className="wb-link" onClick={copy} data-testid="copy-caption">Скопировать</button>
    </div>
    <div role="status" className="wb-help">{notice}</div>
    <p ref={caption} data-testid="version-description" className="preserve-lines">{text}</p>
  </div>;
}

function Slides({ images }: { images: VersionFile[] }) {
  const [index, setIndex] = useState(0);
  const [failed, setFailed] = useState(false);
  const [missingThumbs, setMissingThumbs] = useState<string[]>([]);
  const strip = useRef<HTMLDivElement>(null);
  const image = images[index];
  const last = images.length - 1;
  function show(next: number, focus = false) {
    if (next < 0 || next > last || next === index) return;
    setIndex(next);
    setFailed(false);
    const thumb = strip.current?.children[next] as HTMLButtonElement | undefined;
    if (focus) thumb?.focus();
    else if (strip.current && thumb) strip.current.scrollLeft = thumb.offsetLeft - strip.current.clientWidth / 2 + thumb.offsetWidth / 2;
  }
  return <div className="wb-slides" role="group" aria-label="Карточки публикации" aria-roledescription="карусель"
    onKeyDown={(e) => {
      if (e.altKey || e.metaKey || e.ctrlKey || e.shiftKey) return;
      const next = new Map([["ArrowLeft", index - 1], ["ArrowRight", index + 1], ["Home", 0], ["End", last]]).get(e.key);
      if (next === undefined) return;
      e.preventDefault();
      show(next, strip.current?.contains(e.target as Node));
    }}>
    <div className="wb-stage">
      {failed ? <div role="alert">Не удалось загрузить карточку.
        <button className="wb-link" onClick={() => setFailed(false)}>Загрузить снова</button>
      </div> : <a href={image.url} target="_blank" rel="noopener noreferrer" aria-label={`Открыть карточку ${index + 1} полностью`}>
        <img key={image.url} data-testid="slide-image" src={image.url} onError={() => setFailed(true)}
          onLoad={() => {
            if (missingThumbs.includes(image.name)) setMissingThumbs((names) => names.filter((name) => name !== image.name));
          }}
          alt={`Карточка ${index + 1} из ${images.length}`} /></a>}
    </div>
    <div className="wb-slide-nav">
      <button aria-disabled={index === 0} onClick={() => show(index - 1)} aria-label="Предыдущая карточка">←</button>
      <span data-testid="slide-position" role="status">Карточка {index + 1} из {images.length}</span>
      <button data-testid="next-slide" aria-disabled={index === last} onClick={() => show(index + 1)} aria-label="Следующая карточка">→</button>
    </div>
    <div ref={strip} className="wb-strip" role="group" aria-label="Карточки по порядку">{images.map((file, i) =>
      <button key={file.name} tabIndex={i === index ? 0 : -1} aria-label={`Показать карточку ${i + 1}`} aria-pressed={i === index}
        data-testid="slide-thumb" onClick={() => show(i)}>
        {!missingThumbs.includes(file.name) && <img alt="" loading="lazy" src={file.url}
          onError={() => setMissingThumbs((names) => [...names, file.name])} />}
        <span>{numberLabel(i + 1)}</span>
      </button>)}</div>
  </div>;
}

function Media({ version, mode }: { version: Version; mode: Mode }) {
  const images = version.images();
  const video = version.video();
  const [failed, setFailed] = useState(false);
  const player = useRef<HTMLVideoElement>(null);
  if (mode === "video" && video) return <div>
    <video ref={player} className="wb-video" src={video.url} controls playsInline preload="metadata"
      onError={() => setFailed(true)} data-testid="result-video" aria-label={`Видео, версия ${version.number}`} />
    {failed && <div role="alert">Не удалось открыть видео.
      <button className="wb-link" onClick={() => { setFailed(false); player.current?.load(); }}>Загрузить снова</button></div>}
  </div>;
  return mode === "carousel" && images.length > 0 ? <Slides images={images} /> : <p role="status">Предпросмотр недоступен</p>;
}

/** Reset media and clipboard state on selection without remounting the focused version control. */
export function ResultGallery({ version, mode, count, controls, children }: {
  version?: Version; mode: Mode; count: number; controls: ReactNode; children: ReactNode;
}) {
  return <section className={version ? "wb-panel wb-gallery" : "wb-waiting"}
    data-testid={version ? "result-gallery" : undefined} data-version-id={version?.id}>
    {version && <div className="wb-section-head">
      {count === 1 ? <h2 data-testid="version-tab" data-id={version.id} data-number={version.number} data-current="true"
        data-original="true">Версия {version.number}<span className="visually-hidden"> · Оригинал</span></h2>
        : <h2>Версия {version.number} из {count}</h2>}
      <Download file={version.download(mode)} mode={mode} />
    </div>}
    {version && <div className="publication-media"><Media key={version.id} version={version} mode={mode} /></div>}
    <div className="publication-content">
      {controls}
      {version && <Caption key={version.id} text={version.description} mode={mode} />}
      {children}
    </div>
  </section>;
}
