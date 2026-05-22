"""
Persistent memory layer.

Storage: state/memory.json  (list of MemoryEntry JSON objects)
API:
  load_all()              -> List[MemoryEntry]
  save_entry(entry)       -> None
  search(query, domain)   -> MemoryContext
  make_entry_from_state() -> MemoryEntry
  get_summary()           -> str
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from logging_config import get_logger
from schemas import (
    ArchitectureDecision,
    ExtractedRequirements,
    MemoryContext,
    MemoryEntry,
)

logger = get_logger("memory")

_STATE_DIR = Path(__file__).parent / "state"
_MEMORY_FILE = _STATE_DIR / "memory.json"


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _ensure_state_dir() -> None:
    _STATE_DIR.mkdir(parents=True, exist_ok=True)


def _load_raw() -> List[dict]:
    _ensure_state_dir()
    if not _MEMORY_FILE.exists():
        return []
    try:
        with _MEMORY_FILE.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Failed to read memory file: %s — starting fresh", exc)
        return []


def _save_raw(entries: List[dict]) -> None:
    _ensure_state_dir()
    tmp = _MEMORY_FILE.with_suffix(".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(entries, fh, indent=2, ensure_ascii=False)
        tmp.replace(_MEMORY_FILE)
    except OSError as exc:
        logger.error("Failed to write memory file: %s", exc)
        raise


def _relevance_score(entry: MemoryEntry, query: str, domain: Optional[str]) -> float:
    """
    Simple keyword-overlap relevance score (0.0 – 1.0).
    Weights: domain match (0.4), query token overlap (0.4), recency (0.2).
    """
    score = 0.0

    # Domain match
    if domain and entry.domain.lower() == domain.lower():
        score += 0.4
    elif domain and (
        domain.lower() in entry.domain.lower()
        or entry.domain.lower() in domain.lower()
    ):
        score += 0.2

    # Token overlap with stored query
    query_tokens = set(query.lower().split())
    entry_tokens = set(entry.query.lower().split())
    overlap = len(query_tokens & entry_tokens)
    if query_tokens:
        score += 0.4 * min(overlap / len(query_tokens), 1.0)

    # Recency bonus (entries from last 7 days get a small bump)
    try:
        ts = datetime.fromisoformat(entry.timestamp)
        age_days = (datetime.now(timezone.utc) - ts).days
        if age_days < 7:
            score += 0.2 * (1 - age_days / 7)
    except ValueError:
        pass

    return min(score, 1.0)


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

def load_all() -> List[MemoryEntry]:
    """Load all persisted memory entries."""
    raw = _load_raw()
    entries: List[MemoryEntry] = []
    for item in raw:
        try:
            entries.append(MemoryEntry.model_validate(item))
        except Exception as exc:
            logger.debug("Skipping malformed memory entry: %s", exc)
    logger.debug("Loaded %d memory entries from %s", len(entries), _MEMORY_FILE)
    return entries


def save_entry(entry: MemoryEntry) -> None:
    """Append a new memory entry to persistent storage."""
    raw = _load_raw()
    raw.append(entry.model_dump())
    _save_raw(raw)
    logger.info("Memory: saved entry id=%s domain=%s", entry.id, entry.domain)


def search(query: str, domain: Optional[str] = None) -> MemoryContext:
    """
    Search memory for relevant entries, returning top-5 by relevance score.
    Aggregates tech preferences and known constraints across all entries.
    """
    logger.debug("Memory search: query='%s' domain='%s'", query[:80], domain)
    entries = load_all()

    if not entries:
        logger.debug("Memory is empty — returning empty context")
        return MemoryContext()

    # Score and rank
    scored = [(e, _relevance_score(e, query, domain)) for e in entries]
    scored.sort(key=lambda x: x[1], reverse=True)
    top5 = [e for e, score in scored[:5] if score > 0.0]

    # Aggregate preferences from ALL entries (not just top-5)
    all_tech: List[str] = []
    all_constraints: List[str] = []
    for e in entries:
        all_tech.extend(e.tech_stack)
        all_constraints.extend(e.constraints)

    # Deduplicate while preserving order
    tech_prefs = list(dict.fromkeys(all_tech))
    known_constraints = list(dict.fromkeys(all_constraints))

    summary_parts = []
    if tech_prefs:
        summary_parts.append(f"Tech preferences: {', '.join(tech_prefs[:10])}")
    if known_constraints:
        summary_parts.append(f"Known constraints: {', '.join(known_constraints[:10])}")
    if top5:
        summary_parts.append(
            f"Found {len(top5)} relevant past decisions covering domains: "
            + ", ".join({e.domain for e in top5})
        )

    ctx = MemoryContext(
        relevant_entries=top5,
        tech_preferences=tech_prefs[:15],
        known_constraints=known_constraints[:15],
        summary="\n".join(summary_parts),
    )
    logger.info(
        "Memory search returned %d relevant entries (tech_prefs=%d, constraints=%d)",
        len(top5),
        len(tech_prefs),
        len(known_constraints),
    )
    return ctx


def make_entry_from_state(
    query: str,
    requirements: ExtractedRequirements,
    decision: ArchitectureDecision,
) -> MemoryEntry:
    """Create a MemoryEntry from the current agent state."""
    return MemoryEntry(
        id=str(uuid.uuid4()),
        timestamp=datetime.now(timezone.utc).isoformat(),
        query=query,
        domain=requirements.domain,
        tech_stack=list(dict.fromkeys(requirements.tech_stack_hints + decision.tech_stack)),
        architecture_style=decision.architecture_style,
        key_decisions=decision.components[:10],
        constraints=requirements.constraints[:10],
    )


def get_summary() -> str:
    """Return a brief human-readable summary of all stored tech prefs / constraints."""
    entries = load_all()
    if not entries:
        return "No previous architecture decisions in memory."

    all_tech: List[str] = []
    all_constraints: List[str] = []
    domains: List[str] = []
    for e in entries:
        all_tech.extend(e.tech_stack)
        all_constraints.extend(e.constraints)
        domains.append(e.domain)

    tech_prefs = list(dict.fromkeys(all_tech))[:10]
    constraints = list(dict.fromkeys(all_constraints))[:10]
    unique_domains = list(dict.fromkeys(domains))[:8]

    lines = [
        f"Memory contains {len(entries)} past decision(s).",
        f"Domains seen: {', '.join(unique_domains)}",
    ]
    if tech_prefs:
        lines.append(f"Recurring tech: {', '.join(tech_prefs)}")
    if constraints:
        lines.append(f"Known constraints: {', '.join(constraints)}")

    return "\n".join(lines)
