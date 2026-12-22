"""Keeps students' academic results out of what administrators read in the audit log.

audit_logs rows are append-only and also back the students' submission history, so the
stored values stay intact and are hidden when an administrator reads them.
"""

from __future__ import annotations

import json
from typing import Any

HIDDEN_VALUE = "[hidden]"

# "reason" is a teacher's free-text note on a grade override and can quote the marks.
PRIVATE_AUDIT_KEYS = ("marks_obtained", "feedback", "reason")


def redact_audit_values(values: Any) -> dict[str, Any] | None:
    """Hide private results. Raw SQL can hand JSONB back as text, so parse that first."""
    if isinstance(values, str):
        try:
            values = json.loads(values)
        except ValueError:
            return None
    if not isinstance(values, dict):
        return None
    return {
        key: HIDDEN_VALUE if key in PRIVATE_AUDIT_KEYS else value
        for key, value in values.items()
    }
