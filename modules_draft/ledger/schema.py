"""Data structures and JSON persistence for the 雕龍 cross-chapter Story-State Ledger (設定帳本)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class Provenance:
    chapter: int
    paragraph: int
    quote: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class CharacterState:
    name: str
    aliases: List[str] = field(default_factory=list)
    kinship: Dict[str, Dict[str, Any]] = field(default_factory=dict)  # target -> {relation, chapter, paragraph, quote}
    status: str = "alive"  # "alive" | "dead" | "missing"
    death_event: Optional[Dict[str, Any]] = None  # {chapter, paragraph, quote}
    injuries: List[Dict[str, Any]] = field(default_factory=list)  # [{desc, body_part, healed, chapter, paragraph, quote, healed_chapter}]
    locations: List[Dict[str, Any]] = field(default_factory=list)  # [{place, chapter, paragraph, time_hint, quote}]
    appearance: List[Dict[str, Any]] = field(default_factory=list)  # [{trait, side, chapter, paragraph, quote}]
    first_seen: Optional[Dict[str, int]] = None
    last_seen: Optional[Dict[str, int]] = None
    mentions: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "CharacterState":
        return cls(**d)


@dataclass
class ItemState:
    name: str
    canonical: str
    status: str = "possessed"  # "possessed" | "consumed" | "lost" | "destroyed" | "given"
    owner: str = ""
    count: Optional[int] = None
    unit: str = ""
    properties: List[Dict[str, Any]] = field(default_factory=list)  # [{prop, kind, chapter, paragraph, quote}]
    events: List[Dict[str, Any]] = field(default_factory=list)  # [{action, actor, count, chapter, paragraph, quote}]
    first_seen: Optional[Dict[str, int]] = None
    last_seen: Optional[Dict[str, int]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ItemState":
        return cls(**d)


@dataclass
class AbilityStatState:
    entity: str
    kind: str  # "cultivation" | "game_level" | "stat" | "currency"
    name: str
    history: List[Dict[str, Any]] = field(default_factory=list)  # [{value, raw, chapter, paragraph, quote}]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AbilityStatState":
        return cls(**d)


@dataclass
class LocationEdge:
    origin: str
    destination: str
    distance_km: Optional[float] = None
    distance_raw: str = ""
    travel_minutes: Optional[float] = None
    travel_raw: str = ""
    chapter: int = 0
    paragraph: int = 0
    quote: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "LocationEdge":
        return cls(**d)


@dataclass
class WorldRule:
    rule: str
    category: str = "general"  # "magic" | "system" | "era" | "physics" | "social" | "general"
    chapter: int = 0
    paragraph: int = 0
    quote: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "WorldRule":
        return cls(**d)


@dataclass
class ForeshadowingItem:
    fid: str
    kind: str  # "promise" | "foreshadowing"
    text: str
    chapter: int
    paragraph: int
    resolved_chapter: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ForeshadowingItem":
        return cls(**d)



@dataclass
class AttributeFact:
    """Fine-grained cross-chapter attribute fact (Round 7): object_detail, quantity, tenure, writing_tool, event_date, discovery."""
    entity: str
    attr_type: str  # object_detail | quantity | tenure | writing_tool | event_date | discovery
    value: str
    chapter: int
    paragraph: int
    quote: str = ""
    valid_from_ch: int = 0
    valid_to_ch: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AttributeFact":
        return cls(**d)


@dataclass
class StoryLedger:
    work_id: str
    work_title: str = ""
    genre: str = "unknown"  # "純修仙" | "都市修仙" | "網遊" | "都市" | "unknown"
    era: str = "unknown"    # "ancient" | "modern" | "game" | "unknown"
    chapters_indexed: List[int] = field(default_factory=list)
    characters: Dict[str, CharacterState] = field(default_factory=dict)
    items: Dict[str, ItemState] = field(default_factory=dict)
    abilities: Dict[str, AbilityStatState] = field(default_factory=dict)  # key: f"{entity}:{kind}:{name}"
    location_edges: List[LocationEdge] = field(default_factory=list)
    world_rules: List[WorldRule] = field(default_factory=list)
    foreshadowing: List[ForeshadowingItem] = field(default_factory=list)
    timeline_summary: Dict[str, Any] = field(default_factory=dict)
    attributes: List[AttributeFact] = field(default_factory=list)
    graph_edges: List[Dict[str, Any]] = field(default_factory=list)
    graph_alerts: List[Dict[str, Any]] = field(default_factory=list)
    past_events: List[Dict[str, Any]] = field(default_factory=list)
    known_facts: List[Dict[str, Any]] = field(default_factory=list)
    item_transfers: List[Dict[str, Any]] = field(default_factory=list)
    documents: List[Dict[str, Any]] = field(default_factory=list)
    event_locations: List[Dict[str, Any]] = field(default_factory=list)
    spatial_relations: List[Dict[str, Any]] = field(default_factory=list)
    fixed_traits: List[Dict[str, Any]] = field(default_factory=list)
    cognition_events: List[Dict[str, Any]] = field(default_factory=list)
    event_dates: List[Dict[str, Any]] = field(default_factory=list)
    entity_aliases: Dict[str, List[str]] = field(default_factory=dict)
    state_changes: List[Dict[str, Any]] = field(default_factory=list)
    version: str = "ledger-v1.4"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "version": self.version,
            "work_id": self.work_id,
            "work_title": self.work_title,
            "genre": self.genre,
            "era": self.era,
            "chapters_indexed": self.chapters_indexed,
            "characters": {k: v.to_dict() for k, v in self.characters.items()},
            "items": {k: v.to_dict() for k, v in self.items.items()},
            "abilities": {k: v.to_dict() for k, v in self.abilities.items()},
            "location_edges": [e.to_dict() for e in self.location_edges],
            "world_rules": [r.to_dict() for r in self.world_rules],
            "foreshadowing": [f.to_dict() for f in self.foreshadowing],
            "timeline_summary": self.timeline_summary,
            "attributes": [a.to_dict() for a in self.attributes],
            "graph_edges": list(self.graph_edges),
            "graph_alerts": list(self.graph_alerts),
            "past_events": list(self.past_events),
            "known_facts": list(self.known_facts),
            "item_transfers": list(self.item_transfers),
            "documents": list(self.documents),
            "event_locations": list(self.event_locations),
            "spatial_relations": list(self.spatial_relations),
            "fixed_traits": list(self.fixed_traits),
            "cognition_events": list(self.cognition_events),
            "event_dates": list(self.event_dates),
            "entity_aliases": {k: list(v) for k, v in self.entity_aliases.items()},
            "state_changes": list(self.state_changes),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StoryLedger":
        return cls(
            version=d.get("version", "ledger-v1.0"),
            work_id=d["work_id"],
            work_title=d.get("work_title", ""),
            genre=d.get("genre", "unknown"),
            era=d.get("era", "unknown"),
            chapters_indexed=list(d.get("chapters_indexed", [])),
            characters={k: CharacterState.from_dict(v) for k, v in d.get("characters", {}).items()},
            items={k: ItemState.from_dict(v) for k, v in d.get("items", {}).items()},
            abilities={k: AbilityStatState.from_dict(v) for k, v in d.get("abilities", {}).items()},
            location_edges=[LocationEdge.from_dict(v) for v in d.get("location_edges", [])],
            world_rules=[WorldRule.from_dict(v) for v in d.get("world_rules", [])],
            foreshadowing=[ForeshadowingItem.from_dict(v) for v in d.get("foreshadowing", [])],
            timeline_summary=dict(d.get("timeline_summary", {})),
            attributes=[AttributeFact.from_dict(a) for a in d.get("attributes", [])],
            graph_edges=list(d.get("graph_edges", [])),
            graph_alerts=list(d.get("graph_alerts", [])),
            past_events=list(d.get("past_events", [])),
            known_facts=list(d.get("known_facts", [])),
            item_transfers=list(d.get("item_transfers", [])),
            documents=list(d.get("documents", [])),
            event_locations=list(d.get("event_locations", [])),
            spatial_relations=list(d.get("spatial_relations", [])),
            fixed_traits=list(d.get("fixed_traits", [])),
            cognition_events=list(d.get("cognition_events", [])),
            event_dates=list(d.get("event_dates", [])),
            entity_aliases={k: list(v) for k, v in d.get("entity_aliases", {}).items()},
            state_changes=list(d.get("state_changes", [])),
        )

    def save(self, path: Path | str) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: Path | str) -> "StoryLedger":
        p = Path(path)
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8")))

    def stats(self) -> Dict[str, int]:
        return {
            "chapters": len(self.chapters_indexed),
            "characters": len(self.characters),
            "items": len(self.items),
            "abilities": len(self.abilities),
            "location_edges": len(self.location_edges),
            "world_rules": len(self.world_rules),
            "foreshadowing": len(self.foreshadowing),
            "attributes": len(self.attributes),
            "graph_edges": len(self.graph_edges),
            "graph_alerts": len(self.graph_alerts),
            "fixed_traits": len(self.fixed_traits),
            "entity_aliases": len(self.entity_aliases),
            "state_changes": len(self.state_changes),
        }
