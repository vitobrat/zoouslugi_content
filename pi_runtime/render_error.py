"""Summarize the blocking render findings before nonblocking lint warnings."""

import re


_AUTHOR_CODES = {
    "layout": {
        "canvas_content_at_edge", "canvas_overflow", "clipped_text", "connector_detached",
        "connector_orphan", "container_overflow", "content_overlap", "escaped_container",
        "panel_out_of_canvas", "text_box_overflow", "text_not_painted", "text_occluded",
        "visibility_escapes_segment",
    },
    "lint": {
        "base64_media_prohibited", "caption_text_overflow_risk", "clip_ends_past_root_duration",
        "css_parse_error", "duplicate_composition_id", "duplicate_media_id", "gsap_infinite_repeat",
        "gsap_timeline_not_registered", "host_missing_composition_id", "invalid_inline_script_syntax",
        "invalid_parent_traversal_in_asset_path", "invalid_variable_values_json", "media_missing_src",
        "missing_gsap_script", "missing_local_asset", "missing_or_empty_sub_composition",
        "missing_timeline_registry",
    },
}


class CompositionDiagnostic(str):
    """A report whose blockers are confirmed author errors, including a broken clock.

    The legacy exporters wrap describe() in ValueError. Its first argument retains
    this type; an identical string from stderr or a timeout is not equivalent.
    """

    source_file: str
    repair_detail: str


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
    message = f"{label.get(operation, operation)}: " + "; ".join(dict.fromkeys(diagnostic))[:1400]
    if (operation != "check" or result.get("ok") is not False or report.get("ok") is not False
            or result.get("exit_code") != 1 or not isinstance(report.get("browserSkipped"), bool)
            or not isinstance((report.get("runtime") or {}).get("ok"), bool)
            or not str(result.get("diagnostic", "")).startswith("CLI process_failed.")
            or re.search(r"timed? out|timeout|deadline|out of memory|enospc|eio|sigkill|sigterm",
                         str(result.get("diagnostic", "")), re.I)):
        return message
    details = []
    filename = ""
    clock_failure = False
    for section, block in report.items():
        if not isinstance(block, dict):
            continue
        blockers = [f for f in (block.get("findings") or []) if f.get("severity") == "error"]
        if block.get("ok") is False or blockers or block.get("errorCount", 0):
            if (section == "runtime" and block.get("ok") is False and block.get("errorCount") == len(blockers) == 1
                    and blockers[0].get("code") == "check_runtime_failure"
                    and str(blockers[0].get("message", "")).startswith(
                        "timeline.globalTime is not a function\nrecordsOf (pptr:evaluate;Module.runBrowserCheck")
                    and blockers[0].get("selector") == "[data-composition-id]"):
                clock_failure = True
                details.append("timeline.globalTime: замени самодельную шкалу настоящей gsap.timeline из starter")
                filename = "index.html"
                continue
            if section not in _AUTHOR_CODES or not blockers or len(blockers) != block.get("errorCount"):
                return message
            for f in blockers:
                code = f.get("code")
                if not isinstance(code, str) or code not in _AUTHOR_CODES[section]:
                    return message
                hint = "текст выходит за границы" if str(f.get("message", "")).startswith("Text extends outside") else ""
                detail = f"{section}: {code} {hint}".rstrip()
                selector = f.get("selector", "")
                if isinstance(selector, str) and re.fullmatch(r"[.#][\w-]{1,60}", selector):
                    detail += f" · {selector}"
                at = f.get("time")
                if type(at) in {int, float} and 0 <= at <= 86400:
                    detail += f" · {at:.2f} с"
                details.append(detail)
                filename = filename or f.get("sourceFile") or "index.html"
    # HyperFrames marks a thrown recordsOf exception as skipped before layout.
    # This permits a repair only, never a successful export without a browser.
    if not details or (report["browserSkipped"] and not clock_failure):
        return message
    confirmed = CompositionDiagnostic(message)
    confirmed.repair_detail = "; ".join(dict.fromkeys(details))[:1000]
    confirmed.source_file = filename
    return confirmed
