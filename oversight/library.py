"""Load and search the obligation rule library."""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

DEFAULT_LIBRARY = Path(__file__).parent / "rules" / "library.yaml"


@dataclass
class RuleTemplate:
    id: str
    title: str
    applies_to: list[str]
    keywords: list[str]
    default_frequency: str
    default_due_offset_days: int
    evidence: list[str]
    certification_required: bool = False
    payment_linked: bool = False
    citation: str | None = None
    source: str | None = None
    notes: str | None = None
    verified: str | None = None  # where and when the citation was checked against official text


@dataclass
class RuleLibrary:
    version: str
    templates: list[RuleTemplate] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path = DEFAULT_LIBRARY) -> "RuleLibrary":
        raw = yaml.safe_load(Path(path).read_text())
        return cls(version=raw["version"], templates=[RuleTemplate(**o) for o in raw["obligations"]])

    def get(self, template_id: str) -> RuleTemplate | None:
        return next((t for t in self.templates if t.id == template_id), None)

    def match(self, text: str, contract_type: str | None = None) -> RuleTemplate | None:
        """Best template whose keyword appears in `text` (longest keyword wins)."""
        low = text.lower()
        best, best_len = None, 0
        for t in self.templates:
            if contract_type and contract_type not in t.applies_to:
                continue
            for kw in t.keywords:
                if kw in low and len(kw) > best_len:
                    best, best_len = t, len(kw)
        return best
