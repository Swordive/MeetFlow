"""Provider-neutral LLM interface. The rest of the app only ever sees `LLMClient.complete`."""
import json
import logging
from typing import Protocol

import httpx

from app.config import Settings

log = logging.getLogger(__name__)

Message = dict[str, str]  # {"role": "system" | "user" | "assistant", "content": "..."}


class LLMError(Exception):
    """Permanent failure (bad credentials, rejected request, unusable response)."""


class LLMTransientError(LLMError):
    """Temporary failure (network, rate limit, 5xx). Safe to retry."""


class LLMClient(Protocol):
    def complete(self, messages: list[Message]) -> str:
        """Returns the model's reply, which must be a single JSON object."""
        ...


class OpenAICompatibleClient:
    """Chat-completions endpoint used by OpenAI and many other providers."""

    def __init__(self, settings: Settings):
        if not settings.openai_api_key:
            raise RuntimeError("OPENAI_API_KEY is required for LLM_PROVIDER=openai.")
        self.settings = settings
        self.url = (settings.openai_base_url.rstrip("/") or "https://api.openai.com/v1") + "/chat/completions"
        self.model = settings.llm_model.strip() or "gpt-4o"

    def complete(self, messages: list[Message]) -> str:
        body: dict = {"model": self.model, "messages": messages, "response_format": {"type": "json_object"}}
        if self.settings.llm_temperature >= 0:
            body["temperature"] = self.settings.llm_temperature
        try:
            with httpx.Client(timeout=httpx.Timeout(self.settings.llm_timeout_seconds)) as client:
                resp = client.post(self.url, json=body, headers={"Authorization": f"Bearer {self.settings.openai_api_key}"})
        except httpx.HTTPError as exc:
            raise LLMTransientError(f"LLM request failed: {exc.__class__.__name__}") from None
        if resp.status_code == 429 or resp.status_code >= 500:
            raise LLMTransientError(f"LLM service returned {resp.status_code}")
        if resp.status_code >= 400:
            raise LLMError(f"LLM service rejected the request ({resp.status_code}). Check the key, model name and base URL.")
        try:
            return resp.json()["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, ValueError):
            raise LLMError("LLM service returned an unexpected response shape.") from None


# Canned analysis of MockTranscriber's demo meeting (segment numbers match its script).
_MOCK_ANALYSIS = {
    "meeting_summary": "The team reviewed project status. Hardware delivery from the supplier is still pending, "
    "testing responsibilities were assigned, and the group agreed that testing begins after hardware delivery.",
    "topics": [
        {"topic": "Hardware procurement", "summary": "Delivery from the supplier is pending and needs confirmation."},
        {"topic": "Testing plan", "summary": "A testing plan is due, with a disagreement about when testing should start."},
    ],
    "agenda_items": ["Project status"],
    "discussion_points": [
        {"point": "Hardware delivery is still pending from the supplier.", "evidence_segments": [1]},
        {"point": "Backup power options were raised.", "evidence_segments": [6]},
    ],
    "decisions": [
        {"kind": "CONFIRMED", "text": "Testing will begin after hardware delivery.", "confidence": 0.93, "evidence_segments": [9]},
        {"kind": "DISAGREEMENT", "text": "Whether to delay testing until hardware arrives or start software tests earlier.",
         "confidence": 0.9, "evidence_segments": [7, 8]},
        {"kind": "SUGGESTION", "text": "Look into backup power options.", "confidence": 0.8, "evidence_segments": [6]},
    ],
    "unresolved_issues": [{"question": "Who will investigate backup power options?", "evidence_segments": [6]}],
    "action_items": [
        {"title": "Confirm hardware delivery", "description": "Contact the supplier and confirm the hardware delivery.",
         "assignee_name": "Rahul", "assigned_by_name": "Anita", "deadline_text": "Thursday", "priority": "NORMAL",
         "category": "Procurement", "assignment_kind": "CONFIRMED", "accepted_by_assignee": True,
         "confidence": 0.97, "evidence_segments": [2, 3]},
        {"title": "Complete testing plan", "description": "Prepare the project testing plan.",
         "assignee_name": "Priya", "assigned_by_name": "Anita", "deadline_text": "Friday", "priority": "NORMAL",
         "category": "Testing", "assignment_kind": "CONFIRMED", "accepted_by_assignee": True,
         "confidence": 0.95, "evidence_segments": [4, 5]},
        {"title": "Look into backup power options", "description": "Someone should investigate backup power options.",
         "assignee_name": None, "assigned_by_name": None, "deadline_text": None, "priority": "LOW",
         "category": None, "assignment_kind": "NO_OWNER", "accepted_by_assignee": False,
         "confidence": 0.3, "evidence_segments": [6]},
    ],
    "next_meeting_info": None,
}
_EMPTY_ANALYSIS = {"meeting_summary": "No content to analyse.", "topics": [], "agenda_items": [], "discussion_points": [],
                   "decisions": [], "unresolved_issues": [], "action_items": [], "next_meeting_info": None}


class MockLLMClient:
    """Development stand-in: returns a canned analysis for the demo meeting and an empty one otherwise."""

    def complete(self, messages: list[Message]) -> str:
        user_content = next((m["content"] for m in messages if m["role"] == "user"), "")
        if "mom_revision_request" in user_content:
            log.warning("MOCK LLM in use: AI-assisted MoM revision is unavailable in mock mode.")
            try:
                payload = json.loads(user_content)
                editable = payload.get("editable_narrative_fields", {})
            except (json.JSONDecodeError, AttributeError):
                editable = {}
            return json.dumps({
                "summary": editable.get("summary") or "Not specified",
                "topics": editable.get("topics", []),
                "discussion_points": editable.get("discussion_points", []),
                "change_summary": "No revision was generated in mock LLM mode.",
                "changes": [],
                "unresolved_review_points": [
                    "Mock LLM mode cannot create evidence-grounded revisions. Configure a real LLM provider to use this feature."
                ],
            }, ensure_ascii=False)
        if "verification_items" in user_content:
            log.warning("MOCK LLM in use: returning canned verification results for demo/test use.")
            try:
                payload = json.loads(user_content)
                items = payload.get("verification_items", [])
            except (json.JSONDecodeError, AttributeError):
                items = []
            results = []
            for item in items:
                evidence = item.get("evidence", []) if isinstance(item, dict) else []
                quotes = [entry.get("text", "") for entry in evidence if isinstance(entry, dict) and entry.get("text")]
                fields_to_verify = item.get("fields_to_verify", {}) if isinstance(item, dict) else {}
                claim = item.get("claim", {}) if isinstance(item, dict) else {}
                field_results = {}
                for name, definition in fields_to_verify.items():
                    field_quotes = quotes[:1]
                    field_result = {
                        "supported": bool(quotes),
                        "quotes": field_quotes,
                        "reason": None if quotes else "No transcript evidence was supplied.",
                    }
                    expected_speaker = None
                    if name == "assigned_by":
                        expected_speaker = claim.get("assigned_by_name")
                    elif name == "acceptance":
                        expected_speaker = claim.get("assignee_name")
                    if expected_speaker:
                        target = str(expected_speaker).casefold().strip()
                        selected = [entry for entry in evidence if str(entry.get("speaker") or "").casefold().strip() == target]
                        if not selected and len(target.split()) == 1:
                            selected = [entry for entry in evidence
                                        if str(entry.get("speaker") or "").casefold().strip().split(" ")[0] == target]
                        if selected:
                            field_result["speaker_segment_indices"] = [entry.get("segment_index") for entry in selected]
                            field_result["quotes"] = [selected[0].get("text", "")]
                        else:
                            field_result["supported"] = False
                            field_result["quotes"] = []
                            field_result["reason"] = "No identified matching speaker segment was supplied."
                    field_results[name] = field_result
                results.append({
                    "item_type": item.get("item_type"),
                    "item_index": item.get("item_index"),
                    "fields": field_results,
                })
            return json.dumps({"results": results}, ensure_ascii=False)

        log.warning("MOCK LLM in use: the analysis is canned, not produced from your transcript.")
        return json.dumps(_MOCK_ANALYSIS if "hardware delivery" in user_content.lower() else _EMPTY_ANALYSIS)


def get_llm_client(settings: Settings) -> LLMClient:
    if settings.llm_provider == "mock":
        if settings.is_production:
            raise RuntimeError("LLM_PROVIDER=mock is not allowed in production.")
        return MockLLMClient()
    if settings.llm_provider == "openai":
        return OpenAICompatibleClient(settings)
    raise RuntimeError(f"Unknown LLM_PROVIDER: {settings.llm_provider}")
