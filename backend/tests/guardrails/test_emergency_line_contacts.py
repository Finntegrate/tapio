"""Keep the UI's emergency line in step with ``crisis_resources.yaml`` (#186).

The emergency line is rendered by the SvelteKit app from a static JSON file, so it shows
even when the backend is down. This test fails when a number there drifts from the
reviewed resource list.
"""

import json
import re
from pathlib import Path

from app.guardrails.resources import load_crisis_resources

_CONTACTS_FILE = Path(__file__).resolve().parents[3] / "app" / "src" / "lib" / "safety" / "emergency-contacts.json"


def _digits(phone: str) -> str:
    """Normalize a Finnish number to its national digits, so ``+358 9`` and ``09`` compare equal."""
    digits = re.sub(r"\D", "", phone)
    return "0" + digits.removeprefix("358") if digits.startswith("358") else digits


def test_emergency_line_numbers_match_the_resource_list() -> None:
    contacts = json.loads(_CONTACTS_FILE.read_text(encoding="utf-8"))
    resources = {resource.id: resource for resource in load_crisis_resources().resources}

    assert [contact["id"] for contact in contacts] == ["emergency-112", "crisis-line-mieli"]
    for contact in contacts:
        resource = resources[contact["id"]]
        assert resource.phone is not None
        assert contact["phone"] == resource.phone
        assert _digits(contact["tel"]) == _digits(resource.phone)
