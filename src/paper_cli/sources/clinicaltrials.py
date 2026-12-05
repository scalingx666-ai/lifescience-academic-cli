"""ClinicalTrials.gov API v2 (trials are not papers; returned as plain records)."""

from __future__ import annotations

import time
from typing import Any

from ..config import Config
from ..errors import PaperError
from ..http import HttpClient

BASE = "https://clinicaltrials.gov/api/v2/studies"

SUMMARY_FIELDS = ",".join([
    "protocolSection.identificationModule.nctId",
    "protocolSection.identificationModule.briefTitle",
    "protocolSection.identificationModule.officialTitle",
    "protocolSection.identificationModule.acronym",
    "protocolSection.statusModule.overallStatus",
    "protocolSection.statusModule.startDateStruct",
    "protocolSection.statusModule.primaryCompletionDateStruct",
    "protocolSection.statusModule.completionDateStruct",
    "protocolSection.sponsorCollaboratorsModule.leadSponsor",
    "protocolSection.conditionsModule.conditions",
    "protocolSection.designModule.phases",
    "protocolSection.designModule.studyType",
    "protocolSection.designModule.enrollmentInfo",
    "protocolSection.armsInterventionsModule.interventions",
])


def _dig(data: dict, *path: str, default: Any = None) -> Any:
    current: Any = data
    for key in path:
        if not isinstance(current, dict):
            return default
        current = current.get(key)
        if current is None:
            return default
    return current


def _as_list(value: Any) -> list:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def parse_summary(study: dict) -> dict:
    p = study.get("protocolSection") or {}
    ident = p.get("identificationModule") or {}
    status = p.get("statusModule") or {}
    sponsor = _dig(p, "sponsorCollaboratorsModule", "leadSponsor", "name", default="")
    interventions = []
    for item in _as_list(_dig(p, "armsInterventionsModule", "interventions")):
        if isinstance(item, dict):
            name = item.get("name") or ""
            kind = item.get("type") or ""
            if name:
                interventions.append(f"{kind}: {name}" if kind else name)
    nct = str(ident.get("nctId") or "")
    return {
        "id": nct,
        "nct": nct,
        "title": ident.get("briefTitle") or ident.get("officialTitle") or "",
        "status": status.get("overallStatus") or "",
        "type": _dig(p, "designModule", "studyType", default=""),
        "phases": _as_list(_dig(p, "designModule", "phases")),
        "conditions": _as_list(_dig(p, "conditionsModule", "conditions")),
        "interventions": interventions,
        "sponsor": sponsor,
        "enrollment": _dig(p, "designModule", "enrollmentInfo", "count"),
        "start_date": _dig(status, "startDateStruct", "date", default=""),
        "primary_completion": _dig(status, "primaryCompletionDateStruct", "date", default=""),
        "completion": _dig(status, "completionDateStruct", "date", default=""),
        "url": f"https://clinicaltrials.gov/study/{nct}" if nct else "",
    }


def search(query: str, http: HttpClient, cfg: Config, *, cond: str | None = None,
           intr: str | None = None, status: str | None = None, phase: str | None = None,
           sponsor: str | None = None, limit: int = 10, offset: int = 0) -> dict:
    started = time.monotonic()
    params: dict[str, Any] = {
        "pageSize": min(200, max(1, limit + offset)),
        "fields": SUMMARY_FIELDS,
    }
    if query:
        params["query.term"] = query
    if cond:
        params["query.cond"] = cond
    if intr:
        params["query.intr"] = intr
    if status:
        params["filter.overallStatus"] = status
    if phase:
        params["filter.phase"] = phase
    if sponsor:
        params["query.spons"] = sponsor
    try:
        data = http.get_json(BASE, params=params, source="clinicaltrials")
        studies = [parse_summary(s) for s in data.get("studies", []) or []]
        studies = studies[offset:offset + limit]
        return {
            "results": studies,
            "total": int(data.get("totalCount", 0) or 0),
            "next_page_token": data.get("nextPageToken"),
            "elapsed_ms": int((time.monotonic() - started) * 1000),
        }
    except PaperError as exc:
        return {"results": [], "total": None, "error": exc.message,
                "status": "rate_limit" if exc.type == "rate_limit" else "error",
                "elapsed_ms": int((time.monotonic() - started) * 1000)}


def get(nct: str, http: HttpClient, cfg: Config) -> dict | None:
    try:
        study = http.get_json(f"{BASE}/{nct}", params={"format": "json"}, source="clinicaltrials")
    except PaperError as exc:
        if exc.type == "not_found":
            return None
        raise
    record = parse_summary(study)
    p = study.get("protocolSection") or {}
    record.update({
        "brief_summary": _dig(p, "descriptionModule", "briefSummary", default=""),
        "detailed_description": _dig(p, "descriptionModule", "detailedDescription", default=""),
        "eligibility": _dig(p, "eligibilityModule", "eligibilityCriteria", default=""),
        "sex": _dig(p, "eligibilityModule", "sex", default=""),
        "age_min": _dig(p, "eligibilityModule", "minimumAge", default=""),
        "age_max": _dig(p, "eligibilityModule", "maximumAge", default=""),
        "healthy_volunteers": _dig(p, "eligibilityModule", "healthyVolunteers"),
        "primary_outcomes": _as_list(_dig(p, "outcomesModule", "primaryOutcomes")),
        "secondary_outcomes": _as_list(_dig(p, "outcomesModule", "secondaryOutcomes")),
        "locations": _as_list(_dig(p, "contactsLocationsModule", "locations")),
        "collaborators": _as_list(_dig(p, "sponsorCollaboratorsModule", "collaborators")),
        "arms": _as_list(_dig(p, "armsInterventionsModule", "armGroups")),
        "design": _dig(p, "designModule", "designInfo", default={}),
        "raw_reference": f"https://clinicaltrials.gov/api/v2/studies/{nct}",
    })
    return record
