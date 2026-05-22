# Decision Layer — Proof of Processing (PoP)

## Overview

The Decision layer is the third cognitive layer of the Multi-Agent Software Architect Assistant.
It receives structured requirements (from Perception) and memory context (from Memory), then
produces a concrete architecture decision with artifact flags and a convergence confidence score.

If `convergence_confidence < 0.85` and an MCP session is available, it performs web research
via `search_web` and makes a second refined LLM call before returning.

**Source:** `decision.py` | **Schema:** `schemas.py → ArchitectureDecision`

---

## System Prompt (initial call)

```
You are a principal software architect with 20+ years of experience.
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
```

---

## System Prompt (refined call — only when confidence < 0.85)

```
You are a principal software architect reviewing research results.
Given the original requirements, your initial decision, and additional research data,
produce a refined and confident final architecture decision.
Return a valid JSON object matching the ArchitectureDecision schema.
Set convergence_confidence >= 0.85 since you now have sufficient research.
```

---

## User Message (dynamically constructed)

```
## Requirements
**Domain:** {reqs.domain}
**Scale:** {reqs.scale}
**Query type:** {reqs.query_type}

**Functional requirements:**
- {fr1}
- {fr2}
  ...

**Non-functional requirements:**
- {nfr1}
- {nfr2}
  ...

**Tech hints:** {reqs.tech_stack_hints}         ← if present
**Constraints:**                                 ← if present
- {c1}
  ...

**Key entities:** {reqs.key_entities}

## Memory Context                                ← if memory non-empty
{mem.summary}
**Known tech preferences:** {mem.tech_preferences}
**Known organizational constraints:** {mem.known_constraints}

Based on the above, produce a complete ArchitectureDecision JSON object.
Determine which artifacts are needed based on the query type.
```

If MCP research was triggered, the refined call appends:

```
## Initial Decision
{ ...initial decision JSON... }

## Research Results
{ ...search_web results... }

Refine the architecture decision using this research.
Set convergence_confidence >= 0.85.
```

---

## LLM Call Parameters

| Parameter       | Initial Call      | Refined Call (if triggered) |
|-----------------|-------------------|-----------------------------|
| `auto_route`    | `"decision"`      | `"decision"`                |
| `max_tokens`    | `3000`            | `3000`                      |
| `temperature`   | `0.3`             | `0.2`                       |
| `response_format` | `json_schema` (strict: True) | `json_schema` (strict: True) |

---

## MCP Research Trigger

```
if convergence_confidence < 0.85 AND mcp_session is not None:
    query = "{architecture_style} best practices {domain} {scale} scale {tech_hints[:3]}"
    research = search_web(query, max_results=5)   ← MCP tool call
    → second LLM call with research appended
```

---

## PoP Validation JSON Schema

This is `ArchitectureDecision.model_json_schema()` — sent as `response_format` to the LLM
and used by `model_validate()` to validate both the initial and refined responses.

```json
{
  "type": "object",
  "title": "ArchitectureDecision",
  "description": "Architecture recommendation produced by the decision layer.",
  "required": [
    "architecture_style",
    "components",
    "tech_stack",
    "rationale",
    "api_design_needed",
    "db_schema_needed",
    "deployment_diagram_needed",
    "risk_assessment_needed",
    "convergence_confidence"
  ],
  "properties": {
    "architecture_style": {
      "type": "string",
      "description": "e.g. 'Microservices', 'Monolith', 'Event-driven', 'Serverless'"
    },
    "components": {
      "type": "array",
      "items": { "type": "string" },
      "description": "High-level system components"
    },
    "tech_stack": {
      "type": "array",
      "items": { "type": "string" },
      "description": "Recommended technology stack"
    },
    "rationale": {
      "type": "string",
      "description": "Reasoning behind the chosen architecture"
    },
    "api_design_needed": {
      "type": "boolean",
      "default": false,
      "description": "Generate detailed API design?"
    },
    "db_schema_needed": {
      "type": "boolean",
      "default": false,
      "description": "Generate database schema?"
    },
    "deployment_diagram_needed": {
      "type": "boolean",
      "default": false,
      "description": "Generate deployment diagram?"
    },
    "risk_assessment_needed": {
      "type": "boolean",
      "default": false,
      "description": "Generate risk assessment?"
    },
    "convergence_confidence": {
      "type": "number",
      "minimum": 0.0,
      "maximum": 1.0,
      "description": "Confidence that this decision is ready for artifact generation (0–1)"
    },
    "notes": {
      "type": "string",
      "default": ""
    }
  }
}
```

---

## Validation Flow

```
LLM Response (JSON string)
        │
        ▼
extract_json(result)                  ← 4-strategy fallback parser (utils.py)
        │
        ▼
ArchitectureDecision.model_validate(data)    ← Pydantic v2
        │
   ┌────┴────┐
   │  PASS   │
   └────┬────┘
        │
        ▼
convergence_confidence >= 0.85?
   ┌────┴────┐
   │   YES   │ → return decision → Action layer generates artifacts
   └─────────┘
   ┌────┴────┐
   │   NO    │ → MCP search_web → refined LLM call → model_validate() again
   └─────────┘        (if no MCP: return initial decision as-is)

   FAIL at any validate() → RuntimeError("Decision: cannot parse LLM response")
```

**Validation enforces:**
- All 9 required fields present
- `convergence_confidence` in range `[0.0, 1.0]` (Pydantic `ge=0.0, le=1.0`)
- All 4 artifact flags are booleans
- `components` and `tech_stack` are string arrays
- `architecture_style` and `rationale` are non-empty strings
