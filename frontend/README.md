# Pi Content Studio frontend

Single-user React/TypeScript workspace for local content requests. No chat, idea
selection, publishing, or model calls are implemented in the browser.

## Run

Use Node.js 20.19+ or 22.12+. Install dependencies with `npm install`, then run
`npm run dev`. `npm run build` performs TypeScript checking and writes `dist/`.
The backend should serve `dist/` on the same origin in production.

For Vite development, copy `.env.example` to `.env.local` and set `PI_API_TARGET`
to the local backend address (default `http://127.0.0.1:8194`). The proxy preserves
the browser's Host and Origin for the backend's local UI check.

`VITE_API_BASE_URL` is empty by default: API and artifact URLs are same-origin.
`VITE_REQUESTS_ENDPOINT_PATH` defaults to `/api/v1/requests`. All HTTP requests
include `X-Pi-UI: 1`. Uploads use `/with-files`, with multipart fields `id`, `text`,
`mode`, and repeated `files`.

## Boundaries

- `src/creation/domain`: immutable request projections, artifacts, explicit submit
  intent, and browser-independent upload metadata validation.
- `src/creation/application`: one Zustand context store owns all gateway and
  assembler calls, polling, selection, submission, and carousel-to-video draft
  preparation. It imports no React.
- `src/creation/infrastructure`: axios gateway, raw API resources, assembler,
  browser file hashing, and session persistence.
- `src/creation/presentation`: one routed smart view and prop-only components.
- `src/shared`: the HTTP base classes and application shell.

## Retry and recovery

The pending UUID and SHA-256 fingerprints are saved to `sessionStorage` before
POST. Double clicks are blocked synchronously. An uncertain response is recovered
with GET; no timer or interceptor repeats POST. An explicit retry first checks the
original UUID, then can send only the same text, mode, files, and UUID. Files need
to be selected again after a reload; browsers do not persist their bytes.
Accepted requests clear the draft. History, result selection, and draft text/mode
are restored within the browser tab.

Polling is sequential and deduplicated: 2 seconds while a request runs, 3 seconds
when disconnected or recovering an uncertain submission, and 10 seconds when
idle. Selection guards prevent a slower response replacing another result.
Video elements have stable request/file keys, so polling does not restart playback.

Carousel-to-video preparation downloads up to eight numbered PNG files and fills
a new video draft. It never submits that draft automatically.
