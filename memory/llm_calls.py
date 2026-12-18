"""Persistent logging for individual LLM calls."""

from memory.db import _db_lock, get_connection


async def record_llm_call(
    *,
    session_id: str = "default",
    run_id: str = "",
    request_id: str = "",
    purpose: str = "chat",
    backend: str = "",
    provider: str = "",
    model: str = "",
    input_tokens: int = 0,
    output_tokens: int = 0,
    latency_ms: float = 0.0,
    status: str = "success",
    error: str = "",
    prompt_hash: str = "",
    response_hash: str = "",
) -> None:
    async with _db_lock:
        db = await get_connection()
        await db.execute(
            "INSERT INTO llm_calls ("
            "session_id, run_id, request_id, purpose, backend, provider, model, "
            "input_tokens, output_tokens, latency_ms, status, error, prompt_hash, response_hash"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                str(session_id or "default").strip() or "default",
                str(run_id or "").strip(),
                str(request_id or "").strip(),
                str(purpose or "chat").strip() or "chat",
                str(backend or "").strip(),
                str(provider or "").strip(),
                str(model or "").strip(),
                int(input_tokens or 0),
                int(output_tokens or 0),
                int(round(float(latency_ms or 0.0))),
                str(status or "unknown").strip() or "unknown",
                str(error or "")[:1000],
                str(prompt_hash or "").strip(),
                str(response_hash or "").strip(),
            ),
        )
        await db.commit()
