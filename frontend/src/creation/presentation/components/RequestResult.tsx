import type { ContentRequest } from "../../domain/model/content-request.entity";
import { formatStartedAt } from "../format";

interface RequestResultProps {
  request: ContentRequest;
  preparingVideo: boolean;
  prepareDisabled: boolean;
  onVideoRequested: () => void;
}

/** Renders approved artifact URLs as media, never interpreting the answer as HTML. */
export function RequestResult({ request, preparingVideo, prepareDisabled, onVideoRequested }: RequestResultProps) {
  const images = request.images();
  const videos = request.videos();
  const canPrepareVideo = request.canPrepareVideo();
  const answer = request.answer || (request.isRunning()
    ? "Pi готовит ответ. Можно закрыть страницу и вернуться позже."
    : "Ответ не содержит текста.");

  return (
    <article id="result" className="result panel" aria-labelledby="result-heading" aria-busy={request.isRunning()}>
      <div className="section-heading">
        <div className="result-title">
          <span className={`status-badge status-badge--${request.status}`}>{request.statusLabel()}</span>
          <h2 id="result-heading">Результат</h2>
        </div>
        <span className="muted small">{formatStartedAt(request.startedAt)}</span>
      </div>
      <details className="brief-details" open>
        <summary>Исходный запрос{request.mode === "video" ? " · Видео" : request.mode === "carousel" ? " · Карусель" : ""}</summary>
        <p id="brief" className="preserve-lines">{request.text}</p>
        {request.attachments.length > 0 && (
          <p id="context" className="muted small">
            Вложения: {request.attachments.map((attachment) => attachment.name).join(", ")}
          </p>
        )}
      </details>
      <p id="answer" className="answer preserve-lines">{answer}</p>
      {videos.length > 0 && (
        <section id="videos" className="video-grid" aria-label="Готовые видео">
          {videos.map((artifact) => (
            <figure key={`${request.id}/${artifact.name}`}>
              <video
                controls
                playsInline
                preload="metadata"
                src={artifact.url}
                aria-label={artifact.name}
              >
                Ваш браузер не поддерживает видео. <a href={artifact.url} download={artifact.name}>Скачать MP4</a>
              </video>
              <figcaption>{artifact.name}</figcaption>
            </figure>
          ))}
        </section>
      )}
      {images.length > 0 && (
        <section id="images" className="image-grid" aria-label="Готовые изображения">
          {images.map((artifact) => (
            <figure key={`${request.id}/${artifact.name}`}>
              <a href={artifact.url} target="_blank" rel="noopener noreferrer" aria-label={`Открыть ${artifact.name}`}>
                <img src={artifact.url} alt={artifact.name} loading="lazy" decoding="async" />
              </a>
              <figcaption>{artifact.name}</figcaption>
            </figure>
          ))}
        </section>
      )}
      {canPrepareVideo && (
        <div className="remix">
          <button
            id="remix"
            type="button"
            className="button-secondary"
            disabled={prepareDisabled}
            onClick={onVideoRequested}
          >{preparingVideo ? "Прикрепляем карточки…" : "Сделать ролик из этой карусели"}</button>
          <p className="muted small">Карточки попадут в новый запрос. Генерация начнётся только после отправки.</p>
        </div>
      )}
      {request.caption && (
        <details id="captionBox" className="caption-box" open>
          <summary>Подпись к публикации</summary>
          <p id="caption" className="preserve-lines">{request.caption}</p>
        </details>
      )}
      {request.artifacts.length > 0 && (
        <section className="download-section" aria-label="Скачать готовые материалы">
          <h3>Скачать материалы</h3>
          <div id="links" className="download-links">
            {request.artifacts.map((artifact) => (
              <a
                key={`${request.id}/${artifact.name}`}
                href={artifact.url}
                download={artifact.name}
                className={artifact.isArchive() ? "download-link download-link--archive" : "download-link"}
              >
                <span aria-hidden="true">↓</span>
                {artifact.isArchive() ? `Скачать ZIP · ${artifact.name}` : artifact.name}
              </a>
            ))}
          </div>
        </section>
      )}
    </article>
  );
}
