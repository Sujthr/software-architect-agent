"""
All Pydantic v2 models used at every layer boundary.
NO raw dicts should cross module boundaries — use these models everywhere.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


# ═══════════════════════════════════════════════════════════════════════════════
# Perception Layer
# ═══════════════════════════════════════════════════════════════════════════════

class PerceptionInput(BaseModel):
    """Input to the perception layer."""
    query: str
    memory_context: Optional[str] = None


class ExtractedRequirements(BaseModel):
    """Structured requirements extracted from a user query."""
    functional_requirements: List[str] = Field(
        description="What the system must DO — features, capabilities"
    )
    non_functional_requirements: List[str] = Field(
        description="Quality attributes: performance, security, availability, etc."
    )
    tech_stack_hints: List[str] = Field(
        description="Explicitly or implicitly mentioned technologies"
    )
    domain: str = Field(
        description="Business domain (e.g. 'e-commerce', 'healthcare', 'fintech')"
    )
    scale: Literal["small", "medium", "large"] = Field(
        description="Expected operational scale"
    )
    query_type: Literal[
        "api_design",
        "db_schema",
        "microservices",
        "deployment",
        "risk_assessment",
        "general_architecture",
    ] = Field(description="Primary type of architecture question")
    key_entities: List[str] = Field(
        description="Core domain entities (User, Product, Order, …)"
    )
    constraints: List[str] = Field(
        description="Hard constraints: budget, compliance, existing systems, etc."
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Memory Layer
# ═══════════════════════════════════════════════════════════════════════════════

class MemoryEntry(BaseModel):
    """A single persisted memory record."""
    id: str
    timestamp: str  # ISO-8601
    query: str
    domain: str
    tech_stack: List[str]
    architecture_style: str
    key_decisions: List[str]
    constraints: List[str]


class MemoryContext(BaseModel):
    """Aggregated context retrieved from memory for the current query."""
    relevant_entries: List[MemoryEntry] = Field(default_factory=list)
    tech_preferences: List[str] = Field(default_factory=list)
    known_constraints: List[str] = Field(default_factory=list)
    summary: str = ""


# ═══════════════════════════════════════════════════════════════════════════════
# Decision Layer
# ═══════════════════════════════════════════════════════════════════════════════

class DecisionInput(BaseModel):
    """Input to the decision layer."""
    requirements: ExtractedRequirements
    memory_context: MemoryContext


class ArchitectureDecision(BaseModel):
    """Architecture recommendation produced by the decision layer."""
    architecture_style: str = Field(
        description="e.g. 'Microservices', 'Monolith', 'Event-driven', 'Serverless'"
    )
    components: List[str] = Field(description="High-level system components")
    tech_stack: List[str] = Field(description="Recommended technology stack")
    rationale: str = Field(description="Reasoning behind the chosen architecture")

    api_design_needed: bool = Field(
        default=False, description="Generate detailed API design?"
    )
    db_schema_needed: bool = Field(
        default=False, description="Generate database schema?"
    )
    deployment_diagram_needed: bool = Field(
        default=False, description="Generate deployment diagram?"
    )
    risk_assessment_needed: bool = Field(
        default=False, description="Generate risk assessment?"
    )

    convergence_confidence: float = Field(
        ge=0.0, le=1.0,
        description="Confidence that this decision is ready for artifact generation (0–1)"
    )
    notes: str = ""


# ═══════════════════════════════════════════════════════════════════════════════
# Action Layer — API Design
# ═══════════════════════════════════════════════════════════════════════════════

class APIEndpoint(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    path: str
    description: str
    request_body: Optional[Dict[str, Any]] = None
    response_schema: Dict[str, Any] = Field(default_factory=dict)
    auth_required: bool = True


class APIDesign(BaseModel):
    base_url: str
    version: str
    auth_method: str
    endpoints: List[APIEndpoint]


# ═══════════════════════════════════════════════════════════════════════════════
# Action Layer — DB Schema
# ═══════════════════════════════════════════════════════════════════════════════

class DBColumn(BaseModel):
    name: str
    type: str
    nullable: bool = False
    description: str = ""


class DBTable(BaseModel):
    name: str
    columns: List[DBColumn]
    primary_key: List[str]
    foreign_keys: List[str] = Field(default_factory=list)
    indexes: List[str] = Field(default_factory=list)
    description: str = ""


class DBSchema(BaseModel):
    database_type: str
    tables: List[DBTable]
    relationships: List[str] = Field(default_factory=list)


# ═══════════════════════════════════════════════════════════════════════════════
# Action Layer — Deployment Diagram
# ═══════════════════════════════════════════════════════════════════════════════

class DeploymentService(BaseModel):
    name: str
    type: str  # "container", "function", "database", "queue", "cdn", etc.
    replicas: int = 1
    resources: Dict[str, str] = Field(
        default_factory=dict,
        description="e.g. {'cpu': '500m', 'memory': '512Mi'}"
    )


class DeploymentDiagram(BaseModel):
    infrastructure: str  # "Kubernetes", "ECS", "Lambda", "VMs", etc.
    services: List[DeploymentService]
    connections: List[str] = Field(
        default_factory=list,
        description="Human-readable connection descriptions"
    )
    scaling_strategy: str
    diagram_description: str = Field(
        description="Text representation of the deployment diagram"
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Action Layer — Risk Assessment
# ═══════════════════════════════════════════════════════════════════════════════

class RiskItem(BaseModel):
    risk: str
    severity: Literal["low", "medium", "high", "critical"]
    probability: Literal["low", "medium", "high"]
    mitigation: str
    owner: str = "Engineering Team"


class RiskAssessment(BaseModel):
    risks: List[RiskItem]
    overall_risk_level: Literal["low", "medium", "high", "critical"]
    recommendations: List[str]


# ═══════════════════════════════════════════════════════════════════════════════
# Action Layer — Output
# ═══════════════════════════════════════════════════════════════════════════════

class ActionInput(BaseModel):
    requirements: ExtractedRequirements
    decision: ArchitectureDecision


class ActionOutput(BaseModel):
    action_type: Literal[
        "api_design", "db_schema", "deployment_diagram", "risk_assessment"
    ]
    api_design: Optional[APIDesign] = None
    db_schema: Optional[DBSchema] = None
    deployment_diagram: Optional[DeploymentDiagram] = None
    risk_assessment: Optional[RiskAssessment] = None
    markdown_content: str = ""


# ═══════════════════════════════════════════════════════════════════════════════
# Agent State
# ═══════════════════════════════════════════════════════════════════════════════

class AgentState(BaseModel):
    query: str
    iteration: int = 0
    requirements: Optional[ExtractedRequirements] = None
    memory_context: Optional[MemoryContext] = None
    decision: Optional[ArchitectureDecision] = None
    actions: List[ActionOutput] = Field(default_factory=list)
    done: bool = False
    final_output: Optional[str] = None
    export_path: Optional[str] = None
