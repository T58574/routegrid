import asyncio
import logging
import sys
import io
from contextlib import redirect_stdout, redirect_stderr

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30


async def execute_python(code: str) -> str:
    """Execute Python code in a sandboxed environment and return output."""

    def _run() -> str:
        stdout_buf = io.StringIO()
        stderr_buf = io.StringIO()
        # Restricted globals: no file/network access
        safe_globals = {
            "__builtins__": {
                "print": print,
                "len": len,
                "range": range,
                "int": int,
                "float": float,
                "str": str,
                "list": list,
                "dict": dict,
                "tuple": tuple,
                "set": set,
                "bool": bool,
                "enumerate": enumerate,
                "zip": zip,
                "map": map,
                "filter": filter,
                "sorted": sorted,
                "sum": sum,
                "min": min,
                "max": max,
                "abs": abs,
                "round": round,
                "isinstance": isinstance,
                "Exception": Exception,
                "ValueError": ValueError,
                "TypeError": TypeError,
                "True": True,
                "False": False,
                "None": None,
            }
        }
        try:
            with redirect_stdout(stdout_buf), redirect_stderr(stderr_buf):
                exec(code, safe_globals)
        except Exception as e:
            stderr_buf.write(f"\n{type(e).__name__}: {e}")

        output = stdout_buf.getvalue()
        errors = stderr_buf.getvalue()
        result = ""
        if output:
            result += output
        if errors:
            result += f"\nSTDERR:\n{errors}"
        return result.strip() or "(no output)"

    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(_run),
            timeout=TIMEOUT_SECONDS,
        )
        return result
    except asyncio.TimeoutError:
        return f"Execution timed out after {TIMEOUT_SECONDS}s"


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "execute_python",
            "description": "Execute Python code and return the output. Has access to basic builtins only (no file/network access). Use print() to see results.",
            "parameters": {
                "type": "object",
                "properties": {
                    "code": {"type": "string", "description": "Python code to execute"},
                },
                "required": ["code"],
            },
            "func": execute_python,
        },
    ]
