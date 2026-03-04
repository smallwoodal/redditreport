from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv


DEFAULT_ANTHROPIC_MODEL = "claude-opus-4-5-20251101"
DEFAULT_OPENAI_MODEL = "gpt-4.1-mini"
_ANTHROPIC_MESSAGES_ENDPOINT = "https://api.anthropic.com/v1/messages"
_ANTHROPIC_MODELS_ENDPOINT = "https://api.anthropic.com/v1/models"
_ANTHROPIC_VERSION = "2023-06-01"
_THEMES_TOOL_NAME = "submit_themes"

_ANTHROPIC_MODEL_ALIASES = {
    "opus 4.5": "claude-opus-4-5-20251101",
    "opus4.5": "claude-opus-4-5-20251101",
    "claude-opus-4-5": "claude-opus-4-5-20251101",
    "claude opus 4.5": "claude-opus-4-5-20251101",
}

_ANTHROPIC_DEPRECATED_MODELS = {
    "claude-3-5-sonnet-latest",
}

_ENV_LOADED = False


class LLMError(RuntimeError):
    pass


@dataclass(slots=True)
class LLMConfig:
    provider: str
    model: str
    api_key: str


class BaseLLMClient:
    provider: str
    model: str

    def generate_structured_themes(self, comments_payload: list[dict[str, Any]]) -> dict[str, Any]:
        raise NotImplementedError

    def generate_narrative(self, evidence_payload: dict[str, Any]) -> str:
        raise NotImplementedError


class OpenAIClient(BaseLLMClient):
    endpoint = "https://api.openai.com/v1/chat/completions"

    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model
        self.provider = "openai"

    def generate_structured_themes(self, comments_payload: list[dict[str, Any]]) -> dict[str, Any]:
        system_prompt = (
            "You extract discussion themes from Reddit comments. "
            "Return JSON only. No markdown, no prose outside JSON."
        )
        user_prompt = (
            "Step A task: Return a JSON object with key 'themes'.\n"
            "Each theme item must include: 'theme', 'support'.\n"
            "'support' is a list of objects with keys: 'comment_id', 'permalink'.\n"
            "Return at most 8 themes and 2-4 support items per theme.\n"
            "Use only the comment IDs/permalinks provided.\n"
            "Do not include summary prose.\n"
            "Input comments:\n"
            f"{json.dumps(comments_payload, ensure_ascii=True)}"
        )

        data = self._chat(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_format={"type": "json_object"},
            max_tokens=1800,
        )
        content = data["choices"][0]["message"]["content"]
        try:
            return parse_json_content(content)
        except LLMError:
            return {
                "themes": [],
                "_raw_text": str(content).strip(),
                "_format_error": "Model did not return valid JSON; using raw text fallback.",
            }

    def generate_narrative(self, evidence_payload: dict[str, Any]) -> str:
        system_prompt = (
            "You write concise summaries using only provided evidence. "
            "Do not invent claims. If evidence is thin, say so plainly."
        )
        user_prompt = (
            "Step B task: Write a concise narrative summary in markdown bullets.\n"
            "Only use supported themes provided below.\n"
            "Every bullet must cite at least one comment_id in brackets, e.g. [abc123].\n"
            "Evidence payload:\n"
            f"{json.dumps(evidence_payload, ensure_ascii=True)}"
        )

        data = self._chat(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            response_format=None,
            max_tokens=900,
        )
        return data["choices"][0]["message"]["content"].strip()

    def _chat(
        self,
        system_prompt: str,
        user_prompt: str,
        response_format: dict[str, Any] | None,
        max_tokens: int,
    ) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload: dict[str, Any] = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if response_format is not None:
            payload["response_format"] = response_format

        try:
            resp = requests.post(self.endpoint, headers=headers, json=payload, timeout=60)
        except requests.RequestException as exc:
            raise LLMError(f"OpenAI request failed: {exc}") from exc

        if resp.status_code >= 300:
            raise LLMError(f"OpenAI error {resp.status_code}: {resp.text[:500]}")

        try:
            return resp.json()
        except ValueError as exc:
            raise LLMError("OpenAI response was not valid JSON") from exc


class AnthropicClient(BaseLLMClient):
    endpoint = _ANTHROPIC_MESSAGES_ENDPOINT

    def __init__(self, api_key: str, model: str):
        self.api_key = api_key
        self.model = model
        self.provider = "anthropic"

    def generate_structured_themes(self, comments_payload: list[dict[str, Any]]) -> dict[str, Any]:
        system_prompt = (
            "You extract discussion themes from Reddit comments. "
            "Always return results by calling the provided tool."
        )
        user_prompt = (
            "Step A task: Return a structured object with key 'themes'.\n"
            "Each theme item must include: 'theme', 'support'.\n"
            "'support' is a list of objects with keys: 'comment_id', 'permalink'.\n"
            "Return at most 8 themes and 2-4 support items per theme.\n"
            "Use only the comment IDs/permalinks provided.\n"
            "Input comments:\n"
            f"{json.dumps(comments_payload, ensure_ascii=True)}"
        )

        data = self._message(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=1800,
            tools=[build_themes_tool_definition()],
            tool_choice={"type": "tool", "name": _THEMES_TOOL_NAME},
        )
        tool_input = extract_anthropic_tool_input(data, _THEMES_TOOL_NAME)
        if isinstance(tool_input, dict):
            return tool_input

        # Fallback for unexpected output formats.
        text = anthropic_text(data)
        try:
            return parse_json_content(text)
        except LLMError:
            return {
                "themes": [],
                "_raw_text": str(text).strip(),
                "_format_error": "Model did not return valid JSON; using raw text fallback.",
            }

    def generate_narrative(self, evidence_payload: dict[str, Any]) -> str:
        system_prompt = (
            "You write concise summaries using only provided evidence. "
            "Do not invent claims. If evidence is thin, say so plainly."
        )
        user_prompt = (
            "Step B task: Write a concise narrative summary in markdown bullets.\n"
            "Only use supported themes provided below.\n"
            "Every bullet must cite at least one comment_id in brackets, e.g. [abc123].\n"
            "Evidence payload:\n"
            f"{json.dumps(evidence_payload, ensure_ascii=True)}"
        )

        data = self._message(system_prompt=system_prompt, user_prompt=user_prompt, max_tokens=900)
        return anthropic_text(data).strip()

    def _message(
        self,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": _ANTHROPIC_VERSION,
            "content-type": "application/json",
        }

        attempted_models: list[str] = []
        for _ in range(2):
            attempted_models.append(self.model)
            payload = {
                "model": self.model,
                "max_tokens": max_tokens,
                "temperature": 0,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
            if tools is not None:
                payload["tools"] = tools
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice

            try:
                resp = requests.post(self.endpoint, headers=headers, json=payload, timeout=60)
            except requests.RequestException as exc:
                raise LLMError(f"Anthropic request failed: {exc}") from exc

            if resp.status_code < 300:
                try:
                    return resp.json()
                except ValueError as exc:
                    raise LLMError("Anthropic response was not valid JSON") from exc

            if is_anthropic_model_not_found_response(resp):
                fallback_model = self._resolve_fallback_model(excluded_models=set(attempted_models))
                if fallback_model is not None:
                    self.model = fallback_model
                    continue

            raise LLMError(f"Anthropic error {resp.status_code}: {resp.text[:500]}")

        raise LLMError("Anthropic request failed after model fallback attempts")

    def _resolve_fallback_model(self, excluded_models: set[str]) -> str | None:
        model_ids = self._list_available_models()
        return select_preferred_anthropic_model(model_ids, excluded_models=excluded_models)

    def _list_available_models(self) -> list[str]:
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": _ANTHROPIC_VERSION,
        }
        try:
            resp = requests.get(_ANTHROPIC_MODELS_ENDPOINT, headers=headers, timeout=30)
        except requests.RequestException:
            return []

        if resp.status_code >= 300:
            return []

        try:
            payload = resp.json()
        except ValueError:
            return []

        data = payload.get("data", [])
        if not isinstance(data, list):
            return []

        model_ids: list[str] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            model_id = str(item.get("id") or "").strip()
            if model_id:
                model_ids.append(model_id)
        return model_ids


def anthropic_text(payload: dict[str, Any]) -> str:
    content = payload.get("content", [])
    if not isinstance(content, list):
        return ""
    chunks: list[str] = []
    for item in content:
        if isinstance(item, dict) and item.get("type") == "text":
            chunks.append(str(item.get("text", "")))
    return "\n".join(chunks)


def build_themes_tool_definition() -> dict[str, Any]:
    return {
        "name": _THEMES_TOOL_NAME,
        "description": "Submit extracted Reddit themes with evidence references.",
        "input_schema": {
            "type": "object",
            "properties": {
                "themes": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "theme": {"type": "string"},
                            "support": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "comment_id": {"type": "string"},
                                        "permalink": {"type": "string"},
                                    },
                                    "required": ["comment_id", "permalink"],
                                    "additionalProperties": False,
                                },
                            },
                        },
                        "required": ["theme", "support"],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["themes"],
            "additionalProperties": False,
        },
    }


def extract_anthropic_tool_input(
    payload: dict[str, Any],
    tool_name: str,
) -> dict[str, Any] | None:
    content = payload.get("content", [])
    if not isinstance(content, list):
        return None

    for item in content:
        if not isinstance(item, dict):
            continue
        if item.get("type") != "tool_use":
            continue
        if item.get("name") != tool_name:
            continue
        tool_input = item.get("input")
        if isinstance(tool_input, dict):
            return tool_input

    return None


def parse_json_content(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = strip_code_fences(text)

    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    first = text.find("{")
    last = text.rfind("}")
    if first >= 0 and last > first:
        fragment = text[first : last + 1]
        try:
            parsed = json.loads(fragment)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError as exc:
            raise LLMError("Model did not return valid JSON") from exc

    raise LLMError("Model response did not contain a valid JSON object")


def strip_code_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.split("\n", 1)[1] if "\n" in stripped else ""
    if stripped.endswith("```"):
        stripped = stripped.rsplit("\n", 1)[0] if "\n" in stripped else ""
    return stripped.strip()


def get_client_from_env() -> BaseLLMClient | None:
    load_env_files_once()

    provider_override = os.getenv("LLM_PROVIDER", "").strip().lower()
    anthropic_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    if provider_override:
        if provider_override == "anthropic":
            if not anthropic_key:
                raise LLMError("LLM_PROVIDER=anthropic set but ANTHROPIC_API_KEY is missing")
            model = resolve_anthropic_model_env(os.getenv("ANTHROPIC_MODEL", ""))
            return AnthropicClient(api_key=anthropic_key, model=model)
        if provider_override == "openai":
            if not openai_key:
                raise LLMError("LLM_PROVIDER=openai set but OPENAI_API_KEY is missing")
            model = os.getenv("OPENAI_MODEL", DEFAULT_OPENAI_MODEL).strip()
            return OpenAIClient(api_key=openai_key, model=model)
        raise LLMError("LLM_PROVIDER must be one of: anthropic, openai")

    if anthropic_key:
        model = resolve_anthropic_model_env(os.getenv("ANTHROPIC_MODEL", ""))
        return AnthropicClient(api_key=anthropic_key, model=model)

    if openai_key:
        model = os.getenv("OPENAI_MODEL", DEFAULT_OPENAI_MODEL).strip()
        return OpenAIClient(api_key=openai_key, model=model)

    return None


def load_env_files_once() -> None:
    global _ENV_LOADED
    if _ENV_LOADED:
        return

    global_env = Path.home() / ".env"
    if global_env.exists():
        load_dotenv(dotenv_path=global_env, override=False)

    load_dotenv(override=False)
    _ENV_LOADED = True


def is_anthropic_model_not_found_response(resp: requests.Response) -> bool:
    if resp.status_code != 404:
        return False

    try:
        payload = resp.json()
    except ValueError:
        return "model" in resp.text.lower()

    error = payload.get("error", {})
    if not isinstance(error, dict):
        return False

    error_type = str(error.get("type") or "")
    message = str(error.get("message") or "").lower()
    return error_type == "not_found_error" and "model" in message


def select_preferred_anthropic_model(
    model_ids: list[str],
    excluded_models: set[str] | None = None,
) -> str | None:
    excluded = excluded_models or set()

    for keyword in ("opus", "sonnet", "haiku"):
        for model_id in model_ids:
            candidate = model_id.strip()
            if not candidate or candidate in excluded:
                continue
            if keyword in candidate:
                return candidate

    for model_id in model_ids:
        candidate = model_id.strip()
        if candidate and candidate not in excluded:
            return candidate

    return None


def resolve_anthropic_model_env(raw_model: str) -> str:
    candidate = raw_model.strip()
    if not candidate:
        return DEFAULT_ANTHROPIC_MODEL

    normalized = candidate.lower()
    if normalized in _ANTHROPIC_MODEL_ALIASES:
        return _ANTHROPIC_MODEL_ALIASES[normalized]
    if normalized in _ANTHROPIC_DEPRECATED_MODELS:
        return DEFAULT_ANTHROPIC_MODEL

    return candidate
