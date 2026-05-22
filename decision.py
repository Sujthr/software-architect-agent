"""
Decision layer: produce an ArchitectureDecision from requirements + memory context.

Uses LLM Gateway with auto_route="decision".
If convergence_confidence < 0.85 and an MCP session is available, performs
web research via the search_web tool before producing the final decision.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from logging_config import get_logger
from gateway import llm
from schemas import ArchitectureDecision, DecisionInput
from utils import Timer, extract_json, log_llm_call

logger = get_logger("decision")

_SYSTEM_PROMPT = """You are a principal software architect with 20+ years of experience.
Your task is to analyze requirements and produce a concrete architecture decision.

Guidelines:
- Choose the most appropriate architecture style for the given scale and domain
- Be specific about technology choices and justify them
- Set api_design_needed, db_schema_needed, deployment_diagram_needed, and risk_assessment_needed
  based on what the user is asking for
- convergence_confidence: how confident are you this decision is complete and correct?
  - 0.9+: you have all the information needed, clear answer
  - 0.7-0.9: mostly clear but could use more research
  - <0.7: significant unknowns, need more research

Return a valid JSON object matching the ArchitectureDecision schema.
"""

_RESEARCH_SYSTEM_PROMPT = """You are a principal software architect reviewing research results.
Given the original requirements, your initial decision, and additional research data,
produce a refined and confident final architecture decision.
Return a valid JSON object matching the ArchitectureDecision schema.
Set convergence_confidence >= 0.85 since you now have sufficient research.
"""


def _build_decision_prompt(inp: DecisionInput) -> str:
    reqs = inp.requirements
    mem = inp.memory_context

    lines = [
        "## Requirements",
        f"**Domain:** {reqs.domain}",
        f"**Scale:** {reqs.scale}",
        f"**Query type:** {reqs.query_type}",
        "",
        "**Functional requirements:**",
    ]
    for fr in reqs.functional_requirements:
        lines.append(f"- {fr}")

    lines += ["", "**Non-functional requirements:**"]
    for nfr in reqs.non_functional_requirements:
        lines.append(f"- {nfr}")

    if reqs.tech_stack_hints:
        lines += ["", f"**Tech hints:** {', '.join(reqs.tech_stack_hints)}"]

    if reqs.constraints:
        lines += ["", "**Constraints:**"]
        for c in reqs.constraints:
            lines.append(f"- {c}")

    if reqs.key_entities:
        lines += ["", f"**Key entities:** {', '.join(reqs.key_entities)}"]

    if mem.summary:
        lines += ["", "## Memory Context", mem.summary]

    if mem.tech_preferences:
        lines += ["", f"**Known tech preferences:** {', '.join(mem.tech_preferences[:8])}"]

    if mem.known_constraints:
        lines += ["", f"**Known organizational constraints:** {', '.join(mem.known_constraints[:8])}"]

    lines += [
        "",
        "Based on the above, produce a complete ArchitectureDecision JSON object.",
        "Determine which artifacts are needed based on the query type.",
    ]
    return "\n".join(lines)


async def decide_architecture(
    inp: DecisionInput,
    mcp_session: Optional[Any] = None,
) -> ArchitectureDecision:
    """
    Produce an ArchitectureDecision.

    If confidence < 0.85 and mcp_session is available, calls search_web
    via MCP for additional research before the final decision.
    """
    logger.info(
        "Decision: starting for domain='%s' scale='%s'",
        inp.requirements.domain,
        inp.requirements.scale,
    )

    schema = ArchitectureDecision.model_json_schema()
    response_format = {
        "type": "json_schema",
        "schema": schema,
        "name": "ArchitectureDecision",
        "strict": True,
    }

    prompt = _build_decision_prompt(inp)

    with Timer() as t:
        try:
            result = llm.chat(
                prompt,
                system=_SYSTEM_PROMPT,
                auto_route="decision",
                response_format=response_format,
                max_tokens=3000,
                temperature=0.3,
            )
        except Exception as exc:
            logger.error("Decision: LLM call failed: %s", exc)
            raise RuntimeError(f"Decision LLM call failed: {exc}") from exc

    log_llm_call(logger, "decision", "decision", result, t.elapsed)

    try:
        data = extract_json(result)
        decision = ArchitectureDecision.model_validate(data)
    except Exception as exc:
        logger.error("Decision: parse/validation failed: %s", exc)
        raise RuntimeError(f"Decision: cannot parse LLM response: {exc}") from exc

    logger.info(
        "Decision: initial confidence=%.2f style='%s' components=%d",
        decision.convergence_confidence,
        decision.architecture_style,
        len(decision.components),
    )

    # ── MCP research loop ───────────────────────────────────────────────────
    if decision.convergence_confidence < 0.85 and mcp_session is not None:
        logger.info(
            "Decision: confidence %.2f < 0.85, performing MCP research",
            decision.convergence_confidence,
        )
        research_text = await _do_mcp_research(mcp_session, inp, decision)

        if research_text:
            logger.debug("Decision: got %d chars of research", len(research_text))
            refined_prompt = (
                f"{prompt}\n\n"
                f"## Initial Decision\n{json.dumps(decision.model_dump(), indent=2)}\n\n"
                f"## Research Results\n{research_text}\n\n"
                "Refine the architecture decision using this research. "
                "Set convergence_confidence >= 0.85."
            )

            with Timer() as t2:
                try:
                    result2 = llm.chat(
                        refined_prompt,
                        system=_RESEARCH_SYSTEM_PROMPT,
                        auto_route="decision",
                        response_format=response_format,
                        max_tokens=3000,
                        temperature=0.2,
                    )
                except Exception as exc:
                    logger.warning("Decision: refined LLM call failed: %s — using initial", exc)
                    return decision

            log_llm_call(logger, "decision (refined)", "decision", result2, t2.elapsed)

            try:
                data2 = extract_json(result2)
                decision = ArchitectureDecision.model_validate(data2)
                logger.info(
                    "Decision: refined confidence=%.2f style='%s'",
                    decision.convergence_confidence,
                    decision.architecture_style,
                )
            except Exception as exc:
                logger.warning("Decision: refined parse failed: %s — using initial", exc)

    logger.info(
        "Decision: final confidence=%.2f | api=%s db=%s deploy=%s risk=%s",
        decision.convergence_confidence,
        decision.api_design_needed,
        decision.db_schema_needed,
        decision.deployment_diagram_needed,
        decision.risk_assessment_needed,
    )
    return decision


async def _do_mcp_research(
    mcp_session: Any,
    inp: DecisionInput,
    initial_decision: ArchitectureDecision,
) -> str:
    """Call the MCP search_web tool and return the research text."""
    query = (
        f"{initial_decision.architecture_style} best practices "
        f"{inp.requirements.domain} {inp.requirements.scale} scale "
        f"{' '.join(inp.requirements.tech_stack_hints[:3])}"
    )
    logger.info("Decision: MCP search query: '%s'", query)

    try:
        tool_result = await mcp_session.call_tool(
            "search_web",
            {"query": query, "max_results": 5},
        )
        # tool_result.content is a list of TextContent objects
        parts = []
        for item in tool_result.content:
            if hasattr(item, "text"):
                parts.append(item.text)
        research = "\n".join(parts)
        logger.info("Decision: MCP search returned %d chars", len(research))
        return research
    except Exception as exc:
        logger.warning("Decision: MCP tool call failed: %s", exc)
        return ""
