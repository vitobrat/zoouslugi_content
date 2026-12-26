import type { ContentRequest } from "../../domain/model/content-request.entity";
import type { Artifact } from "../../domain/model/artifact";
import { formatStartedAt } from "../format";

interface RequestResultProps {
  request: ContentRequest;
}

/** Only the verified caption and published files are results. */
export function RequestResult({ request }: RequestResultProps) {
  const images = request.images();
  const videos = request.videos();
  const archives = request.artifacts.filter((file) => file.isArchive());
  const files = request.artifacts.filter((file) => !file.isArchive());
  const documents = files.filter((file) => !file.isVideo() && !file.isImage() && file.name !== "Подпись.txt");
  function downloadLabel(file: Artifact) {
    if (file.isArchive()) return archives.length === 1 ? "Скачать ZIP" : `ZIP ${archives.indexOf(file) + 1}`;
    if (file.isImage()) return `Изображение ${images.indexOf(file) + 1}`;
    if (file.isVideo()) return `Видео ${videos.indexOf(file) + 1} · MP4`;
    if (file.name === "Подпись.txt") return "Подпись · TXT";
    return `Документ ${documents.indexOf(file) + 1} · ${file.name.split(".").pop()?.toUpperCase()}`;
  }

  return (
    <article id="result" className="result panel" aria-labelledby="result-heading" aria-busy={request.isRunning()}>
      <div className="section-heading">
        <div className="result-title">
          <h2 id="result-heading">{request.mode === "video" ? "Видео" : request.mode === "carousel" ? "Карусель" : "Результат"}</h2>
          <span role="status" className={`status-badge status-badge--${request.status}`}>{request.statusLabel()}</span>
        </div>
        <span className="muted small">{formatStartedAt(request.startedAt)}</span>
      </div>
      {request.isRunning() && <p className="muted">Материалы готовятся. Можно вернуться позже.</p>}
      {!request.isRunning() && !request.artifacts.length && !request.caption &&
        <p className="muted">Для этого запроса нет готовых файлов или подписи.</p>}
      {videos.length > 0 && (
        <section id="videos" className="video-grid" aria-label="Готовые видео">
          {videos.map((artifact, index) => (
            <figure key={`${request.id}/${artifact.name}`}>
              <video
                controls
                playsInline
                preload="metadata"
                src={artifact.url}
                aria-label={`Видео ${index + 1}`}
              >
                Ваш браузер не поддерживает видео. <a href={artifact.url} download={artifact.name}>Скачать MP4</a>
              </video>
            </figure>
          ))}
        </section>
      )}
      {images.length > 0 && (
        <section id="images" className="image-grid" aria-label="Готовые изображения">
          {images.map((artifact, index) => (
            <figure key={`${request.id}/${artifact.name}`}>
              <a href={artifact.url} target="_blank" rel="noopener noreferrer" aria-label={`Открыть изображение ${index + 1}`}>
                <img src={artifact.url} alt={`Изображение ${index + 1}`} loading="lazy" decoding="async" />
              </a>
            </figure>
          ))}
        </section>
      )}
      {request.caption && (
        <section id="captionBox" className="caption-box">
          <h3>Подпись к публикации</h3>
          <p id="caption" className="preserve-lines">{request.caption}</p>
        </section>
      )}
      {request.artifacts.length > 0 && (
        <section className="download-section" aria-label="Скачать готовые материалы">
          <h3>Скачать материалы</h3>
          <div id="links" className="download-links">
            {[...archives, ...files].map((artifact) => (
              <a
                key={`${request.id}/${artifact.name}`}
                href={artifact.url}
                download={artifact.name}
                className={artifact.isArchive() ? "download-link download-link--archive" : "download-link"}
              >
                <span aria-hidden="true">↓</span>
                {downloadLabel(artifact)}
              </a>
            ))}
          </div>
        </section>
      )}
      <details className="brief-details">
        <summary>Исходный запрос</summary>
        <p id="brief" className="preserve-lines">{request.text}</p>
        {request.attachments.length > 0 && (
          <p id="context" className="muted small">
            Вложения: {request.attachments.map((attachment) => attachment.name).join(", ")}
          </p>
        )}
      </details>
    </article>
  );
}
