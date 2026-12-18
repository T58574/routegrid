"""CompletionEngine — encapsulates LLM completion, tool execution, and error tracking.

Extracted from Orchestrator to separate "LLM communication" concerns
from "orchestration" concerns.
"""

import asyncio
import hashlib
import json
import logging
import os
import time
import uuid
from typing import Callable

from providers.base import CompletionResult
from core.router import ProviderRouter
from core.context import ConversationContext, MAX_TOOL_RESULT_LENGTH
from tools.registry import ToolRegistry
from core.hooks import HookEvent
from core.token_tracker import TokenTracker
from memory.timeline import log_activity
from utils.async_utils import safe_bg

logger = logging.getLogger(__name__)

TOOL_TIMEOUT = 30
MAX_SELF_CORRECTIONS = 3
MAX_TOOL_RETRIES = 2

# Module-level price cache — loaded once from models.yaml, shared across all instances
_module_price_cache: dict[str, tuple[float, float]] | None = None


def _normalize_for_hash(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        return [_normalize_for_hash(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _normalize_for_hash(value[key]) for key in sorted(value)}
    if hasattr(value, "role") and hasattr(value, "content"):
        return {
            "role": getattr(value, "role", ""),
            "content": _normalize_for_hash(getattr(value, "content", "")),
            "tool_calls": _normalize_for_hash(getattr(value, "tool_calls", [])),
            "tool_call_id": getattr(value, "tool_call_id", ""),
        }
    return str(value)


def _hash_payload(value) -> str:
    payload = json.dumps(
        _normalize_for_hash(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _format_error(exc: Exception | str | None) -> str:
    if exc is None:
        return ""
    if isinstance(exc, Exception):
        message = str(exc).strip()
        kind = type(exc).__name__
        return f"{kind}: {message}" if message else kind
    return str(exc).strip()


def _load_price_cache() -> dict[str, tuple[float, float]]:
    """Load model pricing from models.yaml (optional, cached at module level)."""
    global _module_price_cache
    if _module_price_cache is not None:
        return _module_price_cache
    try:
        import yaml

        yaml_path = os.path.join(
            os.path.dirname(os.path.dirname(__file__)), "data", "models.yaml"
        )
        with open(yaml_path) as f:
            cfg = yaml.safe_load(f)
        pricing = cfg.get("model_pricing", {}) or {}
        if not pricing:
            # Backward compatibility with legacy model_metadata pricing.
            pricing = cfg.get("model_metadata", {}) or {}
        _module_price_cache = {}
        for k, v in pricing.items():
            if not isinstance(v, dict):
                continue
            _module_price_cache[k] = (
                float(v.get("input_price_per_1m", 0.0) or 0.0),
                float(v.get("output_price_per_1m", 0.0) or 0.0),
            )
    except Exception as e:
        logger.warning("Failed to load model pricing: %s", e)
        _module_price_cache = {}
    return _module_price_cache


def calculate_cost(
    model: str, provider: str, input_tokens: int, output_tokens: int
) -> float:
    """Calculate USD cost for a completion. Single source of truth for pricing."""
    cache = _load_price_cache()
    price_in, price_out = cache.get(model, (0.0, 0.0))
    return (input_tokens / 1_000_000) * price_in + (
        output_tokens / 1_000_000
    ) * price_out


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
        # Price cache now at module level (see _load_price_cache)
        # Callback for project detection on file tool calls
        self._on_file_tool_success: Callable[[str], None] | None = None

    def reset_for_message(self) -> None:
        """Reset per-message state (error tracker, correction count)."""
        self._error_tracker.clear()
        self._correction_count = 0

    def set_session_id(self, session_id: str) -> None:
        self._session_id = session_id

    @staticmethod
    def _resolve_session_id(session_id: str | None, fallback: str) -> str:
        value = str(session_id or fallback or "default").strip()
        return value or "default"

    async def _log_llm_call(
        self,
        *,
        provider: str,
        model: str,
        session_id: str,
        run_id: str,
        request_id: str,
        purpose: str,
        status: str,
        latency_ms: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
        error: str = "",
    ) -> None:
        cost = 0.0
        if provider and model and (input_tokens or output_tokens):
            cost = calculate_cost(model, provider, input_tokens, output_tokens)
        metadata = {
            "provider": provider,
            "model": model,
            "session_id": session_id,
            "run_id": run_id,
            "request_id": request_id,
            "purpose": purpose,
            "status": status,
            "latency_ms": round(latency_ms, 2),
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }
        if error:
            metadata["error"] = error[:500]
        await log_activity(
            "llm_call",
            purpose,
            metadata,
            tokens_used=input_tokens + output_tokens,
            cost_usd=cost,
        )

    async def complete(
        self,
        messages,
        task_type,
        *,
        tools_schema=None,
        provider=None,
        model=None,
        prefer_light: bool = False,
        max_tier: int = 3,
        cancel_check=None,
        session_id: str | None = None,
        request_id: str | None = None,
        purpose: str = "chat",
        run_id: str | None = None,
    ):
        """Unified LLM gateway entrypoint with call-scoped metadata."""
        tools_schema = tools_schema or []
        call_session_id = self._resolve_session_id(session_id, self._session_id)
        call_request_id = str(request_id or uuid.uuid4().hex)
        call_run_id = str(run_id or "").strip()

        if provider is None or model is None:
            route = self.router.select_provider(
                task_type,
                prefer_light=prefer_light,
                needs_tools=bool(tools_schema),
                max_tier=max_tier,
            )
            if not route:
                if self.hooks:
                    no_provider_prompt_hash = _hash_payload(
                        {"messages": messages, "tools": tools_schema or []}
                    )
                    safe_bg(
                        self.hooks.fire(
                            HookEvent.POST_LLM_CALL,
                            {
                                "backend": "",
                                "provider": "",
                                "model": "",
                                "session_id": call_session_id,
                                "run_id": call_run_id,
                                "request_id": call_request_id,
                                "purpose": purpose,
                                "status": "no_provider",
                                "input_tokens": 0,
                                "output_tokens": 0,
                                "latency_ms": 0.0,
                                "cost_usd": 0.0,
                                "has_tool_calls": False,
                                "error": "No provider available",
                                "prompt_hash": no_provider_prompt_hash,
                                "response_hash": "",
                            },
                        ),
                        "post_llm_hook_no_provider",
                    )
                safe_bg(
                    self._log_llm_call(
                        provider="",
                        model="",
                        session_id=call_session_id,
                        run_id=call_run_id,
                        request_id=call_request_id,
                        purpose=purpose,
                        status="no_provider",
                        latency_ms=0.0,
                        error="No provider available",
                    ),
                    "log_llm_call_no_provider",
                )
                return None, None, None
            provider, model = route

        return await self.get_completion(
            provider,
            model,
            messages,
            tools_schema,
            task_type,
            prefer_light=prefer_light,
            max_tier=max_tier,
            cancel_check=cancel_check,
            session_id=call_session_id,
            request_id=call_request_id,
            purpose=purpose,
            run_id=call_run_id,
        )

    # Exception class names that signal rate limiting
    _RATE_LIMIT_EXCEPTIONS = frozenset({"RateLimitError", "HTTPStatusError"})

    # Keyword pairs: ALL keywords in a tuple must appear for daily-limit classification
    _DAILY_LIMIT_SIGNALS = (
        ("duration_s", "86400"),
        ("would exceed", "rate limit"),
        ("daily", "limit"),
        ("daily", "quota"),
    )

    def classify_and_set_cooldown(self, provider_name: str, error: Exception) -> None:
        """Classify error type and set appropriate cooldown.

        Categories:
          1. Daily/quota exhaustion → 1h cooldown, health=0
          2. Rate limit (RPM/TPM)   → exponential backoff via router
          3. Other errors            → failure report via router
        """
        error_str = str(error).lower()
        error_type = type(error).__name__

        # 1. Daily/long-term exhaustion — long cooldown
        is_daily = any(
            all(kw in error_str for kw in pair) for pair in self._DAILY_LIMIT_SIGNALS
        )
        if is_daily:
            self.router.set_cooldown(provider_name, 3600)  # 1 hour
            self.router._health[provider_name] = 0.0
            logger.warning(
                f"Provider {provider_name} daily limit exhausted, cooldown 1h"
            )
            return

        # 2. Rate limit (429 / RateLimitError)
        is_rate_limit = (
            "429" in error_str
            or "rate_limit" in error_str
            or error_type in self._RATE_LIMIT_EXCEPTIONS
        )
        if is_rate_limit:
            is_tpm = "tokens" in error_str and (
                "per minute" in error_str or "tpm" in error_str
            )
            self.router.report_rate_limit(provider_name, is_tpm)
        else:
            # 3. Generic provider failure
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
        session_id: str | None = None,
        request_id: str | None = None,
        purpose: str = "chat",
        run_id: str | None = None,
    ):
        """Single completion attempt with one fallback on provider failure.

        Returns (result, provider, model) or (None, None, None) if all fail.
        """
        needs_tools = bool(tools_schema)
        call_session_id = self._resolve_session_id(session_id, self._session_id)
        call_request_id = str(request_id or uuid.uuid4().hex)
        call_run_id = str(run_id or "").strip()
        prompt_hash = _hash_payload({"messages": messages, "tools": tools_schema or []})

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

        def _record_success(prov, mod, result, elapsed):
            """Common success path: report health, track tokens, record usage."""
            resolved_provider = result.provider or prov.name
            resolved_model = result.model or mod
            response_hash = _hash_payload(
                {"content": result.content, "tool_calls": result.tool_calls}
            )
            self.router.report_success(prov.name)
            self.router.report_latency(prov.name, elapsed)
            self._tokens.record_completion(
                result.input_tokens,
                result.output_tokens,
                resolved_provider,
                resolved_model,
                prov.get_model_context_window(mod),
            )
            safe_bg(
                self._record_usage(result, session_id=call_session_id),
                "record_usage",
            )
            safe_bg(
                self._log_llm_call(
                    provider=resolved_provider,
                    model=resolved_model,
                    session_id=call_session_id,
                    run_id=call_run_id,
                    request_id=call_request_id,
                    purpose=purpose,
                    status="success",
                    latency_ms=elapsed * 1000,
                    input_tokens=result.input_tokens,
                    output_tokens=result.output_tokens,
                ),
                "log_llm_call_success",
            )
            return response_hash

        async def _fire_post_llm(context: dict):
            """Fire POST_LLM_CALL hook with full context."""
            if not self.hooks:
                return
            await self.hooks.fire(HookEvent.POST_LLM_CALL, context)

        def _build_llm_context(
            *,
            backend: str,
            provider_name: str,
            model_name: str,
            status: str,
            latency_ms: float,
            input_tokens: int = 0,
            output_tokens: int = 0,
            has_tool_calls: bool = False,
            error: str = "",
            response_hash: str = "",
        ) -> dict:
            return {
                "backend": backend,
                "provider": provider_name,
                "model": model_name,
                "session_id": call_session_id,
                "run_id": call_run_id,
                "request_id": call_request_id,
                "purpose": purpose,
                "status": status,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "latency_ms": latency_ms,
                "cost_usd": calculate_cost(
                    model_name,
                    provider_name,
                    input_tokens,
                    output_tokens,
                ),
                "has_tool_calls": has_tool_calls,
                "error": error[:500] if error else "",
                "prompt_hash": prompt_hash,
                "response_hash": response_hash,
            }

        # --- PRE_LLM_CALL hook ---
        if self.hooks:
            estimated_chars = (
                sum(
                    len(m.content) if isinstance(m.content, str) else 100
                    for m in messages
                )
                if hasattr(messages, "__iter__")
                else 0
            )
            pre_results = await self.hooks.fire(
                HookEvent.PRE_LLM_CALL,
                {
                    "backend": provider.name,
                    "provider": provider.name,
                    "model": model,
                    "session_id": call_session_id,
                    "run_id": call_run_id,
                    "request_id": call_request_id,
                    "purpose": purpose,
                    "message_count": len(messages)
                    if hasattr(messages, "__len__")
                    else 0,
                    "estimated_chars": estimated_chars,
                    "has_tools": needs_tools,
                    "prompt_hash": prompt_hash,
                },
            )
            if any(r.block for r in pre_results):
                logger.warning("LLM call blocked by hook")
                blocked_error = "Blocked by PRE_LLM_CALL hook"
                safe_bg(
                    self._log_llm_call(
                        provider=provider.name,
                        model=model,
                        session_id=call_session_id,
                        run_id=call_run_id,
                        request_id=call_request_id,
                        purpose=purpose,
                        status="blocked",
                        latency_ms=0.0,
                        error=blocked_error,
                    ),
                    "log_llm_call_blocked",
                )
                safe_bg(
                    _fire_post_llm(
                        _build_llm_context(
                            backend=provider.name,
                            provider_name=provider.name,
                            model_name=model,
                            status="blocked",
                            latency_ms=0.0,
                            error=blocked_error,
                        )
                    ),
                    "post_llm_hook_blocked",
                )
                return None, None, None

        t0: float | None = None
        try:
            t0 = time.monotonic()
            result = await _with_cancel(provider, model)
            elapsed = time.monotonic() - t0
            response_hash = _record_success(provider, model, result, elapsed)
            safe_bg(
                _fire_post_llm(
                    _build_llm_context(
                        backend=provider.name,
                        provider_name=result.provider or provider.name,
                        model_name=result.model or model,
                        status="success",
                        latency_ms=elapsed * 1000,
                        input_tokens=result.input_tokens,
                        output_tokens=result.output_tokens,
                        has_tool_calls=bool(result.tool_calls),
                        response_hash=response_hash,
                    )
                ),
                "post_llm_hook",
            )
            return result, provider, model
        except asyncio.CancelledError:
            raise
        except Exception as e:
            elapsed_ms = (time.monotonic() - t0) * 1000 if t0 is not None else 0.0
            error_text = _format_error(e)
            # --- ON_ERROR hook ---
            if self.hooks:
                safe_bg(
                    self.hooks.fire(
                        HookEvent.ON_ERROR,
                        {
                            "source": "llm_call",
                            "error": str(e),
                            "provider": provider.name,
                            "model": model,
                            "session_id": call_session_id,
                            "run_id": call_run_id,
                            "request_id": call_request_id,
                            "purpose": purpose,
                            "status": "error",
                        },
                    ),
                    "on_error_hook",
                )
            safe_bg(
                self._log_llm_call(
                    provider=provider.name,
                    model=model,
                    session_id=call_session_id,
                    run_id=call_run_id,
                    request_id=call_request_id,
                    purpose=purpose,
                    status="error",
                    latency_ms=elapsed_ms,
                    error=error_text,
                ),
                "log_llm_call_error",
            )
            safe_bg(
                _fire_post_llm(
                    _build_llm_context(
                        backend=provider.name,
                        provider_name=provider.name,
                        model_name=model,
                        status="error",
                        latency_ms=elapsed_ms,
                        error=error_text,
                    )
                ),
                "post_llm_hook_error",
            )
            self.classify_and_set_cooldown(provider.name, e)
            tried = {provider.name}

            # Try up to 3 fallback providers before giving up
            for attempt in range(3):
                route = self.router.select_provider(
                    task_type,
                    prefer_light=prefer_light if attempt == 0 else True,
                    needs_tools=needs_tools,
                )
                if route and route[0].name in tried:
                    route = self.router.select_provider(
                        task_type,
                        prefer_light=True,
                        needs_tools=needs_tools if attempt == 0 else False,
                    )
                if not route or route[0].name in tried:
                    break
                fb_prov, fb_model = route
                tried.add(fb_prov.name)
                logger.info(
                    f"Fallback attempt {attempt + 1}: {fb_prov.name}/{fb_model}"
                )
                # --- ON_PROVIDER_SWITCH hook ---
                if self.hooks:
                    safe_bg(
                        self.hooks.fire(
                            HookEvent.ON_PROVIDER_SWITCH,
                            {
                                "from_provider": provider.name,
                                "to_provider": fb_prov.name,
                                "to_model": fb_model,
                                "reason": str(e)[:100],
                                "attempt": attempt + 1,
                            },
                        ),
                        "provider_switch_hook",
                    )
                safe_bg(
                    log_activity(
                        "model_switched",
                        f"Switched to {fb_prov.name}/{fb_model}",
                        {
                            "from_provider": provider.name,
                            "to_provider": fb_prov.name,
                            "to_model": fb_model,
                        },
                    ),
                    "log_model_switch",
                )
                try:
                    fb_t0: float | None = time.monotonic()
                    result = await _with_cancel(fb_prov, fb_model)
                    elapsed = time.monotonic() - fb_t0
                    response_hash = _record_success(fb_prov, fb_model, result, elapsed)
                    safe_bg(
                        _fire_post_llm(
                            _build_llm_context(
                                backend=fb_prov.name,
                                provider_name=result.provider or fb_prov.name,
                                model_name=result.model or fb_model,
                                status="success",
                                latency_ms=elapsed * 1000,
                                input_tokens=result.input_tokens,
                                output_tokens=result.output_tokens,
                                has_tool_calls=bool(result.tool_calls),
                                response_hash=response_hash,
                            )
                        ),
                        "post_llm_hook_fb",
                    )
                    return result, fb_prov, fb_model
                except asyncio.CancelledError:
                    raise
                except Exception as e2:
                    fb_elapsed_ms = (
                        (time.monotonic() - fb_t0) * 1000 if fb_t0 is not None else 0.0
                    )
                    fb_error_text = _format_error(e2)
                    logger.warning(f"Fallback {fb_prov.name}/{fb_model} failed: {e2}")
                    if self.hooks:
                        safe_bg(
                            self.hooks.fire(
                                HookEvent.ON_ERROR,
                                {
                                    "source": "llm_fallback",
                                    "error": str(e2),
                                    "provider": fb_prov.name,
                                    "model": fb_model,
                                    "session_id": call_session_id,
                                    "run_id": call_run_id,
                                    "request_id": call_request_id,
                                    "purpose": purpose,
                                    "status": "error",
                                },
                            ),
                            "on_error_hook_fb",
                        )
                    safe_bg(
                        self._log_llm_call(
                            provider=fb_prov.name,
                            model=fb_model,
                            session_id=call_session_id,
                            run_id=call_run_id,
                            request_id=call_request_id,
                            purpose=purpose,
                            status="error",
                            latency_ms=fb_elapsed_ms,
                            error=fb_error_text,
                        ),
                        "log_llm_call_error_fb",
                    )
                    safe_bg(
                        _fire_post_llm(
                            _build_llm_context(
                                backend=fb_prov.name,
                                provider_name=fb_prov.name,
                                model_name=fb_model,
                                status="error",
                                latency_ms=fb_elapsed_ms,
                                error=fb_error_text,
                            )
                        ),
                        "post_llm_hook_error_fb",
                    )
                    self.classify_and_set_cooldown(fb_prov.name, e2)
                    continue

            return None, None, None

    def _get_model_price(self, model: str, provider: str) -> tuple[float, float]:
        """Deprecated: use module-level calculate_cost() instead."""
        cache = _load_price_cache()
        return cache.get(model, (0.0, 0.0))

    async def _record_usage(
        self, result: CompletionResult, session_id: str | None = None
    ) -> None:
        try:
            from memory.budget import record_usage

            call_session_id = self._resolve_session_id(session_id, self._session_id)
            cost = calculate_cost(
                result.model or self._tokens.last_model,
                result.provider or self._tokens.last_provider,
                result.input_tokens,
                result.output_tokens,
            )
            await record_usage(
                provider=result.provider or self._tokens.last_provider,
                model=result.model or self._tokens.last_model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=cost,
                session_id=call_session_id,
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
            safe_bg(
                log_activity(
                    "tool_call",
                    func_name,
                    {
                        "args": list(args.keys()),
                        "provider": self._tokens.last_provider,
                        "model": self._tokens.last_model,
                    },
                ),
                "log_tool_call",
            )
            tool_results_out.append((tool_id, func_name, tool_result))
            # Detect working project from file tool paths (only on success)
            if func_name in self._FILE_TOOLS_WITH_PATH and not tool_result.startswith(
                "Error"
            ):
                path_arg = args.get("path") or args.get("file_path") or ""
                if path_arg and self._on_file_tool_success:
                    self._on_file_tool_success(path_arg)
            # Store in cache for duplicate detection (only cache successful results)
            if _tool_call_cache is not None and not tool_result.startswith("Error"):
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
