"""Anthropic Claude native provider adapter."""

import asyncio
import json
import logging
import time
from typing import AsyncGenerator, Optional

import anthropic

from providers.base import BaseProvider, Message, CompletionResult, TaskType, content_to_str

logger = logging.getLogger(__name__)

DEFAULT_MAX_TOKENS = 16384


class AnthropicProvider(BaseProvider):
    """Anthropic Claude provider — native Messages API, streaming, tools, vision.

    Works with both API keys (sk-ant-api03-...) and subscription
    setup-tokens (sk-ant-oat01-...) from Claude Max/Pro.
    """

    name = "anthropic"
    supports_streaming = True
    supports_tools = True

    def __init__(self, config: dict):
        self.name = config.get("name", "anthropic")
        self.supports_streaming = config.get("supports_streaming", True)
        self.supports_tools = config.get("supports_tools", True)
        self.limits = config.get("limits", {}) or {}
        self.MODEL_CHAINS = config.get("model_chains", {})
        self.MODEL_CHAINS_LIGHT = config.get("model_chains_light", {})
        self._max_tokens = config.get("max_tokens", DEFAULT_MAX_TOKENS)

        api_key = config.get("api_key", "")
        self.client = anthropic.AsyncAnthropic(
            api_key=api_key,
            max_retries=0,
        )

    def is_available(self) -> bool:
        return bool(self.client.api_key)

    @staticmethod
    def _convert_tools(tools: list[dict]) -> list[dict]:
        """Convert OpenAI-style tool definitions to Anthropic format."""
        result = []
        for tool in tools:
            if tool.get("type") != "function":
                continue
            func = tool["function"]
            result.append({
                "name": func["name"],
                "description": func.get("description", ""),
                "input_schema": func.get("parameters", {"type": "object", "properties": {}}),
            })
        return result

    @staticmethod
    def _convert_messages(messages: list[Message]) -> tuple[str, list[dict]]:
        """Convert NEXUS internal messages to Anthropic Messages API format.

        Returns (system_text, messages_list).
        - System messages extracted into system param
        - Assistant tool_calls → tool_use content blocks
        - Tool results → user message with tool_result blocks
        - Consecutive same-role messages merged (Anthropic requires alternating roles)
        - Multimodal content (images) converted to Anthropic image blocks
        """
        system_parts: list[str] = []
        anthropic_msgs: list[dict] = []

        for msg in messages:
            # --- system ---
            if msg.role == "system":
                text = content_to_str(msg.content) if isinstance(msg.content, list) else msg.content
                if text:
                    system_parts.append(text)
                continue

            # --- assistant ---
            if msg.role == "assistant":
                blocks: list[dict] = []
                text = content_to_str(msg.content) if isinstance(msg.content, list) else msg.content
                if text:
                    blocks.append({"type": "text", "text": text})

                for tc in (msg.tool_calls or []):
                    func = tc.get("function", {})
                    try:
                        input_data = json.loads(func.get("arguments", "{}"))
                    except (json.JSONDecodeError, TypeError):
                        input_data = {}
                    blocks.append({
                        "type": "tool_use",
                        "id": tc.get("id", f"toolu_{id(tc):012x}"),
                        "name": func.get("name", "unknown"),
                        "input": input_data if isinstance(input_data, dict) else {},
                    })

                if not blocks:
                    blocks.append({"type": "text", "text": ""})

                anthropic_msgs.append({"role": "assistant", "content": blocks})
                continue

            # --- tool result ---
            if msg.role == "tool":
                tool_result_block = {
                    "type": "tool_result",
                    "tool_use_id": msg.tool_call_id or "unknown",
                    "content": content_to_str(msg.content) if isinstance(msg.content, list) else (msg.content or ""),
                }
                # Merge consecutive tool results into one user message
                if anthropic_msgs and anthropic_msgs[-1]["role"] == "user" and isinstance(anthropic_msgs[-1]["content"], list):
                    anthropic_msgs[-1]["content"].append(tool_result_block)
                else:
                    anthropic_msgs.append({"role": "user", "content": [tool_result_block]})
                continue

            # --- user ---
            if msg.role == "user":
                if isinstance(msg.content, list):
                    blocks = []
                    for part in msg.content:
                        if isinstance(part, dict):
                            if part.get("type") == "text":
                                blocks.append({"type": "text", "text": part["text"]})
                            elif part.get("type") == "image_url":
                                url = part["image_url"]["url"]
                                if url.startswith("data:"):
                                    header, data = url.split(",", 1)
                                    media_type = header.split(":")[1].split(";")[0]
                                    blocks.append({
                                        "type": "image",
                                        "source": {
                                            "type": "base64",
                                            "media_type": media_type,
                                            "data": data,
                                        },
                                    })
                        elif isinstance(part, str):
                            blocks.append({"type": "text", "text": part})
                    content = blocks or [{"type": "text", "text": ""}]
                else:
                    content = msg.content or ""

                # Merge consecutive user messages
                if anthropic_msgs and anthropic_msgs[-1]["role"] == "user":
                    prev = anthropic_msgs[-1]
                    if isinstance(prev["content"], str) and isinstance(content, str):
                        prev["content"] += "\n" + content
                    else:
                        # Convert to list format and merge
                        if isinstance(prev["content"], str):
                            prev["content"] = [{"type": "text", "text": prev["content"]}]
                        if isinstance(content, str):
                            prev["content"].append({"type": "text", "text": content})
                        elif isinstance(content, list):
                            prev["content"].extend(content)
                else:
                    anthropic_msgs.append({"role": "user", "content": content})

        # Anthropic requires first message to be user
        if anthropic_msgs and anthropic_msgs[0]["role"] != "user":
            anthropic_msgs.insert(0, {"role": "user", "content": "Hello"})

        # Anthropic requires non-empty messages
        if not anthropic_msgs:
            anthropic_msgs.append({"role": "user", "content": "Hello"})

        return "\n\n".join(system_parts), anthropic_msgs

    async def complete(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
        stream: bool = False,
    ) -> CompletionResult:
        system_text, anthropic_msgs = self._convert_messages(messages)

        kwargs: dict = {
            "model": model,
            "max_tokens": self._max_tokens,
            "messages": anthropic_msgs,
        }
        if system_text:
            kwargs["system"] = system_text
        if tools:
            anthropic_tools = self._convert_tools(tools)
            if anthropic_tools:
                kwargs["tools"] = anthropic_tools
                kwargs["tool_choice"] = {"type": "auto"}

        try:
            response = await asyncio.wait_for(
                self.client.messages.create(**kwargs),
                timeout=90,
            )
        except asyncio.TimeoutError:
            raise RuntimeError("Anthropic request timed out after 90s")
        except Exception as e:
            error_str = str(e).lower()
            if "429" in error_str or "rate" in error_str or "overloaded" in error_str:
                self._set_model_cooldown(model, 60)
                next_model = self._get_next_model(model)
                if next_model:
                    logger.info(f"{self.name}: model {model} rate limited, rotating to {next_model}")
                    return await self.complete(messages, next_model, tools, stream)
            raise

        # Parse response content blocks
        text_parts: list[str] = []
        tool_calls: list[dict] = []

        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append({
                    "id": block.id,
                    "type": "function",
                    "function": {
                        "name": block.name,
                        "arguments": json.dumps(block.input),
                    },
                })

        result = CompletionResult(
            content="\n".join(text_parts),
            tool_calls=tool_calls,
            provider=self.name,
            model=model,
            input_tokens=response.usage.input_tokens if response.usage else 0,
            output_tokens=response.usage.output_tokens if response.usage else 0,
        )
        self.record_model_usage(result.model or model, result.input_tokens, result.output_tokens)
        return result

    async def health_check(self) -> dict:
        start = time.time()
        chain = self.MODEL_CHAINS_LIGHT.get(TaskType.CHAT) or self.MODEL_CHAINS.get(TaskType.CHAT, [])
        model = chain[-1] if chain else "claude-haiku-4-5-20251001"
        try:
            await asyncio.wait_for(
                self.client.messages.create(
                    model=model,
                    max_tokens=1,
                    messages=[{"role": "user", "content": "hi"}],
                ),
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
        """Stream text chunks from Anthropic.

        Used only for final response (no tools) — orchestrator handles tool rounds
        via complete(), then streams the final answer.
        """
        system_text, anthropic_msgs = self._convert_messages(messages)

        kwargs: dict = {
            "model": model,
            "max_tokens": self._max_tokens,
            "messages": anthropic_msgs,
        }
        if system_text:
            kwargs["system"] = system_text

        try:
            async with self.client.messages.stream(**kwargs) as response_stream:
                async for text in response_stream.text_stream:
                    yield text
        except Exception as e:
            logger.error(f"{self.name} stream error: {e}")
            raise
