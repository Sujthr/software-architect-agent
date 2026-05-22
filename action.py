"""
Action layer: generate architecture artifacts based on the decision.

Artifacts generated (each as a separate LLM call with structured output):
  - API Design        (when decision.api_design_needed)
  - DB Schema         (when decision.db_schema_needed)
  - Deployment Diagram (when decision.deployment_diagram_needed)
  - Risk Assessment   (when decision.risk_assessment_needed)

Also provides build_full_report() to assemble a complete markdown document.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, List, Optional

from logging_config import get_logger
from gateway import llm
from schemas import (
    APIDesign,
    ActionInput,
    ActionOutput,
    AgentState,
    ArchitectureDecision,
    DBSchema,
    DeploymentDiagram,
    ExtractedRequirements,
    RiskAssessment,
)
from utils import Timer, extract_json, log_llm_call

logger = get_logger("action")


# ─────────────────────────────────────────────────────────────────────────────
# Helper: LLM call with structured output
# ─────────────────────────────────────────────────────────────────────────────

def _llm_structured(
    prompt: str,
    system: str,
    schema_model: Any,
    schema_name: str,
    max_tokens: int = 4096,
    temperature: float = 0.3,
) -> dict:
    schema = schema_model.model_json_schema()
    response_format = {
        "type": "json_schema",
        "schema": schema,
        "name": schema_name,
        "strict": True,
    }
    # Retry loop: the gateway already tries all providers immediately within
    # each request. We retry the request every RETRY_INTERVAL seconds so that
    # as individual providers cycle off their cooldowns, the gateway finds one.
    MAX_RETRIES = 10
    RETRY_INTERVAL = 8  # seconds — shorter than any provider cooldown so we
                        # catch them as soon as they become available again

    for attempt in range(MAX_RETRIES):
        try:
            with Timer() as t:
                result = llm.chat(
                    prompt,
                    system=system,
                    auto_route="decision",
                    response_format=response_format,
                    max_tokens=max_tokens,
                    temperature=temperature,
                )
            log_llm_call(logger, f"action/{schema_name}", "decision", result, t.elapsed)
            return result
        except Exception as exc:
            is_5xx = "503" in str(exc) or "502" in str(exc)
            if is_5xx and attempt < MAX_RETRIES - 1:
                logger.warning(
                    "Action: %s unavailable (attempt %d/%d) — retrying in %ds",
                    schema_name, attempt + 1, MAX_RETRIES, RETRY_INTERVAL,
                )
                time.sleep(RETRY_INTERVAL)
                continue
            raise


def _context_block(reqs: ExtractedRequirements, decision: ArchitectureDecision) -> str:
    """Shared context header for all action prompts."""
    return (
        f"## System Context\n"
        f"- Domain: {reqs.domain}\n"
        f"- Scale: {reqs.scale}\n"
        f"- Architecture: {decision.architecture_style}\n"
        f"- Tech stack: {', '.join(decision.tech_stack)}\n"
        f"- Key components: {', '.join(decision.components[:6])}\n"
        f"- Key entities: {', '.join(reqs.key_entities)}\n"
        f"- Constraints: {', '.join(reqs.constraints) or 'None'}\n"
    )


# ─────────────────────────────────────────────────────────────────────────────
# API Design
# ─────────────────────────────────────────────────────────────────────────────

_API_SYSTEM = """You are a senior API architect. Design a comprehensive, production-ready REST API.
Follow REST best practices, use proper HTTP methods, versioning, and include authentication.
Return a valid JSON object matching the APIDesign schema exactly.
Provide at least 8-12 realistic endpoints covering all key entities and operations."""


def _generate_api_design(reqs: ExtractedRequirements, decision: ArchitectureDecision) -> ActionOutput:
    logger.info("Action: generating API design")
    ctx = _context_block(reqs, decision)
    prompt = (
        f"{ctx}\n"
        f"## Original Query\n{reqs.functional_requirements}\n\n"
        f"Design a complete REST API for this system. Include:\n"
        f"- Authentication/authorization endpoints\n"
        f"- CRUD operations for all key entities: {', '.join(reqs.key_entities)}\n"
        f"- Business logic endpoints\n"
        f"- Pagination, filtering where applicable\n"
        f"Return a complete APIDesign JSON object."
    )
    try:
        result = _llm_structured(prompt, _API_SYSTEM, APIDesign, "APIDesign", max_tokens=4096)
        data = extract_json(result)
        api_design = APIDesign.model_validate(data)
        markdown = _api_to_markdown(api_design)
        logger.info("Action: API design generated with %d endpoints", len(api_design.endpoints))
        return ActionOutput(
            action_type="api_design",
            api_design=api_design,
            markdown_content=markdown,
        )
    except Exception as exc:
        logger.error("Action: API design generation failed: %s", exc)
        return ActionOutput(
            action_type="api_design",
            markdown_content=f"## API Design\n\n*Generation failed: {exc}*\n",
        )


def _api_to_markdown(api: APIDesign) -> str:
    lines = [
        "## API Design",
        "",
        f"**Base URL:** `{api.base_url}`  ",
        f"**Version:** `{api.version}`  ",
        f"**Auth Method:** {api.auth_method}",
        "",
        "### Endpoints",
        "",
        "| Method | Path | Description | Auth |",
        "|--------|------|-------------|------|",
    ]
    for ep in api.endpoints:
        auth = "Yes" if ep.auth_required else "No"
        lines.append(f"| `{ep.method}` | `{ep.path}` | {ep.description} | {auth} |")

    lines += ["", "### Endpoint Details", ""]
    for ep in api.endpoints:
        lines.append(f"#### `{ep.method} {ep.path}`")
        lines.append(f"{ep.description}")
        if ep.request_body:
            lines.append(f"\n**Request Body:**\n```json\n{json.dumps(ep.request_body, indent=2)}\n```")
        if ep.response_schema:
            lines.append(f"\n**Response Schema:**\n```json\n{json.dumps(ep.response_schema, indent=2)}\n```")
        lines.append("")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# DB Schema
# ─────────────────────────────────────────────────────────────────────────────

_DB_SYSTEM = """You are a senior database architect. Design a production-ready database schema.
Apply normalization best practices, proper indexing strategy, and foreign key relationships.
Return a valid JSON object matching the DBSchema schema exactly.
Provide detailed column definitions with types appropriate for the chosen database."""


def _generate_db_schema(reqs: ExtractedRequirements, decision: ArchitectureDecision) -> ActionOutput:
    logger.info("Action: generating DB schema")
    ctx = _context_block(reqs, decision)

    # Infer DB type from tech stack
    db_type = "PostgreSQL"
    for tech in decision.tech_stack + reqs.tech_stack_hints:
        lower = tech.lower()
        if "mysql" in lower:
            db_type = "MySQL"
            break
        if "mongo" in lower:
            db_type = "MongoDB"
            break
        if "postgres" in lower or "pg" in lower:
            db_type = "PostgreSQL"
            break
        if "sqlite" in lower:
            db_type = "SQLite"
            break

    prompt = (
        f"{ctx}\n"
        f"## Inferred Database Type\n{db_type}\n\n"
        f"## Key Entities\n{', '.join(reqs.key_entities)}\n\n"
        f"Design a complete database schema. Include:\n"
        f"- A table for each key entity\n"
        f"- Junction tables for many-to-many relationships\n"
        f"- Audit fields (created_at, updated_at) where appropriate\n"
        f"- Proper indexes for foreign keys and frequently queried fields\n"
        f"- All relationships between tables\n"
        f"Return a complete DBSchema JSON object."
    )
    try:
        result = _llm_structured(prompt, _DB_SYSTEM, DBSchema, "DBSchema", max_tokens=4096)
        data = extract_json(result)
        db_schema = DBSchema.model_validate(data)
        markdown = _db_to_markdown(db_schema)
        logger.info("Action: DB schema generated with %d tables", len(db_schema.tables))
        return ActionOutput(
            action_type="db_schema",
            db_schema=db_schema,
            markdown_content=markdown,
        )
    except Exception as exc:
        logger.error("Action: DB schema generation failed: %s", exc)
        return ActionOutput(
            action_type="db_schema",
            markdown_content=f"## Database Schema\n\n*Generation failed: {exc}*\n",
        )


def _db_to_markdown(schema: DBSchema) -> str:
    lines = [
        "## Database Schema",
        "",
        f"**Database Type:** {schema.database_type}",
        "",
    ]
    for table in schema.tables:
        lines.append(f"### Table: `{table.name}`")
        if table.description:
            lines.append(f"*{table.description}*")
        lines.append("")
        lines.append("| Column | Type | Nullable | Description |")
        lines.append("|--------|------|----------|-------------|")
        for col in table.columns:
            nullable = "Yes" if col.nullable else "No"
            lines.append(f"| `{col.name}` | `{col.type}` | {nullable} | {col.description} |")
        if table.primary_key:
            lines.append(f"\n**Primary Key:** {', '.join(f'`{k}`' for k in table.primary_key)}")
        if table.foreign_keys:
            lines.append(f"**Foreign Keys:** {', '.join(table.foreign_keys)}")
        if table.indexes:
            lines.append(f"**Indexes:** {', '.join(table.indexes)}")
        lines.append("")

    if schema.relationships:
        lines.append("### Relationships")
        for rel in schema.relationships:
            lines.append(f"- {rel}")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Deployment Diagram
# ─────────────────────────────────────────────────────────────────────────────

_DEPLOY_SYSTEM = """You are a DevOps/infrastructure architect. Design a production deployment architecture.
Consider high availability, auto-scaling, security, and cost efficiency.
Return a valid JSON object matching the DeploymentDiagram schema exactly.
Include realistic resource allocations and a text-based diagram description."""


def _generate_deployment_diagram(reqs: ExtractedRequirements, decision: ArchitectureDecision) -> ActionOutput:
    logger.info("Action: generating deployment diagram")
    ctx = _context_block(reqs, decision)
    prompt = (
        f"{ctx}\n"
        f"Design a complete deployment architecture for this {reqs.scale}-scale system.\n"
        f"Include:\n"
        f"- Infrastructure platform (cloud provider / on-prem)\n"
        f"- All services with replica counts and resource limits\n"
        f"- Network connections and data flows\n"
        f"- Scaling strategy\n"
        f"- A text-based diagram description (ASCII or markdown)\n"
        f"Return a complete DeploymentDiagram JSON object."
    )
    try:
        result = _llm_structured(prompt, _DEPLOY_SYSTEM, DeploymentDiagram, "DeploymentDiagram", max_tokens=3000)
        data = extract_json(result)
        diagram = DeploymentDiagram.model_validate(data)
        markdown = _deploy_to_markdown(diagram)
        logger.info("Action: deployment diagram generated with %d services", len(diagram.services))
        return ActionOutput(
            action_type="deployment_diagram",
            deployment_diagram=diagram,
            markdown_content=markdown,
        )
    except Exception as exc:
        logger.error("Action: deployment diagram generation failed: %s", exc)
        return ActionOutput(
            action_type="deployment_diagram",
            markdown_content=f"## Deployment Architecture\n\n*Generation failed: {exc}*\n",
        )


def _deploy_to_markdown(diagram: DeploymentDiagram) -> str:
    lines = [
        "## Deployment Architecture",
        "",
        f"**Infrastructure:** {diagram.infrastructure}",
        f"**Scaling Strategy:** {diagram.scaling_strategy}",
        "",
        "### Services",
        "",
        "| Service | Type | Replicas | Resources |",
        "|---------|------|----------|-----------|",
    ]
    for svc in diagram.services:
        res = ", ".join(f"{k}={v}" for k, v in svc.resources.items()) or "default"
        lines.append(f"| {svc.name} | {svc.type} | {svc.replicas} | {res} |")

    if diagram.connections:
        lines += ["", "### Connections", ""]
        for conn in diagram.connections:
            lines.append(f"- {conn}")

    if diagram.diagram_description:
        lines += ["", "### Diagram", "", "```", diagram.diagram_description, "```"]

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Risk Assessment
# ─────────────────────────────────────────────────────────────────────────────

_RISK_SYSTEM = """You are a senior security and risk architect. Perform a comprehensive risk assessment.
Identify technical, security, operational, compliance, and business risks.
Return a valid JSON object matching the RiskAssessment schema exactly.
Provide actionable mitigation strategies for each risk."""


def _generate_risk_assessment(reqs: ExtractedRequirements, decision: ArchitectureDecision) -> ActionOutput:
    logger.info("Action: generating risk assessment")
    ctx = _context_block(reqs, decision)
    prompt = (
        f"{ctx}\n"
        f"Perform a comprehensive risk assessment covering:\n"
        f"1. Security risks (authentication, authorization, data breaches)\n"
        f"2. Scalability and performance risks\n"
        f"3. Operational risks (deployment, monitoring, incident response)\n"
        f"4. Data integrity and consistency risks\n"
        f"5. Compliance and regulatory risks (for domain: {reqs.domain})\n"
        f"6. Vendor lock-in and technology risks\n"
        f"7. Business continuity risks\n"
        f"For each risk, specify severity (low/medium/high/critical), probability, "
        f"and a concrete mitigation strategy.\n"
        f"Return a complete RiskAssessment JSON object."
    )
    try:
        result = _llm_structured(prompt, _RISK_SYSTEM, RiskAssessment, "RiskAssessment", max_tokens=4096)
        data = extract_json(result)
        risk = RiskAssessment.model_validate(data)
        markdown = _risk_to_markdown(risk)
        logger.info(
            "Action: risk assessment generated with %d risks, overall=%s",
            len(risk.risks), risk.overall_risk_level,
        )
        return ActionOutput(
            action_type="risk_assessment",
            risk_assessment=risk,
            markdown_content=markdown,
        )
    except Exception as exc:
        logger.error("Action: risk assessment generation failed: %s", exc)
        return ActionOutput(
            action_type="risk_assessment",
            markdown_content=f"## Risk Assessment\n\n*Generation failed: {exc}*\n",
        )


def _risk_to_markdown(risk: RiskAssessment) -> str:
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    sorted_risks = sorted(risk.risks, key=lambda r: severity_order.get(r.severity, 99))

    lines = [
        "## Risk Assessment",
        "",
        f"**Overall Risk Level:** {risk.overall_risk_level.upper()}",
        "",
        "### Risk Register",
        "",
        "| Risk | Severity | Probability | Owner | Mitigation |",
        "|------|----------|-------------|-------|------------|",
    ]
    for r in sorted_risks:
        lines.append(
            f"| {r.risk} | {r.severity.upper()} | {r.probability} | {r.owner} | {r.mitigation} |"
        )

    if risk.recommendations:
        lines += ["", "### Recommendations", ""]
        for i, rec in enumerate(risk.recommendations, 1):
            lines.append(f"{i}. {rec}")

    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# Main execute_actions entry point
# ─────────────────────────────────────────────────────────────────────────────

async def execute_actions(inp: ActionInput) -> List[ActionOutput]:
    """
    Generate all requested architecture artifacts based on the decision flags.
    Each artifact is generated with a separate LLM call.
    """
    reqs = inp.requirements
    decision = inp.decision
    outputs: List[ActionOutput] = []

    logger.info(
        "Action: executing artifacts — api=%s db=%s deploy=%s risk=%s",
        decision.api_design_needed,
        decision.db_schema_needed,
        decision.deployment_diagram_needed,
        decision.risk_assessment_needed,
    )

    # Inter-artifact pause: gives providers a brief cooldown window between
    # sequential calls so RPM limits don't stack across all 4 artifacts.
    _ARTIFACT_PAUSE = 10  # seconds

    if decision.api_design_needed:
        logger.info("Action: → API design")
        outputs.append(_generate_api_design(reqs, decision))

    if decision.db_schema_needed:
        logger.info("Action: → DB schema")
        if outputs:
            await asyncio.sleep(_ARTIFACT_PAUSE)
        outputs.append(_generate_db_schema(reqs, decision))

    if decision.deployment_diagram_needed:
        logger.info("Action: → Deployment diagram")
        if outputs:
            await asyncio.sleep(_ARTIFACT_PAUSE)
        outputs.append(_generate_deployment_diagram(reqs, decision))

    if decision.risk_assessment_needed:
        logger.info("Action: → Risk assessment")
        if outputs:
            await asyncio.sleep(_ARTIFACT_PAUSE)
        outputs.append(_generate_risk_assessment(reqs, decision))

    # Always generate at least a general architecture overview
    if not outputs:
        logger.info("Action: no specific artifacts flagged — generating overview")
        outputs.append(_generate_overview(reqs, decision))

    logger.info("Action: generated %d artifact(s)", len(outputs))
    return outputs


def _generate_overview(reqs: ExtractedRequirements, decision: ArchitectureDecision) -> ActionOutput:
    """Fallback: generate a general architecture overview document."""
    md = [
        "## Architecture Overview",
        "",
        f"**Domain:** {reqs.domain}  ",
        f"**Scale:** {reqs.scale}  ",
        f"**Architecture Style:** {decision.architecture_style}",
        "",
        "### Rationale",
        "",
        decision.rationale,
        "",
        "### Components",
        "",
    ]
    for comp in decision.components:
        md.append(f"- {comp}")
    md += [
        "",
        "### Technology Stack",
        "",
    ]
    for tech in decision.tech_stack:
        md.append(f"- {tech}")
    if decision.notes:
        md += ["", "### Notes", "", decision.notes]

    return ActionOutput(
        action_type="api_design",  # use api_design as closest generic type
        markdown_content="\n".join(md),
    )


# ─────────────────────────────────────────────────────────────────────────────
# build_full_report
# ─────────────────────────────────────────────────────────────────────────────

def build_full_report(query: str, state: AgentState) -> str:
    """Assemble a complete markdown report from all agent state."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# Software Architecture Report",
        "",
        f"**Query:** {query}",
        f"**Generated:** {now}",
        f"**Iterations:** {state.iteration}",
        "",
        "---",
        "",
    ]

    # Requirements summary
    if state.requirements:
        reqs = state.requirements
        lines += [
            "## Extracted Requirements",
            "",
            f"**Domain:** {reqs.domain}  ",
            f"**Scale:** {reqs.scale}  ",
            f"**Query Type:** {reqs.query_type}",
            "",
            "### Functional Requirements",
            "",
        ]
        for fr in reqs.functional_requirements:
            lines.append(f"- {fr}")
        lines += ["", "### Non-Functional Requirements", ""]
        for nfr in reqs.non_functional_requirements:
            lines.append(f"- {nfr}")
        if reqs.key_entities:
            lines += ["", f"**Key Entities:** {', '.join(reqs.key_entities)}"]
        if reqs.constraints:
            lines += ["", "### Constraints", ""]
            for c in reqs.constraints:
                lines.append(f"- {c}")
        lines += ["", "---", ""]

    # Architecture decision
    if state.decision:
        dec = state.decision
        lines += [
            "## Architecture Decision",
            "",
            f"**Style:** {dec.architecture_style}",
            f"**Confidence:** {dec.convergence_confidence:.0%}",
            "",
            "### Rationale",
            "",
            dec.rationale,
            "",
            "### Components",
            "",
        ]
        for comp in dec.components:
            lines.append(f"- {comp}")
        lines += ["", "### Recommended Tech Stack", ""]
        for tech in dec.tech_stack:
            lines.append(f"- {tech}")
        if dec.notes:
            lines += ["", f"*{dec.notes}*"]
        lines += ["", "---", ""]

    # Artifacts
    for action_output in state.actions:
        if action_output.markdown_content:
            lines.append(action_output.markdown_content)
            lines.append("")
            lines.append("---")
            lines.append("")

    # Memory context (brief)
    if state.memory_context and state.memory_context.summary:
        lines += [
            "## Memory Context Used",
            "",
            state.memory_context.summary,
            "",
            "---",
            "",
        ]

    lines += [
        "## About This Report",
        "",
        "Generated by the Multi-Agent Software Architect Assistant.",
        f"Powered by LLM Gateway V3. Query processed in {state.iteration} iteration(s).",
    ]

    return "\n".join(lines)
