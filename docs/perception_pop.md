# Perception Layer — Proof of Processing (PoP)

## Overview

The Perception layer is the first cognitive layer of the Multi-Agent Software Architect Assistant.
It takes a free-text architecture query and extracts structured requirements via a single LLM call
with JSON schema–constrained output, validated by Pydantic v2.

**Source:** `perception.py` | **Schema:** `schemas.py → ExtractedRequirements`

---

## System Prompt

```
You are a senior software architect specializing in requirements analysis.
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
```

---

## User Message (dynamically constructed)

```
Architecture query:
{inp.query}

[Context from memory: {inp.memory_context}]   ← only injected when memory is non-empty

Extract all requirements and constraints from this query.
Return a JSON object matching the ExtractedRequirements schema.
```

---

## LLM Call Parameters

| Parameter       | Value                          |
|-----------------|-------------------------------|
| `auto_route`    | `"perception"`                |
| `max_tokens`    | `2048`                        |
| `temperature`   | `0.2`                         |
| `response_format` | `json_schema` (strict: True) |

---

## PoP Validation JSON Schema

This is `ExtractedRequirements.model_json_schema()` — sent as `response_format` to the LLM
and used by `model_validate()` to validate the response.

```json
{
  "type": "object",
  "title": "ExtractedRequirements",
  "description": "Structured requirements extracted from a user query.",
  "required": [
    "functional_requirements",
    "non_functional_requirements",
    "tech_stack_hints",
    "domain",
    "scale",
    "query_type",
    "key_entities",
    "constraints"
  ],
  "properties": {
    "functional_requirements": {
      "type": "array",
      "items": { "type": "string" },
      "description": "What the system must DO — features, capabilities"
    },
    "non_functional_requirements": {
      "type": "array",
      "items": { "type": "string" },
      "description": "Quality attributes: performance, security, availability, etc."
    },
    "tech_stack_hints": {
      "type": "array",
      "items": { "type": "string" },
      "description": "Explicitly or implicitly mentioned technologies"
    },
    "domain": {
      "type": "string",
      "description": "Business domain (e.g. 'e-commerce', 'healthcare', 'fintech')"
    },
    "scale": {
      "enum": ["small", "medium", "large"],
      "description": "Expected operational scale"
    },
    "query_type": {
      "enum": [
        "api_design",
        "db_schema",
        "microservices",
        "deployment",
        "risk_assessment",
        "general_architecture"
      ],
      "description": "Primary type of architecture question"
    },
    "key_entities": {
      "type": "array",
      "items": { "type": "string" },
      "description": "Core domain entities (User, Product, Order, …)"
    },
    "constraints": {
      "type": "array",
      "items": { "type": "string" },
      "description": "Hard constraints: budget, compliance, existing systems, etc."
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
extract_json(result)          ← 4-strategy fallback parser (utils.py)
        │
        ▼
ExtractedRequirements.model_validate(data)   ← Pydantic v2
        │
   ┌────┴────┐
   │  PASS   │  → returns ExtractedRequirements to agent loop
   └────┬────┘
        │  FAIL
        ▼
RuntimeError("Perception: schema validation failed")
```

**Validation enforces:**
- All 8 fields present (no partial responses accepted)
- `scale` must be one of: `small` / `medium` / `large`
- `query_type` must be one of 6 exact enum values
- All list fields must contain strings, not nested objects
