"""Translate Pi failures into bounded diagnostics without copying provider text."""

import json
import re
from pathlib import Path


_CODES = json.loads(Path(__file__).with_name("provider_codes.json").read_text())
_STATUS = re.compile(r"(?:^\s*|\b(?:http(?:/[\d.]+)?|status(?:\s+code)?)[\s\"':=]+)([45]\d\d)\b", re.I)


def diagnose(reason: object, *, status: int | None = None, retry_seconds: int | None = None,
             code: str | None = None) -> dict:
    """Keep only recognized codes, error categories, HTTP status and retry delay."""
    raw = str(reason or "")[:16384]
    if not status and (match := _STATUS.search(raw)):
        status = int(match[1])
    if not isinstance(code, str) or code not in _CODES:
        code = next((name for name in _CODES if re.search(rf"\b{name}\b", raw, re.I)), None)

    def has(pattern: str) -> bool:
        return bool(re.search(pattern, raw, re.I))

    if code and code not in {"invalid_request_error", "server_error"}:
        kind = _CODES[code]
    elif has(r"usage[_ ](?:limit|not_included)|quota"):
        kind = "quota"
    elif status == 429 or has(r"rate.?limit|too many requests"):
        kind = "rate_limit"
    elif has(r"model .{0,80}(?:not (?:available|supported)|does not exist)"):
        kind = "model"
    elif status == 401 or has(
        r"unauthori[sz]ed|not (?:logged|signed) in|not authenticated|authentication|invalid_grant|"
        r"refresh.{0,30}token|token.{0,30}(?:refresh|expir|invalid)|invalid[_ ](?:api[_ ]key|token)|"
        r"no api key|missing.{0,24}credential|please (?:log|sign) in|failed to extract accountid"
    ):
        kind = "auth"
    elif status == 403 or has(r"forbidden"):
        kind = "forbidden"
    elif status == 413 or has(r"context (?:window|length)|too many tokens|input (?:is )?too long|message too big"):
        kind = "context"
    elif has(r"previous response .{0,120}not found"):
        kind = "previous_response"
    elif status in (408, 504) or has(r"timed? ?out"):
        kind = "timeout"
    elif has(r"overloaded|high demand|at capacity"):
        kind = "overload"
    elif status == 503 or has(r"service[_ ]unavailable"):
        kind = "unavailable"
    elif (status and status >= 500) or has(r"server[_ ]error|internal error|error occurred while processing your request"):
        kind = "server"
    elif status or has(r"invalid_request_error|bad request"):
        kind = "request"
    elif has(r"(?:stream|websocket) (?:closed|ended)|connection (?:closed|lost)|response\.completed|invalid codex sse"):
        kind = "stream"
    elif has(r"fetch failed|network error|websocket (?:error|failed)|socket hang up"):
        kind = "network"
    else:
        kind = "unknown"
    if retry_seconds is None:
        wait = re.search(r"(?:retry[-_ ]after[\"':=\s]+|try again in\s*~?|server requested )"
                         r"(\d{1,6})\s*(minutes?|min|seconds?|s)\b", raw, re.I)
        if wait:
            retry_seconds = int(wait[1]) * (60 if wait[2].lower().startswith("min") else 1)
        elif wait := re.search(r"retry[-_ ]after[\"':=\s]+(\d{1,6})\b(?!\.\d|\s*(?:ms|hours?|days?)\b)", raw, re.I):
            retry_seconds = int(wait[1])
    result = {"category": kind, "has_detail": bool(raw.strip())}
    if status:
        result["http_status"] = status
    if code:
        result["code"] = code
    if close := re.search(r"\bWebSocket closed ([1-4]\d{3})\b", raw, re.I):
        result["websocket_close"] = int(close[1])
    if retry_seconds and 0 < retry_seconds <= 604800:
        result["retry_seconds"] = retry_seconds
    return result


_MESSAGES = {
    "quota": "Достигнут лимит использования ChatGPT. Дождитесь его обновления.",
    "rate_limit": "OpenAI ограничил частоту запросов. Повторите позицию позже.",
    "auth": "Проверьте вход Pi в openai-codex через /login. На сервере: docker compose run --rm --no-deps worker pi.",
    "forbidden": "OpenAI отказал в доступе. Проверьте права аккаунта на выбранную модель.",
    "model": "Выбранная модель недоступна. Проверьте её доступность для вашей подписки.",
    "content": "Провайдер отклонил содержимое запроса. Проверьте бриф и вложения.",
    "context": "Запрос слишком большой. Сократите бриф, историю или вложения.",
    "previous_response": "Codex не нашёл предыдущий ответ в диалоге. Повторите эту позицию.",
    "timeout": "Истекло время ожидания ответа Codex. Повторите позицию позже.",
    "overload": "Codex перегружен. Повторите позицию позже.",
    "unavailable": "Сервис Codex временно недоступен. Повторите позицию позже.",
    "server": "Ошибка на стороне сервиса Codex. Повторите позицию позже.",
    "request": "Сервис отклонил запрос. Проверьте параметры модели и материалы.",
    "network": "Не удалось связаться с Codex. Проверьте соединение и повторите позицию.",
    "stream": "Поток ответа Codex прервался или повреждён. Повторите позицию.",
    "length": "Достигнут предел длины ответа. Уменьшите объём задания.",
    "aborted": "Запрос прерван до завершения ответа.",
}


def describe(info: dict, default: str = "") -> str:
    """Format safe facts for the workbench and the corresponding Phoenix span."""
    labels = []
    if request := info.get("request"):
        labels.append(f"запрос №{request}")
    if status := info.get("http_status"):
        labels.append(f"HTTP {status}")
    if close := info.get("websocket_close"):
        labels.append(f"WebSocket {close}")
    if info.get("code"):
        labels.append(info["code"])
    if not default:
        default = ("Pi передал ошибку, но её причину распознать не удалось." if info["has_detail"]
                   else "Pi не сообщил причину сбоя.") + " Повторите эту позицию вручную."
    message = _MESSAGES.get(info["category"], default)
    if delay := info.get("retry_seconds"):
        message += f" Рекомендованная пауза: {delay} с."
    return ("Codex · " + " · ".join(labels) + ". " if labels else "") + message
