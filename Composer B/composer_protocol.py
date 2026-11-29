"""Shared wire format for full-score composition and peer messages."""

from copy import deepcopy
import json


def repair_commitment(raw):
    """Remember explicit plan/consent from a draft without inventing missing fields."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    result = {}
    plan = data.get('plan')
    if isinstance(plan, list) and plan and all(isinstance(item, str) and item.strip() for item in plan):
        result['plan'] = [item.strip() for item in plan]
    if type(data.get('accepts_peer_plan')) is bool:
        result['accepts_peer_plan'] = data['accepts_peer_plan']
    return result


def validate_repair_commitment(response, commitment):
    for field, expected in commitment.items():
        actual = list(response.plan) if field == 'plan' else response.accepts_peer_plan
        if actual != expected:
            raise ValueError(f'Technical repair must preserve the original {field} exactly: '
                             + json.dumps(expected))


COMPOSER_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "message": {"type": "string", "description": "Musical rationale, critique, or concessions."},
        "plan": {
            "type": "array", "items": {"type": "string"},
            "description": "Concrete musical decisions implemented in the complete score.",
        },
        "abc": {"type": "string", "description": "One complete, instrumented multi-voice ABC tune."},
        "accepts_peer_plan": {
            "type": "boolean", "description": "This agent accepts the peer's exact plan; false when composing independently.",
        },
    },
    "required": ["message", "plan", "abc", "accepts_peer_plan"],
    "additionalProperties": False,
}


def responses_text_format() -> dict:
    return {
        "type": "json_schema", "name": "composer_response", "strict": True,
        "schema": deepcopy(COMPOSER_RESPONSE_SCHEMA),
    }


def chat_response_format() -> dict:
    definition = responses_text_format()
    definition.pop("type")
    return {"type": "json_schema", "json_schema": definition}
