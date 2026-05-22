"""
Multi-Agent Software Architect Assistant — Main Agent Loop

Usage:
    uv run python agent6.py "Design a REST API for user authentication"
    uv run python agent6.py "Design microservices for e-commerce" --no-mcp

Architecture:
    Perception → Memory → Decision (with optional MCP research) → Action → Export
"""
from __future__ import annotations

# ── Logging MUST be set up before any other imports that might log ───────────
from logging_config import setup_logging, get_logger
setup_logging("architect.agent")  # configure root logger

import argparse
import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncGenerator, Optional

from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.rule import Rule

load_dotenv()

import memory
import perception
import decision as decision_mod
import action as action_mod
from schemas import (
    AgentState,
    DecisionInput,
    MemoryContext,
    PerceptionInput,
)

logger = get_logger("agent")
console = Console()

_EXPORTS_DIR = Path(__file__).parent / "exports"


# ═════════════════════════════════════════════════════════════════════════════
# MCP Session Context Manager
# ═════════════════════════════════════════════════════════════════════════════

@asynccontextmanager
async def mcp_session_context(use_mcp: bool = True) -> AsyncGenerator[Optional[Any], None]:
    """
    Start the MCP server as a subprocess and yield a client session.
    Yields None if use_mcp=False or if the server fails to start.

    Uses AsyncExitStack to separate setup errors (→ yield None) from body
    exceptions (→ propagate naturally), avoiding the @asynccontextmanager
    rule that forbids yielding after athrow() is called.
    """
    from contextlib import AsyncExitStack

    if not use_mcp:
        logger.info("MCP disabled (--no-mcp flag)")
        yield None
        return

    try:
        from mcp import ClientSession
        from mcp.client.stdio import stdio_client, StdioServerParameters
    except ImportError:
        logger.warning("mcp package not installed — running without MCP")
        console.print("[yellow]MCP not installed — running without research tools[/yellow]")
        yield None
        return

    server_script = Path(__file__).parent / "mcp_server.py"
    if not server_script.exists():
        logger.warning("MCP server script not found: %s", server_script)
        yield None
        return

    stack = AsyncExitStack()
    session = None

    try:
        await stack.__aenter__()
        server_params = StdioServerParameters(
            command=sys.executable,
            args=[str(server_script)],
            env=None,
        )
        logger.info("Starting MCP server subprocess: %s", server_script.name)
        read, write = await stack.enter_async_context(stdio_client(server_params))
        session = await stack.enter_async_context(ClientSession(read, write))
        await session.initialize()
        tools = await session.list_tools()
        tool_names = [t.name for t in tools.tools]
        logger.info("MCP session ready — tools: %s", tool_names)
        console.print(f"[dim]MCP tools available: {', '.join(tool_names)}[/dim]")
    except Exception as exc:
        await stack.aclose()
        logger.warning("MCP session failed to start: %s — continuing without MCP", exc)
        console.print(f"[yellow]MCP unavailable ({exc}) — continuing without research tools[/yellow]")
        yield None
        return

    try:
        yield session
    finally:
        await stack.aclose()


# ═════════════════════════════════════════════════════════════════════════════
# MCP Research helper (called when confidence is low mid-loop)
# ═════════════════════════════════════════════════════════════════════════════

async def call_mcp_search(session: Any, state: AgentState) -> str:
    """Call search_web via MCP for additional context during iteration."""
    if session is None or state.requirements is None:
        return ""
    reqs = state.requirements
    query = (
        f"{reqs.domain} architecture best practices "
        f"{' '.join(reqs.tech_stack_hints[:2])} {reqs.scale} scale"
    )
    logger.info("Agent: mid-loop MCP search: '%s'", query[:80])
    try:
        tool_result = await session.call_tool(
            "search_web",
            {"query": query, "max_results": 3},
        )
        parts = []
        for item in tool_result.content:
            if hasattr(item, "text"):
                parts.append(item.text)
        research = "\n".join(parts)
        logger.info("Agent: mid-loop MCP returned %d chars", len(research))
        return research
    except Exception as exc:
        logger.warning("Agent: mid-loop MCP search failed: %s", exc)
        return ""


# ═════════════════════════════════════════════════════════════════════════════
# Export helper
# ═════════════════════════════════════════════════════════════════════════════

def export_to_file(state: AgentState) -> str:
    """Write the final markdown report to exports/ and return the path."""
    _EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    # Sanitize query for filename
    safe_query = "".join(
        c if c.isalnum() or c in " _-" else "_" for c in state.query[:50]
    ).strip().replace(" ", "_")
    filename = f"{ts}_{safe_query}.md"
    export_path = _EXPORTS_DIR / filename

    content = state.final_output or "No output generated."
    with export_path.open("w", encoding="utf-8") as fh:
        fh.write(content)

    logger.info("Exported report to: %s", export_path)
    return str(export_path)


# ═════════════════════════════════════════════════════════════════════════════
# Main Agent Loop
# ═════════════════════════════════════════════════════════════════════════════

async def run_agent(query: str, use_mcp: bool = True) -> AgentState:
    """
    Run the full multi-agent architecture pipeline.

    Layers: Perception → Memory → Decision (with optional MCP) → Action → Export

    Convergence: loops up to MAX_ITER times until decision.convergence_confidence >= 0.85
    """
    MAX_ITER = 6
    state = AgentState(query=query)

    logger.info("=" * 60)
    logger.info("Agent starting | query='%s'", query[:80])
    logger.info("=" * 60)

    console.print(Rule(f"[bold cyan]Software Architect Agent[/bold cyan]"))
    console.print(Panel(query, title="Query", border_style="cyan"))

    async with mcp_session_context(use_mcp=use_mcp) as session:

        while not state.done and state.iteration < MAX_ITER:
            state.iteration += 1
            logger.info("─── Iteration %d/%d ───", state.iteration, MAX_ITER)
            console.print(f"\n[bold]Iteration {state.iteration}/{MAX_ITER}[/bold]")

            # ── Perception (first iteration only) ────────────────────────────
            if state.requirements is None:
                console.print("[dim]→ Perception: extracting requirements...[/dim]")
                memory_summary = memory.get_summary()
                logger.info("Agent: running perception layer")
                try:
                    state.requirements = perception.extract_requirements(
                        PerceptionInput(query=query, memory_context=memory_summary)
                    )
                    console.print(
                        f"  [green]✓[/green] Domain: [bold]{state.requirements.domain}[/bold] | "
                        f"Scale: {state.requirements.scale} | "
                        f"Type: {state.requirements.query_type}"
                    )
                except RuntimeError as exc:
                    logger.error("Agent: perception failed: %s", exc)
                    console.print(f"[red]Perception failed: {exc}[/red]")
                    raise

            # ── Memory lookup (first iteration only) ─────────────────────────
            if state.memory_context is None:
                console.print("[dim]→ Memory: searching past decisions...[/dim]")
                logger.info("Agent: searching memory")
                state.memory_context = memory.search(
                    query, state.requirements.domain
                )
                n = len(state.memory_context.relevant_entries)
                if n > 0:
                    console.print(f"  [green]✓[/green] Found {n} relevant past decision(s)")
                else:
                    console.print("  [dim]No relevant past decisions found[/dim]")

            # ── Decision ──────────────────────────────────────────────────────
            console.print("[dim]→ Decision: generating architecture decision...[/dim]")
            logger.info("Agent: running decision layer (iter %d)", state.iteration)
            try:
                state.decision = await decision_mod.decide_architecture(
                    DecisionInput(
                        requirements=state.requirements,
                        memory_context=state.memory_context,
                    ),
                    mcp_session=session,
                )
            except RuntimeError as exc:
                logger.error("Agent: decision failed: %s", exc)
                console.print(f"[red]Decision failed: {exc}[/red]")
                raise

            conf = state.decision.convergence_confidence
            style = state.decision.architecture_style
            console.print(
                f"  [green]✓[/green] Architecture: [bold]{style}[/bold] | "
                f"Confidence: [{'green' if conf >= 0.85 else 'yellow'}]{conf:.0%}[/{'green' if conf >= 0.85 else 'yellow'}]"
            )
            logger.info(
                "Agent: decision confidence=%.2f style='%s'",
                conf, style,
            )

            # ── Convergence check ─────────────────────────────────────────────
            if conf >= 0.85:
                logger.info("Agent: confidence threshold reached — generating artifacts")
                console.print("[dim]→ Action: generating architecture artifacts...[/dim]")

                try:
                    state.actions = await action_mod.execute_actions(
                        action_mod.ActionInput(
                            requirements=state.requirements,
                            decision=state.decision,
                        )
                    )
                except Exception as exc:
                    logger.error("Agent: action layer failed: %s", exc)
                    console.print(f"[red]Action generation failed: {exc}[/red]")
                    state.actions = []

                artifact_types = [a.action_type for a in state.actions]
                console.print(
                    f"  [green]✓[/green] Artifacts: {', '.join(artifact_types) or 'overview'}"
                )
                state.done = True

            else:
                # Not converged — gather more context for next iteration
                logger.info(
                    "Agent: confidence %.2f < 0.85, gathering more context", conf
                )
                console.print(
                    f"  [yellow]↻[/yellow] Confidence {conf:.0%} < 85% — gathering more research..."
                )
                if session is not None:
                    research = await call_mcp_search(session, state)
                    if research:
                        state.memory_context = MemoryContext(
                            relevant_entries=state.memory_context.relevant_entries,
                            tech_preferences=state.memory_context.tech_preferences,
                            known_constraints=state.memory_context.known_constraints,
                            summary=state.memory_context.summary + f"\n\nResearch:\n{research}",
                        )
                        logger.info("Agent: appended %d chars of research to memory context", len(research))

        # ── Loop ended ────────────────────────────────────────────────────────
        if not state.done:
            logger.warning(
                "Agent: reached MAX_ITER=%d without convergence — forcing completion",
                MAX_ITER,
            )
            console.print(
                f"[yellow]Max iterations ({MAX_ITER}) reached — using best available decision[/yellow]"
            )
            if state.decision and not state.actions:
                state.actions = await action_mod.execute_actions(
                    action_mod.ActionInput(
                        requirements=state.requirements,
                        decision=state.decision,
                    )
                )
            state.done = True

    # ── Persist to memory ─────────────────────────────────────────────────────
    if state.requirements and state.decision:
        logger.info("Agent: persisting decision to memory")
        entry = memory.make_entry_from_state(query, state.requirements, state.decision)
        memory.save_entry(entry)
        console.print("[dim]→ Memory: decision persisted[/dim]")

    # ── Build and export report ───────────────────────────────────────────────
    logger.info("Agent: building final report")
    state.final_output = action_mod.build_full_report(query, state)
    state.export_path = export_to_file(state)

    console.print(
        Panel(
            f"[green]Report saved to:[/green] {state.export_path}",
            title="[bold green]Complete[/bold green]",
            border_style="green",
        )
    )
    logger.info("Agent: done — export=%s", state.export_path)
    return state


# ═════════════════════════════════════════════════════════════════════════════
# CLI entry point
# ═════════════════════════════════════════════════════════════════════════════

async def main(query: str, use_mcp: bool = True) -> None:
    """Run the agent and display the final report."""
    try:
        state = await run_agent(query, use_mcp=use_mcp)
    except Exception as exc:
        logger.exception("Agent run failed with unhandled exception")
        console.print(f"\n[bold red]Fatal error:[/bold red] {exc}")
        console.print(
            "[dim]Is the LLM Gateway running on http://localhost:8101?[/dim]\n"
            "[dim]Try: cd llm_gatewayV3 && python main.py[/dim]"
        )
        sys.exit(1)

    # Display report in terminal
    if state.final_output:
        console.print(Rule("[bold]Architecture Report[/bold]"))
        console.print(Markdown(state.final_output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Multi-Agent Software Architect Assistant",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  uv run python agent6.py "Design a REST API for user authentication"
  uv run python agent6.py "Microservices for e-commerce" --no-mcp
  uv run python agent6.py "Risk assessment for healthcare records"
        """,
    )
    parser.add_argument(
        "query",
        help="Architecture query to process",
    )
    parser.add_argument(
        "--no-mcp",
        action="store_true",
        default=False,
        help="Disable MCP research tools (faster, offline mode)",
    )
    args = parser.parse_args()

    asyncio.run(main(args.query, use_mcp=not args.no_mcp))
