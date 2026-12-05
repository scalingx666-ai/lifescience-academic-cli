"""Typed errors and the exit-code contract.

Wire contract (stable):
    {"ok": false, "error": {"type": ..., "subtype": ..., "message": ..., "hint": ...}}

Exit codes are derived from ``type`` only. Partial success is *not* an error:
search/get return ``ok: true`` and disclose failures in ``meta.sources`` /
``data.errors``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

EXIT_CODES = {
    "internal": 1,
    "validation": 2,
    "not_found": 3,
    "network": 4,
    "upstream": 5,
    "rate_limit": 6,
    "config": 7,
    "unsupported": 8,
}


@dataclass
class PaperError(Exception):
    type: str
    message: str
    subtype: str = "generic"
    hint: str = ""
    code: int | str | None = None
    retryable: bool = False
    retry_after_seconds: float | None = None
    source: str | None = None
    param: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:  # Exception does not call this automatically
        Exception.__init__(self, self.message)

    @property
    def exit_code(self) -> int:
        return EXIT_CODES.get(self.type, 1)

    def to_dict(self) -> dict[str, Any]:
        err: dict[str, Any] = {
            "type": self.type,
            "subtype": self.subtype,
            "message": self.message,
            "hint": self.hint,
        }
        if self.code is not None:
            err["code"] = self.code
        if self.retryable:
            err["retryable"] = True
        if self.retry_after_seconds is not None:
            err["retry_after_seconds"] = self.retry_after_seconds
        if self.source:
            err["source"] = self.source
        if self.param:
            err["param"] = self.param
        if self.details:
            err.update(self.details)
        return {"ok": False, "error": err}


def validation(message: str, *, param: str | None = None, hint: str = "") -> PaperError:
    return PaperError("validation", message, subtype="invalid_argument", param=param, hint=hint)


def not_found(message: str, *, source: str | None = None, hint: str = "") -> PaperError:
    return PaperError("not_found", message, subtype="not_found", source=source, hint=hint)


def network(message: str, *, source: str | None = None, hint: str = "",
            retryable: bool = True) -> PaperError:
    return PaperError("network", message, subtype="transport", source=source,
                      hint=hint, retryable=retryable)


def upstream(message: str, *, source: str | None = None, code: int | None = None,
             hint: str = "", retryable: bool = False) -> PaperError:
    return PaperError("upstream", message, subtype="bad_response", source=source,
                      code=code, hint=hint, retryable=retryable)


def rate_limit(message: str, *, source: str | None = None, retry_after: float | None = None,
               hint: str = "") -> PaperError:
    return PaperError("rate_limit", message, subtype="upstream_429", source=source,
                      code=429, retryable=True, retry_after_seconds=retry_after, hint=hint)


def config_error(message: str, *, hint: str = "") -> PaperError:
    return PaperError("config", message, subtype="missing_config", hint=hint)


def unsupported(message: str, *, source: str | None = None, hint: str = "") -> PaperError:
    return PaperError("unsupported", message, subtype="capability", source=source, hint=hint)


def internal(message: str, *, hint: str = "") -> PaperError:
    return PaperError("internal", message, subtype="unexpected", hint=hint)
