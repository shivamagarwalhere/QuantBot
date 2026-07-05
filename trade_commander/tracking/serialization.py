"""Decision serialization for durable signal snapshots."""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from datetime import datetime
from enum import Enum
from typing import Any

from trade_commander.domain import TradeDecision


def trade_decision_to_json(decision: TradeDecision) -> str:
    """Serialize a trade decision into stable JSON."""

    return json.dumps(_serialize_value(decision), sort_keys=True)


def raw_decision_strategy(raw_json: str) -> str:
    """Read the primary strategy label from a saved raw decision snapshot."""

    data = _load_raw_json(raw_json)
    value = data.get("primary_strategy")
    return str(value) if value else "NoStrategy"


def raw_decision_direction(raw_json: str) -> str:
    """Read the direction label from a saved raw decision snapshot."""

    data = _load_raw_json(raw_json)
    value = data.get("direction")
    return str(value) if value else "LONG"


def _serialize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _serialize_value(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, list | tuple):
        return [_serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _serialize_value(item) for key, item in value.items()}
    return value


def _load_raw_json(raw_json: str) -> dict[str, Any]:
    data = json.loads(raw_json)
    return data if isinstance(data, dict) else {}
