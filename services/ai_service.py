"""Multi-provider AI SQL generation & data insights service with automatic fallback."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Tuple

import requests

from services.sql_service import validate_sql
from utils.security import (
    DEFAULT_MAX_SQL_LENGTH,
    get_secret,
    redact_secrets,
    redact_sensitive_values,
)

logger = logging.getLogger("querymind")

DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-20b"
DEFAULT_OPENROUTER_MODEL = "openrouter/free"

PROVIDER_NAMES = ("Gemini", "Groq", "OpenRouter")


def _get_provider_config(provider_name: str) -> Tuple[str, str]:
    """Read API key and model name from Streamlit Secrets or env vars at call time."""
    if provider_name == "Gemini":
        return (
            str(get_secret("GEMINI_API_KEY", "") or "").strip(),
            str(get_secret("GEMINI_MODEL", DEFAULT_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL).strip(),
        )
    if provider_name == "Groq":
        return (
            str(get_secret("GROQ_API_KEY", "") or "").strip(),
            str(get_secret("GROQ_MODEL", DEFAULT_GROQ_MODEL) or DEFAULT_GROQ_MODEL).strip(),
        )
    if provider_name == "OpenRouter":
        return (
            str(get_secret("OPENROUTER_API_KEY", "") or "").strip(),
            str(get_secret("OPENROUTER_MODEL", DEFAULT_OPENROUTER_MODEL) or DEFAULT_OPENROUTER_MODEL).strip(),
        )
    return "", ""


def get_configured_providers() -> List[str]:
    """Return list of AI provider names that have an API key configured."""
    return [name for name in PROVIDER_NAMES if bool(_get_provider_config(name)[0])]


def _build_sql_prompt(question: str, schema_text: str) -> str:
    return f"""
You are an expert SQLite SQL generator and data analyst.

Database schema (USE ONLY THESE TABLES AND COLUMNS):
{schema_text}

Strict rules:
1. Generate ONLY one read-only SQLite SELECT query (WITH CTEs ending in SELECT are allowed).
2. Use ONLY the exact table names and column names shown in the schema above. NEVER invent tables or columns.
3. Wrap table or column names containing special characters in double quotes.
4. NEVER generate INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, ATTACH, DETACH, or PRAGMA statements.
5. Use JOIN when combining related tables.
6. Return ONLY valid JSON matching this exact structure (no markdown fences):
{{
    "sql": "Generated SQLite SELECT query or null if unanswerable",
    "explanation": "Clear, concise plain-English explanation of what the query does"
}}
7. If the question cannot be answered from this schema, set "sql" to null and clearly explain why.

User question:
{question}
""".strip()


def _extract_json_object(raw_text: str) -> Dict[str, Any]:
    """Parse JSON reliably even if a model wraps output in markdown code fences."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("Empty AI response.")

    # Strip ```json ... ``` wrappers if present
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # Attempt to locate outermost JSON object
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end <= start:
            raise ValueError("AI response did not contain valid JSON.")
        data = json.loads(text[start : end + 1])

    if not isinstance(data, dict):
        raise ValueError("AI response JSON must be an object.")
    return data


def _call_gemini(prompt: str, json_schema: Dict[str, Any] | None = None) -> str:
    api_key, model = _get_provider_config("Gemini")
    if not api_key:
        raise ValueError("Gemini API key is missing.")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {
        "x-goog-api-key": api_key,
        "Content-Type": "application/json",
    }

    generation_config: Dict[str, Any] = {"responseMimeType": "application/json"}
    if json_schema is not None:
        generation_config["responseJsonSchema"] = json_schema

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": generation_config,
    }

    response = requests.post(url, headers=headers, json=payload, timeout=30)
    response.raise_for_status()
    data = response.json()
    parts = data["candidates"][0]["content"]["parts"]
    return "".join(
        part.get("text", "") for part in parts if not part.get("thought", False)
    ).strip()


def _call_groq(prompt: str) -> str:
    api_key, model = _get_provider_config("Groq")
    if not api_key:
        raise ValueError("Groq API key is missing.")

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
    }

    response = requests.post(url, headers=headers, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def _call_openrouter(prompt: str) -> str:
    api_key, model = _get_provider_config("OpenRouter")
    if not api_key:
        raise ValueError("OpenRouter API key is missing.")

    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://querymind-ai.streamlit.app",
        "X-Title": "QueryMind AI",
    }
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
    }

    response = requests.post(url, headers=headers, json=payload, timeout=30)
    response.raise_for_status()
    return response.json()["choices"][0]["message"]["content"]


def _ordered_providers(preferred: str | None = None) -> List[Tuple[str, Any]]:
    mapping = [
        ("Gemini", lambda p, s=None: _call_gemini(p, s)),
        ("Groq", lambda p, s=None: _call_groq(p)),
        ("OpenRouter", lambda p, s=None: _call_openrouter(p)),
    ]
    if preferred and preferred in PROVIDER_NAMES:
        mapping.sort(key=lambda item: 0 if item[0] == preferred else 1)
    return mapping


def _parse_sql_response(raw_text: str) -> Dict[str, Any]:
    data = _extract_json_object(raw_text)
    if "sql" not in data or "explanation" not in data:
        raise ValueError("Required JSON fields ('sql', 'explanation') are missing.")

    sql = data["sql"]
    if sql is not None and not isinstance(sql, str):
        raise ValueError("Invalid 'sql' field type.")
    if not isinstance(data["explanation"], str):
        raise ValueError("Invalid 'explanation' field type.")

    return {
        "sql": sql.strip() if isinstance(sql, str) and sql.strip() else None,
        "explanation": data["explanation"].strip(),
    }


def generate_sql(
    question: str,
    schema_text: str,
    allowed_tables: List[str] | None = None,
    preferred_provider: str | None = None,
) -> Dict[str, Any]:
    """
    Generate a validated SQLite SELECT query for the given natural-language question
    and dynamic database schema using the Gemini -> Groq -> OpenRouter fallback chain.
    """
    if not question or not question.strip():
        raise ValueError("Please enter a question.")
    if not schema_text or not schema_text.strip():
        raise ValueError("No database schema is available. Please select an uploaded database.")

    configured = get_configured_providers()
    if not configured:
        raise RuntimeError(
            "The AI service is not configured yet. Add an API key in Streamlit Secrets or run a SQL query directly."
        )

    safe_question = redact_sensitive_values(question.strip())
    safe_schema = redact_sensitive_values(schema_text)
    prompt = _build_sql_prompt(safe_question, safe_schema)
    sql_schema = {
        "type": "object",
        "properties": {
            "sql": {"type": ["string", "null"]},
            "explanation": {"type": "string"},
        },
        "required": ["sql", "explanation"],
    }

    errors: List[str] = []
    for name, caller in _ordered_providers(preferred_provider):
        api_key, _ = _get_provider_config(name)
        if not api_key:
            continue
        try:
            raw_response = caller(prompt, sql_schema)
            result = _parse_sql_response(raw_response)

            sql = result["sql"]
            if sql is not None:
                if len(sql) > DEFAULT_MAX_SQL_LENGTH:
                    raise ValueError("Generated SQL exceeded allowed length.")
                is_valid, reason = validate_sql(sql, allowed_tables=allowed_tables)
                if not is_valid:
                    raise ValueError(f"Generated SQL failed safety check: {reason}")

            result["provider"] = name
            return result
        except Exception as exc:
            errors.append(f"{name}: {redact_secrets(str(exc))[:140]}")

    if errors:
        logger.warning("AI SQL generation failed across providers: %s", " | ".join(errors))
    raise RuntimeError(
        "The AI service is temporarily unavailable and could not generate SQL right now. "
        "Please try again shortly or write a SQL query directly."
    )


def generate_data_insights(
    dataset_name: str,
    table_name: str,
    profile_summary: str,
    preferred_provider: str | None = None,
) -> Dict[str, Any]:
    """
    Generate concise executive data insights from aggregated summary statistics
    (never sending full raw private rows to external providers).
    """
    if not get_configured_providers():
        raise RuntimeError(
            "The AI service is not configured yet. Add an API key in Streamlit Secrets to generate AI insights."
        )

    safe_profile = redact_sensitive_values(profile_summary)
    prompt = f"""
You are a senior data analyst for QueryMind AI.
Analyze the statistical summary below for table "{table_name}" inside database "{dataset_name}".

Summary statistics:
{safe_profile}

Return ONLY valid JSON with this exact structure (no markdown fences):
{{
    "summary": "2-sentence executive overview of the dataset",
    "insights": ["insight 1", "insight 2", "insight 3"],
    "suggested_questions": ["question 1", "question 2", "question 3"]
}}
""".strip()

    insights_schema = {
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "insights": {"type": "array", "items": {"type": "string"}},
            "suggested_questions": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["summary", "insights", "suggested_questions"],
    }

    errors: List[str] = []
    for name, caller in _ordered_providers(preferred_provider):
        api_key, _ = _get_provider_config(name)
        if not api_key:
            continue
        try:
            raw_response = caller(prompt, insights_schema)
            data = _extract_json_object(raw_response)
            return {
                "provider": name,
                "summary": str(data.get("summary", "")).strip(),
                "insights": [str(item).strip() for item in data.get("insights", []) if str(item).strip()],
                "suggested_questions": [
                    str(item).strip() for item in data.get("suggested_questions", []) if str(item).strip()
                ],
            }
        except Exception as exc:
            errors.append(f"{name}: {redact_secrets(str(exc))[:140]}")

    if errors:
        logger.warning("AI insights generation failed across providers: %s", " | ".join(errors))
    raise RuntimeError("Could not generate AI insights right now. Please try again in a moment.")
