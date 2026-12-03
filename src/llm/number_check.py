"""
number_check.py: the shared "every number must have a source" check.

Used by Task 2 (outlook summary), Task 5 (assistant) and Task 8 (attraction summary).

    ok, unsupported = validate_numbers(answer, source_data, extra_allowed=())

* answer          LLM text to check.
* source_data     whatever you sent the LLM: str, DataFrame, dict, list (nested is fine).
* extra_allowed   numbers that are legitimately in the answer but not in the data
                  (e.g. row counts such as "top 5").
A number in the answer is supported if it equals a number in the source, or equals
it after rounding to the number of decimals written in the answer (12.345 -> 12.3).
Markdown list markers ("1. ") are ignored.
"""
import json
import re

import pandas as pd

_ANSWER_NUM = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_SOURCE_NUM = re.compile(r"\d+(?:\.\d+)?")
_LIST_MARKER = re.compile(r"(?m)^\s*(?:[-*\u2022]\s*)?\d+[.)]\s+")


def to_text(obj) -> str:
    if obj is None:
        return ""
    if isinstance(obj, str):
        return obj
    if isinstance(obj, pd.DataFrame):
        return obj.to_csv(index=False)
    if isinstance(obj, dict):
        return "\n".join(f"{k}: {to_text(v)}" for k, v in obj.items())
    if isinstance(obj, (list, tuple, set)):
        return "\n".join(to_text(v) for v in obj)
    try:
        return json.dumps(obj, default=str)
    except TypeError:
        return str(obj)


def _numbers(text: str, pattern) -> list:
    out = []
    for m in pattern.finditer(text):
        raw = m.group().replace(",", "")
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        out.append((m.group(), float(raw), decimals))
    return out


def validate_numbers(answer: str, source_data, extra_allowed=()):
    """Return (ok, unsupported_numbers_as_written)."""
    source = to_text(source_data)
    pool = [v for _, v, _ in _numbers(source, _SOURCE_NUM)]
    # thousands-grouped numbers in the source ("1,234") as well
    pool += [v for _, v, _ in _numbers(source, _ANSWER_NUM)]
    for extra in extra_allowed:
        try:
            pool.append(float(extra))
        except (TypeError, ValueError):
            pool += [v for _, v, _ in _numbers(str(extra), _SOURCE_NUM)]

    unsupported = []
    for written, value, decimals in _numbers(_LIST_MARKER.sub("", answer), _ANSWER_NUM):
        tol = 0.5 * 10 ** -decimals + 1e-9
        if not any(abs(value - s) <= tol for s in pool):
            unsupported.append(written)
    return (not unsupported), unsupported