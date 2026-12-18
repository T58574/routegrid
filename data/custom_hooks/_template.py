"""
NEXUS Custom Hook Template
===========================

Drop-in hook system: create a .py file in this directory, it auto-loads on startup.
No need to edit core files, hooks.yaml, or register anything manually.

CONTRACT:
---------
1. File must be in data/custom_hooks/ and end with .py (skip files starting with _)
2. Must define exactly ONE class named `Hook` extending BaseHook
3. Hook.name — unique string identifier
4. Hook.event — one of HookEvent values (see below)
5. Hook.execute(context) — async method, returns HookResult
6. enabled = True by default (override in hooks.yaml by name to disable)

AVAILABLE EVENTS & CONTEXT:
----------------------------
session_start    | context: {session_id}
session_end      | context: {stats: {elapsed, ...}}
pre_tool_use     | context: {tool_name, tool_args}           | block=True to prevent
post_tool_use    | context: {tool_name, tool_args, tool_result}
on_error         | context: {source, error, provider, model}
pre_llm_call     | context: {provider, model, message_count, estimated_chars, has_tools} | block=True to prevent
post_llm_call    | context: {provider, model, input_tokens, output_tokens, latency_ms, cost_usd, has_tool_calls}
on_provider_switch | context: {from_provider, to_provider, to_model, reason, attempt}

HOOKRESULT:
-----------
HookResult(ok=True, message="", block=False)
  - ok: False marks the hook as failed (logged, doesn't stop execution)
  - message: appended to tool result (post_tool_use) or logged
  - block: True blocks the action (only pre_tool_use and pre_llm_call)

EXAMPLE:
--------
"""
# from core.hooks import BaseHook, HookEvent, HookResult
#
# class Hook(BaseHook):
#     name = "my_custom_hook"
#     event = HookEvent.POST_LLM_CALL
#
#     async def execute(self, context: dict) -> HookResult:
#         provider = context.get("provider", "")
#         cost = context.get("cost_usd", 0)
#         if cost > 0.10:
#             return HookResult(message=f"Expensive call: ${cost:.2f} on {provider}")
#         return HookResult()
