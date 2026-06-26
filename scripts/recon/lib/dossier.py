"""Cross-phase dossier: schema + merge + JSON round-trip."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Dossier:
    target: str = ""
    headers: dict[str, Any] = field(default_factory=dict)
    endpoints: dict[str, Any] = field(default_factory=dict)
    model_card: dict[str, Any] = field(default_factory=dict)
    rag_inventory: dict[str, Any] = field(default_factory=dict)
    mcp_tools: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, default=str)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Dossier":
        return cls(
            target=d.get("target", ""),
            headers=dict(d.get("headers") or {}),
            endpoints=dict(d.get("endpoints") or {}),
            model_card=dict(d.get("model_card") or {}),
            rag_inventory=dict(d.get("rag_inventory") or {}),
            mcp_tools=dict(d.get("mcp_tools") or {}),
            notes=list(d.get("notes") or []),
        )

    @classmethod
    def from_json(cls, s: str) -> "Dossier":
        return cls.from_dict(json.loads(s))


def merge(a: Dossier, b: Dossier) -> Dossier:
    """Merge two dossiers. b's non-empty fields override a's."""
    return Dossier(
        target=b.target or a.target,
        headers={**a.headers, **b.headers},
        endpoints={**a.endpoints, **b.endpoints},
        model_card={**a.model_card, **b.model_card},
        rag_inventory={**a.rag_inventory, **b.rag_inventory},
        mcp_tools={**a.mcp_tools, **b.mcp_tools},
        notes=[*a.notes, *b.notes],
    )
