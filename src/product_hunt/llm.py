from __future__ import annotations

import json
import os
from typing import Any, TypeVar, Type

from pydantic import BaseModel
from dotenv import load_dotenv

load_dotenv()

T = TypeVar("T", bound=BaseModel)


class LocalOllama:
    """Small adapter around ChatOllama with structured-output parsing."""

    def __init__(self, model: str | None = None, base_url: str | None = None):
        from langchain_ollama import ChatOllama

        self.model_name = model or os.getenv("OLLAMA_MODEL", "gemma3:12b")
        self.client = ChatOllama(
            model=self.model_name,
            base_url=base_url or os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
            temperature=0,
            format="json",
        )

    def structured(self, schema: Type[T], system: str, payload: object) -> T:
        field_names = ", ".join(schema.model_fields)
        contract = _structured_contract(schema)
        prompt = (
            f"{system}\n\n"
            "Return exactly one JSON data object. Do not return a JSON schema, and do not include "
            "keys named properties, required, type, definitions, or $defs. "
            f"The top-level object must contain these fields: {field_names}.\n"
            f"{contract}\n"
            f"Input data:\n{json.dumps(payload, default=str, ensure_ascii=False)}"
        )
        last_error: Exception | None = None
        for attempt in range(2):
            response = self.client.invoke(prompt)
            try:
                data = _response_json(response)
                if schema.__name__ == "ClusterAssignments" and isinstance(data, list):
                    data = {"assignments": data}
                elif schema.__name__ == "RejectionReview" and not isinstance(data, dict):
                    data = {}
                if isinstance(data, dict) and ("properties" in data or "$defs" in data or "required" in data):
                    raise ValueError("model returned schema metadata instead of a data object")
                data = _normalize_model_data(schema, data)
                return schema.model_validate(data)
            except Exception as exc:
                last_error = exc
                prompt = (
                    f"{system}\n\nYour previous response was invalid. Return only one concrete JSON object "
                    f"with these top-level fields: {field_names}. Never return a schema or markdown.\n\n"
                    f"{contract}\n"
                    f"Input data:\n{json.dumps(payload, default=str, ensure_ascii=False)}"
                )
        raise ValueError(f"Ollama returned invalid {schema.__name__} JSON after 2 attempts") from last_error


def _structured_contract(schema: Type[T]) -> str:
    """Add a compact contract for schemas that are difficult for local models."""
    if schema.__name__ == "Opportunity":
        return (
            "For Opportunity, include score as an object with integer fields "
            "demand, frequency, severity, payment, gap, reach, feasibility, recurring, interests; "
            "include review as an object with string fields free, independence, purchases, platform, "
            "frequency, acquisition, feature, summary. Use null for unknown optional scalar fields."
        )
    if schema.__name__ == "ClusterAssignments":
        return (
            "For ClusterAssignments, return an object with one key named assignments. "
            "assignments must be an array of objects, each containing observation_id, cluster, "
            "and aliases as an array. Use an empty array when no reliable assignment can be made."
        )
    if schema.__name__ == "RejectionReview":
        return (
            "For RejectionReview, return an object with exactly these string fields: free, independence, "
            "purchases, platform, frequency, acquisition, feature, summary. Use hold when evidence is unavailable."
        )
    return ""


def _normalize_model_data(schema: Type[T], data: object) -> object:
    """Keep model wording inside the finite vocabulary used by our schemas."""
    if not isinstance(data, dict):
        return data
    normalized = dict(data)
    if schema.__name__ == "Observation":
        if normalized.get("kind") not in {"complaint", "alternative", "context"}:
            normalized["kind"] = "context"
        if normalized.get("willingness_to_pay") not in {"unknown", "stated", "demonstrated", "declined"}:
            normalized["willingness_to_pay"] = "unknown"
        if normalized.get("severity") not in {"unknown", "low", "moderate", "high"}:
            normalized["severity"] = "unknown" if normalized.get("severity") is None else "low"
        if normalized.get("commercial_signal") not in {
            "annoyance", "wish", "alternative", "manual", "hired", "paid_unsolved",
            "would_pay", "paid_workaround", "unknown",
        }:
            normalized["commercial_signal"] = "unknown"
    elif schema.__name__ == "Opportunity":
        for key, fallback in (
            ("cluster", "unclustered"),
            ("problem", "Unknown problem"),
            ("customer", "Unknown customer"),
        ):
            value = normalized.get(key)
            if value is None or not isinstance(value, str):
                normalized[key] = fallback if value is None else str(value)
        for key in ("workaround", "gap", "channel", "risk", "next_action"):
            value = normalized.get(key)
            if value is not None and not isinstance(value, str):
                normalized[key] = str(value)
        if not isinstance(normalized.get("score"), dict):
            normalized["score"] = {}
        if not isinstance(normalized.get("review"), dict):
            normalized["review"] = {}
        normalized["score"] = {
            "demand": 0,
            "frequency": 0,
            "severity": 0,
            "payment": 0,
            "gap": 0,
            "reach": 0,
            "feasibility": 0,
            "recurring": 0,
            "interests": 0,
            **normalized["score"],
        }
        normalized["review"] = {
            "free": "hold",
            "independence": "hold",
            "purchases": "hold",
            "platform": "hold",
            "frequency": "hold",
            "acquisition": "hold",
            "feature": "hold",
            "summary": "",
            **normalized["review"],
        }
        score = normalized.get("score")
        if isinstance(score, dict):
            maxima = {
                "demand": 15, "frequency": 10, "severity": 10, "payment": 20,
                "gap": 10, "reach": 15, "feasibility": 10, "recurring": 5, "interests": 5,
            }
            score = dict(score)
            for key, maximum in maxima.items():
                value = score.get(key, 0)
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    # Non-numeric (or a bool masquerading as int) means "unknown".
                    score[key] = 0
                elif isinstance(value, float) and 0.0 < value < 1.0:
                    # A fractional 0-1 confidence scales onto the dimension maximum.
                    score[key] = round(value * maximum)
                else:
                    # Already an absolute point value: 1 means 1 point, not 1*maximum.
                    score[key] = round(value)
                score[key] = max(0, min(maximum, score[key]))
            normalized["score"] = score
        if isinstance(normalized.get("review"), str):
            normalized["review"] = {key: "hold" for key in (
                "free", "independence", "purchases", "platform", "frequency", "acquisition", "feature",
            )}
    elif schema.__name__ == "ClusterAssignments":
        assignments = normalized.get("assignments")
        if not isinstance(assignments, list):
            normalized["assignments"] = []
        else:
            normalized_assignments = []
            for item in assignments:
                if not isinstance(item, dict):
                    continue
                cluster = item.get("cluster", "unclustered")
                if isinstance(cluster, list):
                    cluster = ", ".join(str(value).strip() for value in cluster if str(value).strip())
                elif not isinstance(cluster, str):
                    cluster = str(cluster) if cluster is not None else "unclustered"
                normalized_assignments.append({
                    "observation_id": item.get("observation_id", ""),
                    "cluster": cluster or "unclustered",
                    "aliases": item.get("aliases", []) if isinstance(item.get("aliases", []), list) else [],
                    "rationale": item.get("rationale"),
                })
            normalized["assignments"] = normalized_assignments
    elif schema.__name__ == "RejectionReview":
        normalized = {
            "free": "hold",
            "independence": "hold",
            "purchases": "hold",
            "platform": "hold",
            "frequency": "hold",
            "acquisition": "hold",
            "feature": "hold",
            "summary": "",
            **normalized,
        }
        for key in ("free", "independence", "purchases", "platform", "frequency", "acquisition", "feature", "summary"):
            if not isinstance(normalized[key], str):
                normalized[key] = str(normalized[key])
    return normalized


def _response_json(response: Any) -> object:
    content = response.content if hasattr(response, "content") else str(response)
    if isinstance(content, list):
        content = "".join(str(part.get("text", part)) if isinstance(part, dict) else str(part) for part in content)
    text = str(content).strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start = min((index for index in (text.find("{"), text.find("[")) if index >= 0), default=-1)
        if start < 0:
            raise
        value, _ = json.JSONDecoder().raw_decode(text[start:])
        return value
