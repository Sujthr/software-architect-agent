"""
Perception layer: extract structured requirements from a free-text query.

Uses LLM Gateway with auto_route="perception" and structured output
(response_format with ExtractedRequirements JSON schema).
"""
from __future__ import annotations

from logging_config import get_logger
from gateway import llm
from schemas import ExtractedRequirements, PerceptionInput
from utils import Timer, extract_json, log_llm_call

logger = get_logger("perception")

_SYSTEM_PROMPT = """You are a senior software architect specializing in requirements analysis.
Your task is to analyze a user's architecture query and extract structured requirements.

Always respond with a valid JSON object that matches the required schema exactly.
Be precise, technical, and comprehensive in your extraction.

For query_type, choose the MOST specific type:
- "api_design" for REST/GraphQL/gRPC API design questions
- "db_schema" for database design and schema questions
- "microservices" for microservices architecture questions
- "deployment" for deployment, infrastructure, DevOps questions
- "risk_assessment" for security, compliance, risk analysis questions
- "general_architecture" for broad system design questions

For scale:
- "small": < 1K daily users, single team
- "medium": 1K–100K daily users, a few teams
- "large": 100K+ daily users, multiple teams
"""


def extract_requirements(inp: PerceptionInput) -> ExtractedRequirements:
    """
    Call the LLM to extract structured requirements from the user query.

    Args:
        inp: PerceptionInput with query and optional memory context

    Returns:
        ExtractedRequirements (validated Pydantic model)

    Raises:
        RuntimeError: if the LLM call fails or the response cannot be parsed
    """
    logger.info("Perception: extracting requirements for query='%s'", inp.query[:80])

    # Build user message
    user_parts = [f"Architecture query:\n{inp.query}"]
    if inp.memory_context:
        user_parts.append(f"\nContext from memory:\n{inp.memory_context}")
    user_parts.append(
        "\nExtract all requirements and constraints from this query. "
        "Return a JSON object matching the ExtractedRequirements schema."
    )
    user_message = "\n".join(user_parts)

    schema = ExtractedRequirements.model_json_schema()
    response_format = {
        "type": "json_schema",
        "schema": schema,
        "name": "ExtractedRequirements",
        "strict": True,
    }

    with Timer() as t:
        try:
            result = llm.chat(
                user_message,
                system=_SYSTEM_PROMPT,
                auto_route="perception",
                response_format=response_format,
                max_tokens=2048,
                temperature=0.2,
            )
        except Exception as exc:
            logger.error("Perception: LLM call failed: %s", exc)
            raise RuntimeError(f"Perception LLM call failed: {exc}") from exc

    log_llm_call(logger, "perception", "perception", result, t.elapsed)

    # Extract JSON with fallback chain
    try:
        data = extract_json(result)
    except ValueError as exc:
        logger.error("Perception: JSON extraction failed: %s", exc)
        raise RuntimeError(f"Perception: cannot parse LLM response: {exc}") from exc

    # Validate with Pydantic
    try:
        requirements = ExtractedRequirements.model_validate(data)
    except Exception as exc:
        logger.error("Perception: schema validation failed: %s | data=%s", exc, data)
        raise RuntimeError(f"Perception: schema validation failed: {exc}") from exc

    logger.info(
        "Perception: extracted domain='%s' scale='%s' query_type='%s' "
        "functional=%d non_functional=%d entities=%d",
        requirements.domain,
        requirements.scale,
        requirements.query_type,
        len(requirements.functional_requirements),
        len(requirements.non_functional_requirements),
        len(requirements.key_entities),
    )
    logger.debug("Perception: full requirements: %s", requirements.model_dump())
    return requirements
