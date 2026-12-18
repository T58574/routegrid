"""Google Gemini provider adapter."""

import asyncio
import json
import logging
import re
import time
import uuid
from collections import deque
from typing import AsyncGenerator, Optional
import google.generativeai as genai
from google.generativeai.types import FunctionDeclaration, Tool
from config import settings
from providers.base import BaseProvider, Message, CompletionResult, TaskType

logger = logging.getLogger(__name__)


class GeminiProvider(BaseProvider):
    """Google Gemini provider - vision, long context, multimodal."""

    name = "gemini"
    supports_streaming = True

    def __init__(self, config: dict | None = None):
        if settings.gemini_api_key:
            # WARNING: genai.configure() sets global state — safe only with a single GeminiProvider instance
            genai.configure(api_key=settings.gemini_api_key)
        self._request_timestamps: deque[float] = deque()
        self._daily_quota_exhausted: bool = False
        self._daily_quota_exhausted_at: float = 0.0

        if config:
            self.MODEL_CHAINS = config.get("model_chains", {})
            self.MODEL_CHAINS_LIGHT = config.get("model_chains_light", {})
            self.RPM_LIMIT = config.get("limits", {}).get("rpm", 15)
            self.limits = config.get("limits", {}) or {}
        else:
            self.MODEL_CHAINS = {
                TaskType.CHAT: ["gemini-2.0-flash"],
                TaskType.VISION: ["gemini-2.0-flash"],
                TaskType.REASONING: ["gemini-2.0-flash"],
                TaskType.CODING: ["gemini-2.0-flash"],
            }
            self.MODEL_CHAINS_LIGHT = {
                TaskType.CHAT: ["gemini-2.0-flash-lite", "gemini-2.0-flash"],
                TaskType.VISION: ["gemini-2.0-flash"],
                TaskType.REASONING: ["gemini-2.0-flash"],
                TaskType.CODING: ["gemini-2.0-flash-lite", "gemini-2.0-flash"],
            }
            self.RPM_LIMIT = 15
            self.limits = {"rpm": self.RPM_LIMIT}

    def _clean_old_timestamps(self) -> None:
        cutoff = time.time() - 60
        while self._request_timestamps and self._request_timestamps[0] < cutoff:
            self._request_timestamps.popleft()

    def _reset_daily_quota_if_needed(self) -> None:
        if self._daily_quota_exhausted and time.time() - self._daily_quota_exhausted_at >= 86400:
            self._daily_quota_exhausted = False
            self._daily_quota_exhausted_at = 0.0
            logger.info("Gemini daily quota reset after 24h")

    def is_available(self) -> bool:
        if not settings.gemini_api_key:
            return False
        self._reset_daily_quota_if_needed()
        if self._daily_quota_exhausted:
            return False
        self._clean_old_timestamps()
        return len(self._request_timestamps) < self.RPM_LIMIT

    @staticmethod
    def _parse_retry_delay(error_msg: str) -> Optional[float]:
        """Parse retry_delay seconds from Gemini 429 error message.

        Example: 'retry_delay { seconds: 23 }' -> 23.0
        """
        match = re.search(r"retry_delay\s*\{[^}]*seconds:\s*(\d+)", error_msg)
        if match:
            return float(match.group(1))
        # Fallback: 'Retry after N seconds' style
        match = re.search(r"retry after\s+(\d+)\s+second", error_msg, re.IGNORECASE)
        if match:
            return float(match.group(1))
        return None

    def _is_daily_quota_error(self, error_msg: str) -> bool:
        """Detect daily free tier quota exhaustion from error message."""
        msg_lower = error_msg.lower()
        has_free_tier = "free_tier" in msg_lower or "freetier" in msg_lower or "free tier" in msg_lower
        return has_free_tier and ("limit" in msg_lower or "quota" in msg_lower)

    def get_quota_percent(self) -> float:
        self._clean_old_timestamps()
        return len(self._request_timestamps) / self.RPM_LIMIT

    def _convert_tools_to_gemini(self, tools: list) -> list[Tool]:
        """Convert OpenAI-style tool definitions to Gemini FunctionDeclaration format."""
        declarations = []
        for tool_def in tools:
            if tool_def.get("type") != "function":
                continue
            func = tool_def["function"]
            params = func.get("parameters", {})
            declarations.append(FunctionDeclaration(
                name=func["name"],
                description=func.get("description", ""),
                parameters=params if params else None,
            ))
        if not declarations:
            return []
        return [Tool(function_declarations=declarations)]

    def _build_contents(self, messages: list[Message]) -> tuple[Optional[str], list, str]:
        """Convert Message objects to Gemini format.

        Returns (system_instruction, history, last_user_content).
        """
        system_text = None
        non_system: list[tuple[str, list]] = []

        for msg in messages:
            if msg.role == "system":
                system_text = msg.content if isinstance(msg.content, str) else str(msg.content)
                continue

            role = "user" if msg.role in ("user", "tool") else "model"

            # Build parts - handle multimodal content
            if isinstance(msg.content, list):
                parts = []
                for part in msg.content:
                    if isinstance(part, dict):
                        if part.get("type") == "text":
                            parts.append(part["text"])
                        elif part.get("type") == "image_url":
                            url = part["image_url"]["url"]
                            if url.startswith("data:"):
                                # Inline base64 image
                                import base64
                                header, b64data = url.split(",", 1)
                                mime = header.split(":")[1].split(";")[0]
                                parts.append({"mime_type": mime, "data": base64.b64decode(b64data)})
                            else:
                                parts.append(url)
                    else:
                        parts.append(str(part))
            else:
                parts = [msg.content if isinstance(msg.content, str) else str(msg.content)]

            non_system.append((role, parts))

        history = [{"role": role, "parts": parts} for role, parts in non_system[:-1]] if len(non_system) > 1 else []
        last_content = non_system[-1][1] if non_system else ""

        return system_text, history, last_content

    async def complete(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
        stream: bool = False,
    ) -> CompletionResult:
        system_text, history, last_content = self._build_contents(messages)

        model_kwargs = {}
        if system_text:
            model_kwargs["system_instruction"] = system_text

        gemini_tools = None
        if tools:
            gemini_tools = self._convert_tools_to_gemini(tools)
            if gemini_tools:
                model_kwargs["tools"] = gemini_tools

        gen_model = genai.GenerativeModel(model, **model_kwargs)
        chat = gen_model.start_chat(history=history)

        try:
            response = await asyncio.wait_for(chat.send_message_async(last_content), timeout=45)
        except asyncio.TimeoutError:
            raise RuntimeError("Gemini request timed out after 45s")
        except Exception as e:
            error_str = str(e)
            if "429" in error_str or "quota" in error_str.lower() or "rate" in error_str.lower():
                if self._is_daily_quota_error(error_str):
                    self._daily_quota_exhausted = True
                    self._daily_quota_exhausted_at = time.time()
                    logger.warning("Gemini daily free tier quota exhausted — marking unavailable for 24h")
                    raise
                retry_secs = self._parse_retry_delay(error_str)
                if retry_secs is not None and retry_secs <= 5:
                    logger.info(f"Gemini RPM limit, waiting {retry_secs:.0f}s and retrying")
                    await asyncio.sleep(retry_secs + 0.5)
                    try:
                        response = await asyncio.wait_for(chat.send_message_async(last_content), timeout=45)
                    except asyncio.TimeoutError:
                        raise RuntimeError("Gemini retry timed out after 45s")
                    except Exception:
                        logger.warning("Gemini retry also failed, propagating to router")
                        raise
                else:
                    # Long rate limit — try next model in chain
                    self._set_model_cooldown(model, 60)
                    next_model = self._get_next_model(model)
                    if next_model:
                        logger.info(f"Gemini model {model} rate limited, rotating to {next_model}")
                        return await self.complete(messages, next_model, tools, stream)
                    raise
            else:
                raise
        self._request_timestamps.append(time.time())

        # Parse tool calls from response
        tool_calls = []
        if response.candidates and response.candidates[0].content.parts:
            for part in response.candidates[0].content.parts:
                if hasattr(part, "function_call") and part.function_call.name:
                    fc = part.function_call
                    tool_calls.append({
                        "id": f"call_{fc.name}_{uuid.uuid4().hex[:8]}",
                        "type": "function",
                        "function": {
                            "name": fc.name,
                            "arguments": json.dumps(dict(fc.args)) if fc.args else "{}",
                        },
                    })

        content = ""
        try:
            if response.text:
                content = response.text
        except (ValueError, AttributeError):
            # response.text raises ValueError when response contains function_call instead of text
            pass

        input_tokens = self._estimate_tokens_from_messages(messages)
        output_tokens = self._estimate_tokens_from_text(content)
        self.record_model_usage(model, input_tokens, output_tokens)

        return CompletionResult(
            content=content,
            tool_calls=tool_calls,
            provider=self.name,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
        )

    async def health_check(self) -> dict:
        start = time.time()
        try:
            await asyncio.wait_for(
                asyncio.to_thread(lambda: list(genai.list_models())),
                timeout=10,
            )
            return {"ok": True, "latency_ms": int((time.time() - start) * 1000), "error": None}
        except Exception as e:
            return {"ok": False, "latency_ms": int((time.time() - start) * 1000), "error": str(e)[:200]}

    async def stream(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
    ) -> AsyncGenerator[str, None]:
        """Stream text chunks from Gemini using async streaming."""
        system_text, history, last_content = self._build_contents(messages)

        model_kwargs = {}
        if system_text:
            model_kwargs["system_instruction"] = system_text

        gen_model = genai.GenerativeModel(model, **model_kwargs)
        chat = gen_model.start_chat(history=history)

        response = await chat.send_message_async(last_content, stream=True)
        self._request_timestamps.append(time.time())

        async for chunk in response:
            try:
                if chunk.text:
                    yield chunk.text
            except (ValueError, AttributeError):
                # chunk.text raises ValueError when chunk contains function_call instead of text
                continue
