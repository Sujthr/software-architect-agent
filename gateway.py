"""
Gateway wrapper: injects llm_gatewayV3 onto sys.path and exposes a singleton LLM instance.

Usage:
    from gateway import llm
    result = llm.chat("Hello", auto_route="decision")
"""
import sys
from pathlib import Path

# Ensure llm_gatewayV3 is importable regardless of the working directory
_GATEWAY_DIR = Path(__file__).parent / "llm_gatewayV3"
if str(_GATEWAY_DIR) not in sys.path:
    sys.path.insert(0, str(_GATEWAY_DIR))

from client import LLM  # noqa: E402  (after path manipulation)

# Singleton — all modules share one connection pool
llm = LLM()

__all__ = ["llm", "LLM"]
