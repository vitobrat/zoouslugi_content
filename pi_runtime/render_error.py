"""Summarize the blocking render findings before nonblocking lint warnings."""


def describe(operation: str, result: dict) -> str:
    """Keep useful browser/layout errors visible under the job's error-size limit."""
    report = result.get("report") or {}
    errors = []
    for section in ("runtime", "layout", "lint", "motion", "contrast"):
        for finding in (report.get(section) or {}).get("findings") or []:
            if finding.get("severity") == "error":
                detail = str(finding.get("message") or finding.get("code") or section)[:350]
                if finding.get("selector"):
                    detail += " · " + str(finding["selector"])[:120]
                if isinstance(finding.get("time"), (float, int)):
                    detail += f" · {finding['time']:.2f} с"
                errors.append(detail)
    diagnostic = errors or [str(result.get("diagnostic") or result.get("summary") or "Нет подтверждённого файла.")[:600]]
    label = {"check": "Проверка композиции", "snapshot": "Экспорт карточек", "render": "Экспорт ролика"}
    return f"{label.get(operation, operation)}: " + "; ".join(dict.fromkeys(diagnostic))[:1400]
