"""[volk] Optional AI assistant (Ollama) used by recipe import.

Configured by an admin in Settings → AI assistant; the row lives in the
`ai_config` table. Until an admin saves settings, environment variables give
the defaults:

    ZEST_AI_ENABLED   true/false   (default false)
    ZEST_AI_URL       e.g. http://192.168.4.77:11434
    ZEST_AI_MODEL     e.g. qwen3.8:27b-64k
    ZEST_AI_TIMEOUT   seconds per request (default 240)

Only the Ollama HTTP API is spoken (/api/tags, /api/chat). Nothing is sent
anywhere unless AI is enabled.
"""

import json
import logging
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)


@dataclass
class AISettings:
    enabled: bool = False
    base_url: str = ""
    model: str = ""
    timeout_seconds: int = 240

    @property
    def usable(self) -> bool:
        return bool(self.enabled and self.base_url and self.model)


def _env_defaults() -> AISettings:
    return AISettings(
        enabled=os.getenv("ZEST_AI_ENABLED", "false").lower() in ("1", "true", "yes", "on"),
        base_url=os.getenv("ZEST_AI_URL", "").strip(),
        model=os.getenv("ZEST_AI_MODEL", "").strip(),
        timeout_seconds=int(os.getenv("ZEST_AI_TIMEOUT", "240") or 240),
    )


def load_settings(db) -> AISettings:
    """Saved settings if an admin has saved any, otherwise the env defaults."""
    from . import models
    row = db.query(models.AIConfig).first()
    if not row:
        return _env_defaults()
    return AISettings(
        enabled=bool(row.enabled),
        base_url=(row.base_url or "").strip(),
        model=(row.model or "").strip(),
        timeout_seconds=row.timeout_seconds or 240,
    )


def _base(url: str) -> str:
    return url.strip().rstrip("/")


def list_models(base_url: str, timeout: int = 8) -> List[str]:
    r = requests.get(_base(base_url) + "/api/tags", timeout=timeout)
    r.raise_for_status()
    return sorted(m.get("name", "") for m in r.json().get("models", []) if m.get("name"))


class AIError(Exception):
    pass


def chat_json(settings: AISettings, system: str, user: str, schema: Dict[str, Any]) -> Dict[str, Any]:
    """One structured-output chat call. Returns the parsed JSON object."""
    if not settings.usable:
        raise AIError("AI assistant is not enabled")
    body = {
        "model": settings.model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "format": schema,
        "stream": False,
        "think": False,
        "options": {"temperature": 0.2},
    }
    url = _base(settings.base_url) + "/api/chat"
    try:
        r = requests.post(url, json=body, timeout=settings.timeout_seconds)
        if r.status_code == 400 and "think" in r.text.lower():
            body.pop("think")  # model without a thinking switch
            r = requests.post(url, json=body, timeout=settings.timeout_seconds)
        r.raise_for_status()
    except requests.exceptions.Timeout:
        raise AIError(f"the AI server took longer than {settings.timeout_seconds} s")
    except requests.exceptions.RequestException as e:
        raise AIError(f"could not reach the AI server ({e.__class__.__name__})")
    content = (r.json().get("message") or {}).get("content", "")
    try:
        return json.loads(content)
    except ValueError:
        raise AIError("the AI returned something that isn't valid JSON")


# --- Recipe prompts ---------------------------------------------------------

RECIPE_SCHEMA = {
    "type": "object",
    "properties": {
        "ingredients": {"type": "array", "items": {"type": "string"}},
        "steps": {"type": "array", "items": {"type": "string"}},
        "servings": {"type": ["integer", "null"]},
        "prep_minutes": {"type": ["integer", "null"]},
        "cook_minutes": {"type": ["integer", "null"]},
    },
    "required": ["ingredients", "steps"],
}

_RULES = (
    "Rules:\n"
    "- Output JSON only, matching the schema.\n"
    "- Ingredients: one per line, quantity first when one is given, e.g. \"2 cups flour\". "
    "Never invent quantities: if no amount is stated, give just the ingredient.\n"
    "- Steps: short imperative sentences, in cooking order, one action group per step. "
    "Keep every time, temperature and doneness cue that was given (both °F and °C if both appear).\n"
    "- Leave out sponsors, gear and affiliate links, social media, jokes and tangents.\n"
    "- servings / prep_minutes / cook_minutes: only if stated or clearly implied, else null.\n"
    "- Write in the same language as the source."
)


def recipe_from_transcript(settings: AISettings, title: str, transcript: str,
                           known_ingredients: Optional[List[str]] = None) -> Dict[str, Any]:
    """Write a recipe from a cooking video's captions."""
    system = ("You turn cooking-video transcripts into clear written recipes. "
              "Use only what the transcript says; do not add techniques or ingredients of your own.\n" + _RULES)
    parts = [f"Video title: {title}"]
    if known_ingredients:
        parts.append("The creator's ingredient list (return it unchanged as `ingredients`; "
                     "write the steps so they use these):\n" + "\n".join(known_ingredients))
    parts.append("Transcript (auto-generated captions, may contain recognition errors):\n" + transcript)
    out = chat_json(settings, system, "\n\n".join(parts), RECIPE_SCHEMA)
    if known_ingredients:
        out["ingredients"] = list(known_ingredients)
    return out


def tidy_recipe_text(settings: AISettings, title: str, text: str) -> Dict[str, Any]:
    """Structure a messy recipe block (e.g. a video description) without rewriting it."""
    system = ("You structure recipe text that was pasted from a video description. "
              "Copy ingredient lines as written (minus bullet symbols). Split the method into separate, "
              "clear steps, fixing only obvious typos; do not add anything.\n" + _RULES)
    return chat_json(settings, system, f"Recipe title: {title}\n\nText:\n{text}", RECIPE_SCHEMA)
