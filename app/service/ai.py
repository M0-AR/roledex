import json
import re
from typing import Any

import httpx

from app.config import settings
from app.db import db
from app.service.canonical import CANONICAL_NAMES, canonical_job
from app.service.errors import NotFoundError, ServiceError

MAX_RECORDS = 25


def ai_configured() -> bool:
    return bool(settings.ollama_url or settings.llm_base_url)


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[A-Za-z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except ValueError:
        pass
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    raise ServiceError("ai_bad_response", "AI response was not valid JSON", 502)


def _chat(messages: list[dict[str, str]], json_mode: bool = True) -> tuple[str, str]:
    if settings.ollama_url:
        url = settings.ollama_url.rstrip("/") + "/api/chat"
        payload: dict[str, Any] = {
            "model": settings.ollama_model,
            "messages": messages,
            "stream": False,
        }
        if json_mode:
            payload["format"] = "json"
        try:
            resp = httpx.post(url, json=payload, timeout=120.0)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise ServiceError("ai_unavailable", f"AI request failed: {exc}", 503) from exc
        message = data.get("message") or {}
        return (message.get("content") or ""), settings.ollama_model
    if settings.llm_base_url:
        url = settings.llm_base_url.rstrip("/") + "/chat/completions"
        model = settings.llm_model or "gpt-4o-mini"
        headers = {"Content-Type": "application/json"}
        if settings.llm_api_key:
            headers["Authorization"] = f"Bearer {settings.llm_api_key}"
        payload = {"model": model, "messages": messages, "temperature": 0.2}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            resp = httpx.post(url, json=payload, headers=headers, timeout=120.0)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            raise ServiceError("ai_unavailable", f"AI request failed: {exc}", 503) from exc
        choices = data.get("choices") or []
        content = ((choices[0].get("message") or {}).get("content") or "") if choices else ""
        return content, model
    raise ServiceError(
        "ai_not_configured", "No AI provider configured. Set ROLEDEX_OLLAMA_URL or ROLEDEX_LLM_BASE_URL.", 503
    )


def _is_reference(record: dict[str, Any]) -> bool:
    if "type" not in record:
        return False
    extras = set(record) - {"type", "id", "record_type"}
    return not extras


def resolve_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(records, list) or not records:
        raise ServiceError("validation_error", "records must be a non-empty list", 422)
    if len(records) > MAX_RECORDS:
        raise ServiceError("validation_error", f"records limited to {MAX_RECORDS} per call", 422)
    from app.service.companies import get_company
    from app.service.jobs import job_detail_from_row

    resolved: list[dict[str, Any]] = []
    for record in records:
        if not isinstance(record, dict):
            raise ServiceError("validation_error", "each record must be an object", 422)
        if not _is_reference(record):
            resolved.append(record)
            continue
        kind = str(record.get("type") or "").strip().lower().replace("-", "_")
        raw_id = record.get("id")
        if raw_id is None or str(raw_id).strip() == "":
            raise ServiceError("validation_error", "reference record requires id", 422)
        if kind in {"job", "jobs"}:
            try:
                job_id = int(raw_id)
            except (TypeError, ValueError):
                raise ServiceError("validation_error", "job id must be an integer", 422)
            with db() as conn:
                row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if row is None:
                raise NotFoundError("job_not_found", f"job {job_id} not found")
            item = job_detail_from_row(row)
            item["type"] = "job"
            resolved.append(item)
        elif kind in {"company", "companies"}:
            result = get_company(raw_id)
            if result is None:
                raise NotFoundError("company_not_found", f"company {raw_id} not found")
            item = dict(result["company"])
            item["type"] = "company"
            item["jobs"] = result["jobs"]
            resolved.append(item)
        else:
            raise ServiceError("validation_error", f"unsupported record type: {record.get('type')}", 422)
    return resolved


def _records_json(records: list[dict[str, Any]]) -> str:
    if not isinstance(records, list) or not records:
        raise ServiceError("validation_error", "records must be a non-empty list", 422)
    if len(records) > MAX_RECORDS:
        raise ServiceError("validation_error", f"records limited to {MAX_RECORDS} per call", 422)
    return json.dumps(records, ensure_ascii=False, default=str)


def ai_score(
    records: list[dict[str, Any]],
    instruction: str | None = None,
    criteria: str | None = None,
) -> dict[str, Any]:
    resolved = resolve_records(records)
    criteria = (criteria or instruction or "").strip() or (
        "Score how strong each job posting is as a sales or recruiting lead "
        "(role fit, company signal, clarity, compensation transparency)."
    )
    payload = _records_json(resolved)
    messages = [
        {
            "role": "system",
            "content": "You score records from 0 to 100 and explain briefly. Return strict JSON only: "
            '{"results":[{"index":0,"score":0,"reason":"short reason"}]} with one entry per record, in order.',
        },
        {"role": "user", "content": f"Criteria: {criteria}\n\nRecords:\n{payload}"},
    ]
    content, model = _chat(messages)
    parsed = _extract_json(content)
    results = parsed.get("results")
    if not isinstance(results, list):
        raise ServiceError("ai_bad_response", "AI response missing results list", 502)
    return {"results": results, "model": model}


def ai_classify(
    records: list[dict[str, Any]],
    instruction: str | None = None,
    categories: list[str] | None = None,
) -> dict[str, Any]:
    resolved = resolve_records(records)
    category_list = [str(c).strip() for c in (categories or []) if str(c).strip()]
    labels = (instruction or "").strip() or (
        "Choose one of: " + ", ".join(category_list)
        if category_list
        else "Classify each job into one seniority level: intern, junior, mid, senior, lead, principal, other."
    )
    payload = _records_json(resolved)
    messages = [
        {
            "role": "system",
            "content": "You classify records. Return strict JSON only: "
            '{"results":[{"index":0,"label":"label","confidence":0.9}]} with one entry per record, in order.',
        },
        {"role": "user", "content": f"Labels: {labels}\n\nRecords:\n{payload}"},
    ]
    content, model = _chat(messages)
    parsed = _extract_json(content)
    results = parsed.get("results")
    if not isinstance(results, list):
        raise ServiceError("ai_bad_response", "AI response missing results list", 502)
    return {"results": results, "model": model}


def ai_extract(
    records: list[dict[str, Any]],
    instruction: str | None = None,
    fields: list[Any] | None = None,
) -> dict[str, Any]:
    resolved = resolve_records(records)
    field_names: list[str] = []
    for field in fields or []:
        if isinstance(field, dict):
            name = field.get("name") or field.get("field") or field.get("key")
            if name:
                field_names.append(str(name))
        elif field is not None and str(field).strip():
            field_names.append(str(field).strip())
    fields_text = ", ".join(field_names)
    fields_spec = (instruction or "").strip() or (
        f"Extract fields: {fields_text}." if fields_text
        else "Extract fields: company, role, location, salary, seniority, employment_type, skills (list)."
    )
    payload = _records_json(resolved)
    messages = [
        {
            "role": "system",
            "content": "You extract structured data from records. Return strict JSON only: "
            '{"results":[{"index":0,"data":{}}]} with one entry per record, in order.',
        },
        {"role": "user", "content": f"Extract: {fields_spec}\n\nRecords:\n{payload}"},
    ]
    content, model = _chat(messages)
    parsed = _extract_json(content)
    results = parsed.get("results")
    if not isinstance(results, list):
        raise ServiceError("ai_bad_response", "AI response missing results list", 502)
    return {"results": results, "model": model}


def ai_write(
    records: list[dict[str, Any]],
    instruction: str | None = None,
    criteria: str | None = None,
) -> dict[str, Any]:
    resolved = resolve_records(records)
    task = (criteria or instruction or "").strip() or "Write a concise, useful summary of these job postings."
    payload = _records_json(resolved)
    messages = [
        {
            "role": "system",
            "content": "You write concise, high-quality text for recruiting and sales outreach. "
            'Return strict JSON only: {"content":"..."}.',
        },
        {"role": "user", "content": f"Task: {task}\n\nRecords:\n{payload}"},
    ]
    content, model = _chat(messages)
    parsed = _extract_json(content)
    text = parsed.get("content")
    if not isinstance(text, str):
        raise ServiceError("ai_bad_response", "AI response missing content", 502)
    return {"content": text, "model": model}
