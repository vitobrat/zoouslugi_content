"""Find public Instagram references and return disposable visual previews."""

import base64
import fcntl
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from itertools import islice
from pathlib import Path
from statistics import median
from urllib.parse import urlsplit

import requests
from ddgs import DDGS
from ddgs.exceptions import DDGSException, RatelimitException
from instaloader import Instaloader, Post, Profile
from instaloader.exceptions import InstaloaderException
from lxml import html
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]
if __package__:
    from .public_web import offline_only
else:  # The extension launches this file with python -I.
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from public_web import offline_only

LINK = re.compile(r"https://(?:www\.)?instagram\.com/(p|reel)/([A-Za-z0-9_-]{1,32})/?")


def result_url(row: dict) -> str:
    """Unwrap Brave's public confirmation page without visiting the destination."""
    url = row["href"]
    if offline_only(url):
        return ""
    if re.fullmatch(r"/go/v1/[a-zA-Z0-9_-]{1,4096}", url):
        try:
            response = requests.get("https://search.brave.com" + url, allow_redirects=False, timeout=5)
            if response.is_redirect:
                return response.headers.get("Location", "")
            links = html.fromstring(response.content).xpath("//a[starts-with(@href,'https://')]/@href")
            return links[0] if links else ""
        except (requests.RequestException, ValueError):
            return ""
    return url


def public_article(url: str) -> bool:
    """Keep public index leads separate from the local product archive."""
    if offline_only(url):
        return False
    addr = urlsplit(url)
    host = addr.hostname or ""
    return bool(addr.scheme == "https" and re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,63}", host)
                and addr.netloc == host and not host.endswith((".local", ".internal", ".localhost"))
                and not (host == "instagram.com" or host.endswith(".instagram.com"))
                and not re.search(r"[\s\\]", url) and len(url) <= 2048)


def engagement(post: Post) -> dict:
    """Read public context from the existing node, without fetching extra fields."""
    data = post._node

    def count(field):
        value = data.get(field)
        return value if type(value) is int and value >= 0 else None

    hidden = data.get("like_and_view_counts_disabled")
    media = {1: "photo", 2: "video", 8: "carousel"}.get(data.get("media_type"))
    user = data.get("user") or {}
    author = user.get("username") if isinstance(user, dict) else None
    result = {
        "author": author if isinstance(author, str) and re.fullmatch(r"[a-zA-Z0-9._]{1,30}", author) else None,
        "media": media,
        "likes": None if hidden else count("like_count"),
        "comments": count("comment_count"),
    }
    if media == "video":
        duration = data.get("video_duration")
        if type(duration) in (float, int) and 0 < duration <= 86400:
            result["duration"] = duration
        result["views"] = None if hidden else count("view_count")
        result["plays"] = None if hidden else count("play_count")
    timestamp = count("taken_at")
    if timestamp and timestamp <= time.time():
        result["published"] = datetime.fromtimestamp(timestamp, UTC).date().isoformat()
    return result


def peer_medians(rows: list[dict]) -> list[dict]:
    """Describe one profile page, counting each post once per available metric."""
    groups = {}
    for position, row in enumerate(rows, 1):
        if row.get("author") and row.get("media"):
            group = groups.setdefault((row["author"].lower(), row["media"]), {})
            group.setdefault(row["url"], (position, row))
    summaries = []
    for (author, media), items in groups.items():
        stats = {}
        for field in ("likes", "comments", "views", "plays"):
            values = [row[field] for _, row in items.values() if row.get(field) is not None]
            if len(values) >= 4:
                stats[field] = {"n": len(values), "median": median(values)}
        if stats:
            summaries.append({"author": author, "media": media,
                              "positions": [pos for pos, _ in items.values()], **stats})
    return summaries


def preview_counts(row: dict) -> dict:
    """Keep useful discovery metadata from the same public request as the counts."""
    try:
        with Instaloader(max_connection_attempts=1, request_timeout=(3, 5), quiet=True) as loader:
            post = Post.from_shortcode(loader.context, LINK.fullmatch(row["url"])[2])
            return post_summary(post, row)
    except (InstaloaderException, requests.RequestException, KeyError, TypeError, ValueError):
        return {**row, "likes": None, "comments": None}


def post_summary(post: Post, row: dict) -> dict:
    """Extract only metadata already present in the search or profile response."""
    data = post._node
    result = {**row, **engagement(post)}
    kind = result["media"]
    items = data.get("carousel_media") or []
    caption = data.get("caption") or {}
    if isinstance(caption, dict):
        result["caption"] = (caption.get("text") or "")[:360]
    result["total_items"] = len(items) or (1 if kind in {"photo", "video"} else None)
    cover = items[0] if items else data
    versions = (cover.get("image_versions2") or {}).get("candidates") or []
    choices = [v for v in versions if isinstance(v.get("url"), str)]
    if choices:
        sized = [v for v in choices if isinstance(v.get("width"), int)]
        result["_cover"] = (min(sized, key=lambda v: abs(v["width"] - 240)) if sized else choices[0])["url"]
    return result


def profile_name(value: str) -> str:
    """Accept an account name or its public Instagram URL, never a custom host."""
    match = re.fullmatch(r"(?:https://(?:www\.)?instagram\.com/|@)?([a-z0-9._]{1,30})/?(?:\?hl=[\w-]+)?",
                         value.strip().lower(), re.ASCII)
    if not match or match[1].strip(".") != match[1] or ".." in match[1]:
        raise ValueError("Нужно имя аккаунта Instagram.")
    return match[1]


def profile(name: str, page: int) -> dict:
    """Read one bounded window of the public grid, including collaborations."""
    if type(page) is not int or not 1 <= page <= 5:
        raise ValueError("Неверная страница.")
    results = []
    with Instaloader(max_connection_attempts=1, request_timeout=(4, 9), quiet=True) as loader:
        account = Profile.from_username(loader.context, name)
        if account.is_private:
            raise ValueError("Закрытый профиль.")
        for post in islice(account.get_posts(), (page - 1) * 12, page * 12):
            kind = "reel" if post.typename == "GraphVideo" else "p"
            url = f"https://www.instagram.com/{kind}/{post.shortcode}/"
            if LINK.fullmatch(url):
                results.append(post_summary(post, {"url": url}))
        bio = (account.biography or "")[:360]
    images = [(n, row.pop("_cover", None)) for n, row in enumerate(results, 1)]
    deadline = time.monotonic() + 12

    def bounded_cover(pair):
        return cover_preview(pair) if time.monotonic() < deadline else None

    with ThreadPoolExecutor(max_workers=3) as pool:
        frames = [f for f in pool.map(bounded_cover, images) if f]
    reply = {"profile": name, "bio": bio, "page": page, "results": results, "frames": frames}
    if context := peer_medians(results):
        reply["peer_medians"] = context
        reply["scope"] = ("Медианы по автору и формату только на этой странице, включая сам пост. "
                          "Сверь даты и тему. Запуски (plays) отдельно от просмотров (views). "
                          "Сравни отклик у подходящих примеров, не делай вывод о продажах.")
    return reply


def shared_read(group: Path, key: tuple, load) -> dict:
    """Share identical public reads only among authors of the same brief."""
    cache = group / "public"
    cache.mkdir(exist_ok=True, mode=0o700)
    path = cache / hashlib.sha256(json.dumps(key).encode()).hexdigest()
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if path.exists() and time.time() - path.stat().st_mtime < 1800:
            return {**json.loads(path.read_bytes()), "cached": True}
        try:
            result = load()
        except (InstaloaderException, requests.RequestException, ValueError, OSError) as exc:
            result = {"error": f"Референс недоступен ({type(exc).__name__})."}
        with tempfile.NamedTemporaryFile(dir=cache, delete=False, mode="w") as stream:
            json.dump(result, stream, ensure_ascii=False)
        os.replace(stream.name, path)
        return result


def profile_hints(urls: list[str], *, origin: str = "") -> list[str]:
    """Return possible profile inputs, never verified authors or viewed posts."""
    reserved = {
        "about", "accounts", "ads", "api", "challenge", "channels", "create", "developer", "direct",
        "directory", "download", "emails", "explore", "help", "legal", "login", "oauth", "p", "popular", "privacy",
        "reel", "reels", "share", "signup", "stories", "tags", "terms", "tv", "web",
    }
    hints = []
    for url in urls:
        path = url.partition("?")[0].partition("#")[0]
        match = re.fullmatch(
            r"https://(?:www\.)?instagram\.com/([a-z0-9_][a-z0-9_.]{0,29})"
            r"(?:/reels|/(?:p|reels?)/[a-z0-9_-]{11})?/?", path, re.ASCII | re.I)
        if not match:
            continue
        name = match[1].lower()
        if name == origin or name in reserved or name.endswith(".") or ".." in name or name in hints:
            continue
        hints.append(name)
        if len(hints) == 6:
            break
    return hints


def indexed_post(url: str, kind: str, *, aliases: bool = True) -> str | None:
    """Canonicalize public permalinks, ignoring index aliases and tracking data."""
    path = url.partition("?")[0]
    if aliases:
        path = path.partition("#")[0]
    if direct := LINK.fullmatch(path):
        return f"https://www.instagram.com/{kind}/{direct[2]}/" if direct[1] == kind else None
    if not aliases:
        return None
    # Modern aliases use an 11-character shortcode. Skip hub paths like /reels/audio/.
    match = re.fullmatch(
        r"https://(?:www\.)?instagram\.com/(?:([A-Za-z0-9_][A-Za-z0-9_.]{0,29})/)?"
        r"(p|reels?)/([A-Za-z0-9_-]{11})/?", path)
    if not match or match[2].removesuffix("s") != kind:
        return None
    if (match[1] or "").lower() in {"share", "accounts", "stories", "explore", "direct"}:
        return None
    return f"https://www.instagram.com/{kind}/{match[3]}/"


def reel_neighbors(rows: list[dict], anchor: dict) -> tuple[list[dict], list[str]]:
    """Surface other creators first, keeping index order within each duration band."""
    origin = (anchor.get("author") or "").lower()
    seconds = anchor.get("duration")
    ranked = []
    for rank, row in enumerate(rows, 1):
        author = (row.get("author") or "").lower()
        if author and author == origin:
            continue
        if row.get("media") not in (None, "video"):
            continue
        if "/p/" in row["url"] and row.get("media") != "video":
            continue
        length = row.get("duration")
        # A long explainer is not a close cut for a short reaction, or vice versa.
        band = 1
        if seconds and length:
            band = 0 if seconds / 2 <= length <= seconds * 2 else 2
        verified = author and row.get("media") == "video"
        ranked.append((not verified, band, rank, author if verified else "", row))
    first, rest, authors = [], [], []
    for _, _, _, author, row in sorted(ranked):
        if author and author not in authors:
            first.append(row)
            authors.append(author)
        else:
            rest.append(row)
    return first + rest, authors


def search(query: str, kind: str, *, compare: bool = False, region: str = "auto",
           page: int = 1, covers: bool = False, anchor: dict | None = None) -> dict:
    """Keep only direct Instagram links from the public web index."""
    if offline_only(query):
        raise ValueError("Для ЗооУслуг используй только локальные материалы.")
    if kind not in {"p", "reel", "web"} or not 1 <= len(query.strip()) <= 160:
        raise ValueError("Нужны тема и формат поиска.")
    if region not in {"auto", "ru-ru", "us-en"} or type(page) is not int or not 1 <= page <= 5:
        raise ValueError("Неверный регион или номер страницы.")
    index_urls = []
    pending = {}
    excluded = set()
    if anchor is not None:
        seed = LINK.fullmatch(anchor.get("url", ""))
        if not compare or kind != "reel" or not seed:
            raise ValueError("Для поиска по образцу нужен просмотренный Reel.")
        excluded = {seed[2], *anchor.get("grid", [])}
    if region == "auto":
        region = "us-en" if compare and not re.search("[а-яё]", query, re.I) else "ru-ru"
    phrase = query if kind == "web" else f"site:instagram.com/{kind}/ {query}"
    instagram = compare and kind != "web"
    began = time.monotonic()
    queries = []
    indexed_urls = []
    origin = ((anchor or {}).get("author") or "").lower()
    partial = None
    found = {}
    # Match the gateway allowlist. DDGS auto may select other engines.
    for backend in ("brave", "duckduckgo"):
        if queries:
            time.sleep(0.35)
            if instagram:
                phrase = f"site:instagram.com {query}"
        queries.append(phrase)
        try:
            rows = DDGS(timeout=8).text(phrase, region=region, backend=backend, max_results=10, page=page)
        except RatelimitException:
            raise
        except (DDGSException, requests.Timeout) as error:
            # A failed wider search must not discard leads from the first attempt.
            if pending or (instagram and profile_hints(indexed_urls, origin=origin)):
                partial = type(error).__name__
                break
            if len(queries) == 2 or (instagram and time.monotonic() - began > 12):
                raise
            continue
        with ThreadPoolExecutor(max_workers=3) as pool:
            for row, url in zip(rows, pool.map(result_url, rows)):
                indexed_urls.append(url)
                if kind == "web":
                    if not public_article(url):
                        continue
                elif anchor is not None:
                    url = indexed_post(url, "reel") or indexed_post(url, "p")
                    if not url:
                        continue
                    index_urls.append([len(queries), url])
                    kind_found, code = LINK.fullmatch(url).groups()
                    if code in excluded:
                        continue
                    if kind_found == "p":
                        pending.setdefault(code, {"url": url, "title": row["title"][:300],
                                                  "snippet": (row.get("body") or "")[:320]})
                        continue
                    excluded.add(code)
                elif not (url := indexed_post(url, kind, aliases=instagram)):
                    continue
                if instagram and url in found:
                    continue
                found[url] = {"url": url, "title": row["title"][:300]}
                if compare:
                    found[url]["snippet"] = (row.get("body") or "")[:320]
        if found or not instagram or time.monotonic() - began > 12:
            break
    # Fill spare slots with post URLs; only a public video node can confirm them.
    for code, row in pending.items():
        if code not in excluded:
            found[row["url"]] = row
    results = list(found.values())[:6]
    reply = {"attempts": len(queries)}
    if partial:
        reply["partial"] = f"Вторая попытка не удалась ({partial}). Вот что нашлось с первой."
    if compare:
        reply.update(region=region, page=page)
    if instagram:
        reply["queries"] = queries
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(preview_counts, results))
        if anchor is not None:
            results, authors = reel_neighbors(results, anchor)
            reply.update(like=anchor["url"], authors=authors, index_urls=index_urls,
                         scope="Порядок учитывает автора и длину ролика, когда они известны. "
                               "Место в выдаче не означает сходства идей. "
                               "Сравни через view с исходным роликом: что именно делает герой и почему? "
                               "Для объяснения — что и как показывают, чтобы зритель понял?")
        images = [(n, row.pop("_cover", None)) for n, row in enumerate(results, 1)]
        if covers:
            with ThreadPoolExecutor(max_workers=3) as pool:
                reply["frames"] = [f for f in pool.map(cover_preview, images) if f]
    if compare and (hints := profile_hints(indexed_urls, origin=origin)):
        reply["profile_hints"] = hints
        if not results:
            reply["next"] = ("Это имена из адресов, не проверенные авторы. В profile найди публикацию "
                             "с той же ситуацией или наглядным объяснением и проверь её через view.")
    return {**reply, "results": results}


def cover_preview(pair: tuple[int, str | None]) -> dict | None:
    """Attach a small preview without leaking signed CDN links to the model."""
    index, url = pair
    if not url:
        return None
    try:
        with Image.open(io.BytesIO(fetch_media(url, 2 << 20, timeout=(2, 3)))) as image:
            if image.width * image.height > 8_000_000:
                return None
            image.thumbnail((180, 220))
            buf = io.BytesIO()
            image.convert("RGB").save(buf, "JPEG", quality=70)
            return {"label": f"Превью результата №{index}", "jpeg": base64.b64encode(buf.getvalue()).decode()}
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def read_article(url: str) -> dict:
    """Reject remote readers: their redirects cannot be controlled locally."""
    raise ValueError("Внешнее чтение отключено. Открой публикацию Instagram через view.")


def article_excerpt(text: str) -> str:
    """Extract nearby copy from an already available text snapshot."""
    lines = [line for line in map(str.strip, text.splitlines()) if line]
    body = {i for i, line in enumerate(lines) if len(line) >= 40}
    size = sum(len(lines[i]) + 1 for i in body) - 1
    if size < 200:
        raise ValueError("Недостаточно текста для разбора.")
    # Keep nearby headlines and calls to action without displacing body text.
    budget = min(600, 10000 - size)
    nearby = set()
    for i, line in enumerate(lines):
        if budget <= 0:
            break
        if i in body or (i - 1 not in body and i + 1 not in body):
            continue
        if len(line) < budget and any(c.isalpha() for c in line) and not re.search(r"@|://|(?:\d\D*){7}", line):
            nearby.add(i)
            budget -= len(line) + 1
    excerpt = "\n".join(line for i, line in enumerate(lines) if i in body or i in nearby)[:10000]
    return excerpt


def fetch_media(url: str, limit: int, *, timeout: tuple[int, int] = (5, 10)) -> bytes:
    """Fetch a bounded public media file, without credentials or redirects."""
    address = urlsplit(url)
    if (offline_only(url) or address.scheme != "https" or address.netloc != address.hostname
            or not (address.hostname or "").endswith((".cdninstagram.com", ".fbcdn.net"))):
        raise ValueError("Недоступный источник медиа.")
    with requests.get(url, stream=True, timeout=timeout, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("Медиафайл недоступен.")
        data = bytearray()
        for chunk in response.iter_content(64 * 1024):
            if len(data) + len(chunk) > limit:
                raise ValueError("Медиафайл слишком велик для предпросмотра.")
            data.extend(chunk)
    return bytes(data)


def photo_preview(url: str) -> bytes:
    """Prepare a readable slide without returning the full-size asset."""
    with Image.open(io.BytesIO(fetch_media(url, 12 << 20))) as image:
        if image.width * image.height > 32_000_000:
            raise ValueError("Слишком большое изображение.")
        image.thumbnail((800, 900))
        preview = io.BytesIO()
        ImageOps.exif_transpose(image).convert("RGB").save(preview, format="JPEG", quality=78)
        return preview.getvalue()


def video_frames(url: str, directory: Path, at: float | None = None) -> list[tuple[str, bytes]]:
    """Sample actual frames and report their positions instead of claiming playback."""
    video = directory / "reference.mp4"
    video.write_bytes(fetch_media(url, 48 << 20))
    args = ["-v", "error", "-protocol_whitelist", "file,pipe", "-f", "mov"]
    probe = ROOT / "node_modules/@ffprobe-installer/linux-x64/ffprobe"
    ffmpeg = ROOT / "node_modules/@ffmpeg-installer/linux-x64/ffmpeg"
    duration = float(subprocess.check_output([probe, *args, "-show_entries", "format=duration",
                                              "-of", "csv=p=0", video], timeout=6))
    if at is not None and not 0 <= at < duration:
        raise ValueError("Время вне ролика.")

    def sample(second: float, timeout: int = 8) -> tuple[str, bytes]:
        frame = subprocess.check_output([ffmpeg, *args, "-ss", str(second), "-i", video, "-frames:v", "1",
                                         "-vf", "scale=480:640:force_original_aspect_ratio=decrease",
                                         "-f", "image2pipe", "-vcodec", "mjpeg", "pipe:1"], timeout=timeout)
        if not frame:
            raise ValueError("Кадр недоступен.")
        return f"{second:.1f} с из {duration:.1f} с", frame

    if at is not None:
        return [sample(at), *(sample(at + offset) for offset in (0.5, 1, 2) if at + offset < duration - 0.1)]
    frames = [sample(duration * fraction) for fraction in (0, 0.12, 0.5, 0.85)]
    # A closing line may still be animating at 85%. Keep the overview if the video ends before the audio.
    if duration >= 5:
        try:
            closing = sample(duration - 0.5, timeout=2)
        except (OSError, ValueError, subprocess.SubprocessError):
            return frames
        if closing[1] != frames[-1][1]:
            frames.append(closing)
    return frames


def view(url: str, start: int, at: float | None = None) -> dict:
    """Read an ordered page of slides or a time-labelled video sample."""
    match = LINK.fullmatch(url)
    if not match or type(start) is not int or start < 1:
        raise ValueError("Нужны прямая ссылка Instagram и номер слайда от 1.")
    loader = Instaloader(max_connection_attempts=1, request_timeout=(4, 10), quiet=True)
    try:
        post = Post.from_shortcode(loader.context, match[2])
        total = post.mediacount
        if start > total:
            raise ValueError("Нет слайда с таким номером.")
        if post.typename == "GraphSidecar":
            nodes = [(n.is_video, n.video_url if n.is_video else n.display_url)
                     for n in post.get_sidecar_nodes(start=start - 1, end=min(start + 2, total) - 1)]
        else:
            nodes = [(post.is_video, post.video_url if post.is_video else post.url)]
        if not nodes:
            raise ValueError("Слайды недоступны.")
        frames = []
        with tempfile.TemporaryDirectory() as directory:
            for index, (is_video, media) in enumerate(nodes, start):
                samples = video_frames(media, Path(directory), at) if is_video else [("", photo_preview(media))]
                for label, blob in samples:
                    frames.append({"label": f"{index}/{total} {label}".strip(),
                                   "jpeg": base64.b64encode(blob).decode("ascii")})
                if is_video:
                    break
        return {"source": url, **engagement(post), "caption": (post.caption or "")[:1800], "total_items": total,
                "last_item": index, "frames": frames}
    finally:
        loader.close()


def inspect_post(url: str, start: int, at: float | None = None) -> dict:
    """Retry one transient read while the tool still has time to finish."""
    began = time.monotonic()
    try:
        return {**view(url, start, at), "attempts": 1}
    except requests.Timeout:
        if time.monotonic() - began > 20:
            raise
        time.sleep(0.35)
        return {**view(url, start, at), "attempts": 2}


def shared_view(group: Path, url: str, start: int, at: float | None) -> dict:
    """Share one Instagram read by shortcode without changing the caller's URL."""
    match = LINK.fullmatch(url)
    if not match:
        raise ValueError("Нужна прямая ссылка Instagram.")
    result = shared_read(group, ("shortcode", match[2], start, at), lambda: inspect_post(url, start, at))
    if "source" in result:
        result["source"] = url
    return result


if __name__ == "__main__":
    try:
        action, item, param, *extra = sys.argv[1:]
        options = json.loads(extra[0]) if extra else {}
        if action in {"search", "compare", "web_search"}:
            result = search(item, "web" if action == "web_search" else param,
                            compare=action != "search", region=options.get("region", "auto"),
                            page=options.get("page", 1), covers=action == "compare", anchor=options.get("anchor"))
        elif action == "profile":
            name, page = profile_name(item), options.get("page", 1)
            result = shared_read(Path(os.environ["PI_IDEA_REFERENCE_GROUP"]), ("profile", name, page),
                                 lambda: profile(name, page))
        elif action == "web_read":
            if group := os.environ.get("PI_IDEA_REFERENCE_GROUP"):
                result = shared_read(Path(group), ("article", item), lambda: read_article(item))
            else:
                result = read_article(item)
        elif action == "view":
            start, at = int(param), options.get("at")
            if group := os.environ.get("PI_IDEA_REFERENCE_GROUP"):
                result = shared_view(Path(group), item, start, at)
            else:
                result = inspect_post(item, start, at)
        else:
            raise ValueError("Неизвестная операция.")
        print(json.dumps(result, ensure_ascii=False))
    except Exception as error:
        message = f"Референс недоступен ({type(error).__name__})."
        if isinstance(error, DDGSException) and not isinstance(error, RatelimitException):
            message += (" Если нужен другой пример, проверь profile уже найденного автора. "
                        "Для нового поиска возьми короткую фразу о поступке или о том, что показывают.")
        print(json.dumps({"error": message}))
