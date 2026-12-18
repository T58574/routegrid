"""Generic OpenAI-compatible provider adapter."""

import logging
import time
from dataclasses import dataclass, field
from typing import AsyncGenerator, Optional

from openai import AsyncOpenAI

from providers.base import (
    BaseProvider,
    Message,
    CompletionResult,
    TaskType,
    content_to_str,
    retry_transient,
)
from providers.quirks import Quirk

logger = logging.getLogger(__name__)


@dataclass
class OpenAIProviderConfig:
    name: str
    base_url: str
    api_key: str
    supports_streaming: bool = False
    supports_tools: bool = True
    model_chains: dict = field(default_factory=dict)  # TaskType -> list[str]
    model_chains_light: dict = field(default_factory=dict)  # TaskType -> list[str]
    extra_headers: dict = field(default_factory=dict)
    extra_body: dict = field(default_factory=dict)
    quirks: list = field(default_factory=list)  # list of Quirk instances
    limits: dict = field(default_factory=dict)


class GenericOpenAIProvider(BaseProvider):
    """Unified OpenAI-compatible provider configured from models.yaml."""

    def __init__(self, config: OpenAIProviderConfig):
        self.name = config.name
        self.supports_streaming = config.supports_streaming
        self.supports_tools = config.supports_tools
        self.limits = config.limits or {}
        self.MODEL_CHAINS = config.model_chains
        self.MODEL_CHAINS_LIGHT = config.model_chains_light
        self._extra_body = config.extra_body
        self._quirks: list[Quirk] = config.quirks

        self.client = AsyncOpenAI(
            api_key=config.api_key,
            base_url=config.base_url,
            max_retries=0,
            default_headers=config.extra_headers,
        )

    def _vision_models(self) -> set[str]:
        heavy = self.MODEL_CHAINS.get(TaskType.VISION, [])
        light = self.MODEL_CHAINS_LIGHT.get(TaskType.VISION, [])
        return set(heavy + light)

    def _build_result(self, response, model: str) -> CompletionResult:
        if not response.choices:
            raise RuntimeError(f"Empty response from {self.name} (no choices)")
        choice = response.choices[0]

        if getattr(choice, "finish_reason", None) == "error":
            error_msg = (
                (choice.message.content or "")
                if hasattr(choice, "message")
                else "Unknown error"
            )
            raise RuntimeError(f"{self.name} error: {error_msg}")

        tool_calls = []
        if choice.message.tool_calls:
            for tc in choice.message.tool_calls:
                tool_calls.append(
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                )

        return CompletionResult(
            content=choice.message.content or "",
            tool_calls=tool_calls,
            provider=self.name,
            model=model,
            input_tokens=response.usage.prompt_tokens if response.usage else 0,
            output_tokens=response.usage.completion_tokens if response.usage else 0,
        )

    def is_available(self) -> bool:
        if not self.client.api_key:
            return False
        # Daily limit exhaustion — provider is dead until cooldown expires
        if getattr(self, "_exhausted_until", 0) > time.time():
            return False
        return all(q.check_available() for q in self._quirks)

    def get_quota_percent(self) -> float:
        quotas = [q.get_quota() for q in self._quirks]
        return max(quotas) if quotas else 0.0

    def has_tpm_budget(self, estimated_tokens: int = 3000) -> bool:
        return all(q.has_tpm_budget(estimated_tokens) for q in self._quirks)

    async def complete(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
        stream: bool = False,
        _rotation_depth: int = 0,
    ) -> CompletionResult:
        vision_models = self._vision_models()
        is_vision = model in vision_models

        formatted = []
        for m in messages:
            content = m.content if is_vision else content_to_str(m.content)
            msg: dict = {"role": m.role, "content": content}
            if m.tool_call_id:
                msg["tool_call_id"] = m.tool_call_id
            if m.tool_calls:
                msg["tool_calls"] = m.tool_calls
            formatted.append(msg)

        kwargs: dict = {"model": model, "messages": formatted}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if self._extra_body:
            kwargs["extra_body"] = self._extra_body

        try:
            response = await retry_transient(
                lambda: self.client.chat.completions.create(**kwargs, timeout=45),
                max_retries=1,
            )
        except Exception as e:
            for quirk in self._quirks:
                result = await quirk.on_error(self, e, model, formatted, kwargs)
                if result is not None:
                    self.record_model_usage(
                        result.model or model,
                        result.input_tokens,
                        result.output_tokens,
                    )
                    return result

            error_str = str(e).lower()

            # Daily/long-term rate limit — provider is exhausted, no point retrying any model
            is_daily_exhausted = (
                ("duration_s" in error_str and "86400" in error_str)
                or ("would exceed" in error_str and "rate limit" in error_str)
                or (
                    "daily" in error_str
                    and ("limit" in error_str or "quota" in error_str)
                )
            )
            if is_daily_exhausted:
                self._exhausted_until = time.time() + 3600  # dead for 1 hour
                logger.warning(
                    f"{self.name}: daily limit exhausted, disabling provider for 1h"
                )
                raise

            # Message payload too large for model context — don't chain-rotate
            is_too_large = (
                "request too large" in error_str and "rate limit" not in error_str
            )
            if is_too_large:
                self._set_model_cooldown(model, 60)
                logger.warning(
                    f"{self.name}: request too large for {model}, not chain-rotating"
                )
                raise

            # Temporary rate limit (429/TPM) — try next model in chain (once)
            is_rate_limit = "429" in error_str or "rate_limit" in error_str
            if is_rate_limit and _rotation_depth < 1:
                self._set_model_cooldown(model, 60)
                next_model = self._get_next_model(model)
                if next_model:
                    logger.info(
                        f"{self.name}: model {model} rate limited, rotating to {next_model}"
                    )
                    return await self.complete(
                        messages, next_model, tools, stream, _rotation_depth + 1
                    )
            raise

        for quirk in self._quirks:
            quirk.on_response(self, response)

        result = self._build_result(response, model)
        self.record_model_usage(result.model or model, result.input_tokens, result.output_tokens)
        return result

    async def stream(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
    ) -> AsyncGenerator[str, None]:
        formatted = []
        for m in messages:
            msg: dict = {"role": m.role, "content": content_to_str(m.content)}
            if m.tool_call_id:
                msg["tool_call_id"] = m.tool_call_id
            if m.tool_calls:
                msg["tool_calls"] = m.tool_calls
            formatted.append(msg)

        kwargs: dict = {"model": model, "messages": formatted, "stream": True}
        if self._extra_body:
            kwargs["extra_body"] = self._extra_body

        response_stream = await self.client.chat.completions.create(
            **kwargs, timeout=45
        )

        try:
            async for chunk in response_stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    yield chunk.choices[0].delta.content
        except Exception as e:
            logger.error(f"{self.name} stream error: {e}")
            raise

    async def health_check(self) -> dict:
        import httpx

        start = time.time()
        try:
            # Lightweight HTTP ping — don't use SDK's models.list() which many providers
            # don't support or respond to slowly (Moonshot, OpenRouter, Cloudflare)
            url = str(self.client.base_url).rstrip("/") + "/models"
            headers = {"Authorization": f"Bearer {self.client.api_key}"}
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as http:
                resp = await http.get(url, headers=headers)
            latency = int((time.time() - start) * 1000)
            # Any HTTP response = server is reachable
            # 401/403 = auth issue, 404/405 = endpoint unsupported — all mean server is up
            if resp.status_code < 500:
                return {"ok": True, "latency_ms": latency, "error": None}
            return {
                "ok": False,
                "latency_ms": latency,
                "error": f"HTTP {resp.status_code}",
            }
        except Exception as e:
            return {
                "ok": False,
                "latency_ms": int((time.time() - start) * 1000),
                "error": str(e)[:200],
            }
