"""CompletionEngine — encapsulates LLM completion, tool execution, and error tracking.

Extracted from Orchestrator to separate "LLM communication" concerns
from "orchestration" concerns.
"""

import asyncio
import json
import logging
import os
import time
from typing import Callable, Optional

from providers.base import TaskType, CompletionResult
from core.router import ProviderRouter
from core.context import ConversationContext, MAX_TOOL_RESULT_LENGTH
from tools.registry import ToolRegistry
from core.hooks import HookEvent
from core.token_tracker import TokenTracker
from memory.timeline import log_activity

logger = logging.getLogger(__name__)

TOOL_TIMEOUT = 30
MAX_SELF_CORRECTIONS = 3
MAX_TOOL_RETRIES = 2


def _is_valid_tool_args(args: dict) -> bool:
    """Return False if any string value contains corrupted Unicode (control chars, PUA, null bytes)."""

    def check_str(s: str) -> bool:
        if "\x00" in s:
            return False
        bad = sum(
            1
            for c in s
            if (
                ord(c) <= 0x1F or 0x7F <= ord(c) <= 0x9F or (0xE001 <= ord(c) <= 0xF8FF)
            )
        )
        return bad / max(len(s), 1) <= 0.2

    def check_value(v) -> bool:
        if isinstance(v, str):
            return check_str(v)
        if isinstance(v, dict):
            return all(check_value(x) for x in v.values())
        if isinstance(v, list):
            return all(check_value(x) for x in v)
        return True

    return all(check_value(v) for v in args.values())


class CompletionEngine:
    """Handles LLM completion calls, tool execution, and error tracking.

    Encapsulates:
    - Provider calling with retry/fallback
    - Tool call validation and execution
    - Error tracking and correction hints
    - Usage recording and model pricing
    """

    _FILE_TOOLS_WITH_PATH = frozenset(
        {
            "read_file",
            "edit_file",
            "create_file",
            "verify_code",
        }
    )

    def __init__(
        self,
        router: ProviderRouter,
        context: ConversationContext,
        tools: ToolRegistry,
        token_tracker: TokenTracker,
        hooks=None,
        session_manager=None,
    ):
        self.router = router
        self.context = context
        self.tools = tools
        self._tokens = token_tracker
        self.hooks = hooks
        self.session_manager = session_manager
        self._error_tracker: dict[str, int] = {}
        self._correction_count: int = 0
        self._session_id: str = "default"
        # Lazy-loaded price cache
        self._price_cache: dict[str, tuple[float, float]] | None = None
        # Callback for project detection on file tool calls
        self._on_file_tool_success: Callable[[str], None] | None = None

    def reset_for_message(self) -> None:
        """Reset per-message state (error tracker, correction count)."""
        self._error_tracker.clear()
        self._correction_count = 0

    def set_session_id(self, session_id: str) -> None:
        self._session_id = session_id

    def classify_and_set_cooldown(self, provider_name: str, error: Exception) -> None:
        """Classify error type and set appropriate cooldown."""
        error_str = str(error).lower()

        # Daily/long-term exhaustion — long cooldown
        is_daily = (
            ("duration_s" in error_str and "86400" in error_str)
            or ("would exceed" in error_str and "rate limit" in error_str)
            or ("daily" in error_str and ("limit" in error_str or "quota" in error_str))
        )
        if is_daily:
            self.router.set_cooldown(provider_name, 3600)  # 1 hour
            self.router._health[provider_name] = 0.0
            logger.warning(
                f"Provider {provider_name} daily limit exhausted, cooldown 1h"
            )
            return

        is_rate_limit = (
            "429" in error_str
            or "rate_limit" in error_str
            or type(error).__name__ in ("RateLimitError", "HTTPStatusError")
        )
        if is_rate_limit:
            is_tpm = "tokens" in error_str and (
                "per minute" in error_str or "tpm" in error_str
            )
            self.router.report_rate_limit(provider_name, is_tpm)
        else:
            logger.error(f"Provider {provider_name} failed: {error}")
            self.router.report_failure(provider_name)

    async def get_completion(
        self,
        provider,
        model,
        messages,
        tools_schema,
        task_type,
        prefer_light=False,
        max_tier: int = 3,
        cancel_check=None,
    ):
        """Single completion attempt with one fallback on provider failure.

        Returns (result, provider, model) or (None, None, None) if all fail.
        """
        needs_tools = bool(tools_schema)

        async def _do_complete(prov, mod):
            return await prov.complete(
                messages=messages,
                model=mod,
                tools=tools_schema if tools_schema else None,
            )

        async def _with_cancel(prov, mod):
            if not cancel_check:
                return await _do_complete(prov, mod)
            task = asyncio.create_task(_do_complete(prov, mod))
            try:
                while not task.done():
                    if cancel_check():
                        task.cancel()
                        try:
                            await task
                        except (asyncio.CancelledError, Exception):
                            pass
                        raise asyncio.CancelledError("User cancelled")
                    done, _ = await asyncio.wait({task}, timeout=0.5)
                    if done:
                        return task.result()
                return task.result()
            except asyncio.CancelledError:
                raise
            except Exception:
                if not task.done():
                    task.cancel()
                raise

        try:
            t0 = time.monotonic()
            result = await _with_cancel(provider, model)
            elapsed = time.monotonic() - t0
            self.router.report_success(provider.name)
            self.router.report_latency(provider.name, elapsed)
            self._tokens.record_completion(
                result.input_tokens,
                result.output_tokens,
                result.provider or provider.name,
                result.model or model,
                provider.get_model_context_window(model),
            )
            asyncio.ensure_future(self._record_usage(result))
            return result, provider, model
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self.classify_and_set_cooldown(provider.name, e)
            tried = {provider.name}

            # Try up to 3 fallback providers before giving up
            for attempt in range(3):
                route = self.router.select_provider(
                    task_type,
                    prefer_light=prefer_light if attempt == 0 else True,
                    needs_tools=needs_tools,
                    # Don't restrict tier on fallback — find anything that works
                )
                if route and route[0].name in tried:
                    # Already tried this provider, skip it
                    route = self.router.select_provider(
                        task_type,
                        prefer_light=True,
                        needs_tools=needs_tools if attempt == 0 else False,
                    )
                if not route or route[0].name in tried:
                    break
                fallback_provider, fallback_model = route
                tried.add(fallback_provider.name)
                logger.info(
                    f"Fallback attempt {attempt + 1}: {fallback_provider.name}/{fallback_model}"
                )
                asyncio.ensure_future(
                    log_activity(
                        "model_switched",
                        f"Switched to {fallback_provider.name}/{fallback_model}",
                        {
                            "from_provider": provider.name,
                            "to_provider": fallback_provider.name,
                            "to_model": fallback_model,
                        },
                    )
                )
                try:
                    t0 = time.monotonic()
                    result = await _with_cancel(fallback_provider, fallback_model)
                    elapsed = time.monotonic() - t0
                    self.router.report_success(fallback_provider.name)
                    self.router.report_latency(fallback_provider.name, elapsed)
                    self._tokens.record_completion(
                        result.input_tokens,
                        result.output_tokens,
                        result.provider or fallback_provider.name,
                        result.model or fallback_model,
                        fallback_provider.get_model_context_window(fallback_model),
                    )
                    asyncio.ensure_future(self._record_usage(result))
                    return result, fallback_provider, fallback_model
                except asyncio.CancelledError:
                    raise
                except Exception as e2:
                    logger.warning(
                        f"Fallback {fallback_provider.name}/{fallback_model} failed: {e2}"
                    )
                    self.classify_and_set_cooldown(fallback_provider.name, e2)
                    continue

            return None, None, None

    def _get_model_price(self, model: str, provider: str) -> tuple[float, float]:
        if self._price_cache is None:
            try:
                import yaml

                yaml_path = os.path.join(
                    os.path.dirname(os.path.dirname(__file__)), "data", "models.yaml"
                )
                with open(yaml_path) as f:
                    cfg = yaml.safe_load(f)
                self._price_cache = {
                    k: (
                        v.get("input_price_per_1m", 0.0),
                        v.get("output_price_per_1m", 0.0),
                    )
                    for k, v in cfg.get("model_metadata", {}).items()
                }
            except Exception as e:
                logger.warning(f"Failed to load model pricing from models.yaml: {e}")
                self._price_cache = {}
        return self._price_cache.get(model, (0.0, 0.0))

    async def _record_usage(self, result: CompletionResult) -> None:
        try:
            from memory.budget import record_usage

            price_in, price_out = self._get_model_price(
                result.model or self._tokens.last_model, result.provider or self._tokens.last_provider
            )
            cost = (result.input_tokens / 1_000_000) * price_in + (
                result.output_tokens / 1_000_000
            ) * price_out
            await record_usage(
                provider=result.provider or self._tokens.last_provider,
                model=result.model or self._tokens.last_model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=cost,
                session_id=self._session_id,
            )
        except Exception as e:
            logger.debug(f"Usage recording failed: {e}")

    async def execute_tool_calls(
        self,
        tool_calls: list,
        tool_calls_log: list[str],
        _tool_call_cache: dict[str, str] | None = None,
    ) -> list[tuple[str, str, str]]:
        """Parse, validate, and execute tool calls in parallel with timeout."""
        valid_calls: list[tuple[str, str, dict]] = []
        for tc in tool_calls:
            func_name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"]["arguments"])
            except (json.JSONDecodeError, TypeError):
                args = {}
            if not isinstance(args, dict):
                args = {}

            if not _is_valid_tool_args(args):
                logger.warning(f"Rejected corrupted tool call: {func_name}")
                self.context.add_tool_result(
                    tc["id"], "Error: corrupted arguments, please retry with valid text"
                )
                continue

            # Duplicate detection: skip if same tool+args was already called this message
            if _tool_call_cache is not None:
                cache_key = f"{func_name}:{json.dumps(args, sort_keys=True)}"
                if cache_key in _tool_call_cache:
                    cached_result = _tool_call_cache[cache_key]
                    logger.warning(f"Skipping duplicate tool call: {func_name}({args})")
                    self.context.add_tool_result(
                        tc["id"],
                        f"[Duplicate call — you already called {func_name} with these args. Use previous result.]\n{cached_result[:MAX_TOOL_RESULT_LENGTH]}",
                    )
                    continue

            valid_calls.append((tc["id"], func_name, args))

        if not valid_calls:
            return []

        async def _run_one(
            tool_id: str, func_name: str, args: dict
        ) -> tuple[str, str, dict, str]:
            logger.info(f"Tool call: {func_name}({args})")
            if self.hooks:
                pre_results = await self.hooks.fire(
                    HookEvent.PRE_TOOL_USE,
                    {
                        "tool_name": func_name,
                        "tool_args": args,
                    },
                )
                if any(r.block for r in pre_results):
                    blocked_msg = next(
                        (r.message for r in pre_results if r.block), "Blocked by hook"
                    )
                    return tool_id, func_name, args, f"Error: {blocked_msg}"
            try:
                result = await asyncio.wait_for(
                    self.tools.execute(func_name, args), timeout=TOOL_TIMEOUT
                )
            except asyncio.TimeoutError:
                logger.warning(f"Tool {func_name} timed out after {TOOL_TIMEOUT}s")
                result = f"Error: tool {func_name} timed out after {TOOL_TIMEOUT}s"
            except Exception as e:
                logger.error(f"Tool {func_name} failed: {e}")
                result = f"Error executing {func_name}: {e}"
            result = str(result)
            if self.hooks:
                post_results = await self.hooks.fire(
                    HookEvent.POST_TOOL_USE,
                    {
                        "tool_name": func_name,
                        "tool_args": args,
                        "tool_result": result,
                    },
                )
                for pr in post_results:
                    if pr.message:
                        result += f"\n[Hook: {pr.message}]"
            return tool_id, func_name, args, result

        tasks = [_run_one(tid, fn, a) for tid, fn, a in valid_calls]
        results = await asyncio.gather(*tasks)

        tool_results_out: list[tuple[str, str, str]] = []
        for tool_id, func_name, args, tool_result in results:
            self.context.add_tool_result(tool_id, tool_result)
            self.context.track_tool_call(func_name)
            tool_calls_log.append(f"{func_name}({list(args.keys())})")
            if self.session_manager:
                self.session_manager.record_tool(func_name)
            asyncio.ensure_future(
                log_activity(
                    "tool_call",
                    func_name,
                    {
                        "args": list(args.keys()),
                        "provider": self._tokens.last_provider,
                        "model": self._tokens.last_model,
                    },
                )
            )
            tool_results_out.append((tool_id, func_name, tool_result))
            # Detect working project from file tool paths (only on success)
            if func_name in self._FILE_TOOLS_WITH_PATH and not tool_result.startswith(
                "Error"
            ):
                path_arg = args.get("path") or args.get("file_path") or ""
                if path_arg and self._on_file_tool_success:
                    self._on_file_tool_success(path_arg)
            # Store in cache for duplicate detection
            if _tool_call_cache is not None:
                cache_key = f"{func_name}:{json.dumps(args, sort_keys=True)}"
                _tool_call_cache[cache_key] = tool_result

        if self.context._needs_compaction:
            await self.context.strategic_compact()

        return tool_results_out

    def check_tool_errors(self, tool_calls_log: list[str]) -> str | None:
        """Check recent tool results for errors, return correction hint if needed."""
        if self._correction_count >= MAX_SELF_CORRECTIONS:
            return None

        recent_tools = [m for m in self.context.messages[-10:] if m.role == "tool"]
        errors = []
        for m in recent_tools:
            content = m.content if isinstance(m.content, str) else str(m.content)
            if content.startswith("Error:") or content.startswith("Error executing"):
                errors.append(content)
                # Extract tool name from error message
                if content.startswith("Error executing "):
                    tn = content.split("Error executing ")[1].split(":")[0]
                    self._error_tracker[tn] = self._error_tracker.get(tn, 0) + 1
                elif content.startswith("Error: tool ") and "timed out" in content:
                    tn = content.split("Error: tool ")[1].split(" ")[0]
                    self._error_tracker[tn] = self._error_tracker.get(tn, 0) + 1

        if not errors:
            self._error_tracker.clear()
            return None

        self._correction_count += 1

        repeated_failures = [
            tn for tn, count in self._error_tracker.items() if count >= MAX_TOOL_RETRIES
        ]

        hint_parts = ["[Self-correction] Previous tool call(s) returned errors:"]
        for err in errors[:3]:
            hint_parts.append(f"- {err[:200]}")

        hint_parts.append("\nAnalyze what went wrong. Consider:")
        hint_parts.append("- Are the arguments correct? (types, paths, values)")
        hint_parts.append(
            "- Is there an alternative approach to achieve the same goal?"
        )
        hint_parts.append("- Can you use a different tool instead?")

        if repeated_failures:
            hint_parts.append(
                f"\nTools failing repeatedly: {', '.join(set(repeated_failures))}. Try a DIFFERENT approach — do NOT retry these with the same strategy."
            )

        return "\n".join(hint_parts)
