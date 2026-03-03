import json
import logging
from datetime import datetime

from fastapi import Depends
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.requests import Request

from providers.base import Message, TaskType

logger = logging.getLogger(__name__)


def register_copilot_routes(app, auth_dep):
    @app.post("/api/copilot")
    async def copilot_complete(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        context_type = body.get("context_type", "note")
        full_text = body.get("full_text", "")
        cursor_position = body.get("cursor_position", len(full_text))
        instruction = body.get("instruction", "")

        text_before = full_text[:cursor_position]

        if context_type == "prompt" and instruction == "clearer":
            system = "You are a prompt engineering expert. Make this prompt clearer, more specific, and more effective. Return ONLY the improved prompt text, no explanations. Keep the original language."
            user_msg = full_text
        elif context_type == "prompt" and instruction == "add_examples":
            system = "You are a prompt engineering expert. Add 2-3 relevant examples to this prompt. Return ONLY the full prompt with examples, no explanations. Keep the original language."
            user_msg = full_text
        elif context_type == "prompt" and instruction == "json_output":
            system = "You are a prompt engineering expert. Rewrite this prompt to explicitly request JSON output, including a schema. Return ONLY the rewritten prompt, no explanations. Keep the original language."
            user_msg = full_text
        elif instruction == "improve":
            system = "You are a writing assistant. Rewrite the text to be clearer and better structured. Return ONLY the improved text, no explanations. Keep the original language."
            user_msg = full_text
        elif instruction == "shorter":
            system = "You are a writing assistant. Make the text significantly shorter, preserving key meaning. Return ONLY the shortened text, no explanations. Keep the original language."
            user_msg = full_text
        elif instruction == "expand":
            system = "You are a writing assistant. Expand the text with more detail and depth. Return ONLY the expanded text, no explanations. Keep the original language."
            user_msg = full_text
        elif instruction:
            system = "You are a writing assistant. Follow the instruction about the given text. Return ONLY the result, no explanations. Keep the original language."
            user_msg = f"Text:\n{full_text}\n\nInstruction: {instruction}"
        else:
            stripped = text_before.rstrip()
            if not stripped:
                system = "You are a writing assistant. The document is empty. Write a short starting paragraph. Keep the language of the context_type hint."
                user_msg = f"Context: {context_type}"
            elif stripped[-1] not in ".!?:;»\"')]\n":
                system = "You are a writing assistant. Continue the text naturally from where it left off. Write 1-3 sentences. Return ONLY the continuation, no explanations. Match the language and style."
                user_msg = text_before
            else:
                system = "You are a writing assistant. Suggest the next logical thought or paragraph. Write 1-3 sentences. Return ONLY the new text, no explanations. Match the language and style."
                user_msg = text_before

        router = app.state.orchestrator.router
        result = router.select_provider(TaskType.CHAT, prefer_light=True)
        if not result:
            return JSONResponse({"error": "No provider available"}, status_code=503)

        provider, model = result
        messages = [
            Message(role="system", content=system),
            Message(role="user", content=user_msg),
        ]

        async def generate():
            try:
                if provider.supports_streaming:
                    async for chunk in provider.stream(messages, model):
                        yield f"data: {json.dumps({'text': chunk})}\n\n"
                else:
                    completion = await provider.complete(messages, model)
                    yield f"data: {json.dumps({'text': completion.content})}\n\n"
                yield "data: [DONE]\n\n"
            except Exception as e:
                logger.error("Copilot error: %s", e)
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream")

    @app.get("/api/copilot/suggestions")
    async def copilot_suggestions(_=Depends(auth_dep)):
        se = app.state.symbiont_engine
        if not se or not hasattr(se, "habit_tracker") or not se.habit_tracker:
            return {"suggestions": []}

        hour = datetime.now().hour

        def _time_slot(h):
            if 5 <= h < 12:
                return "morning"
            if 12 <= h < 17:
                return "afternoon"
            if 17 <= h < 22:
                return "evening"
            return "night"

        slot = _time_slot(hour)
        cache = se.habit_tracker._cache

        slot_suggestions = {
            "morning": [
                ("morning_crypto", "Ты часто проверяешь крипту по утрам", "send_message", "Покажи курс BTC"),
                ("morning_weather", "Ты часто смотришь погоду по утрам", "send_message", "Какая сегодня погода?"),
                ("morning_notes", "Ты часто проверяешь задачи по утрам", "send_message", "Покажи мои задачи"),
            ],
            "afternoon": [
                ("afternoon_code", "Ты часто работаешь с кодом днем", "send_message", "Помоги с кодом"),
                ("afternoon_web", "Ты часто ищешь информацию днем", "send_message", "Найди что-нибудь"),
            ],
            "evening": [
                ("evening_news", "Ты часто читаешь новости вечером", "send_message", "Что нового в мире?"),
                ("evening_crypto", "Ты часто проверяешь крипту вечером", "send_message", "Покажи курс крипты"),
            ],
            "night": [
                ("night_notes", "Ты часто делаешь заметки ночью", "send_message", "Добавь заметку"),
            ],
        }

        results = []
        for pattern_key, text, action_type, action_payload in slot_suggestions.get(
            slot, []
        ):
            entry = cache.get(f"{slot}_{pattern_key.split('_', 1)[1]}")
            if entry and entry["confidence"] >= 0.3:
                results.append(
                    {
                        "text": text,
                        "action_type": action_type,
                        "action_payload": action_payload,
                    }
                )
            if len(results) >= 2:
                break

        return {"suggestions": results}

    @app.get("/api/copilot/quick-actions")
    async def copilot_quick_actions(_=Depends(auth_dep)):
        hour = datetime.now().hour

        def _time_slot(h):
            if 5 <= h < 12:
                return "morning"
            if 12 <= h < 17:
                return "afternoon"
            if 17 <= h < 22:
                return "evening"
            return "night"

        slot = _time_slot(hour)

        base_actions = {
            "morning": [
                {"label": "Погода", "message": "Какая сегодня погода?", "icon": ""},
                {"label": "Задачи", "message": "Покажи мои задачи на сегодня", "icon": ""},
                {"label": "Крипто", "message": "Покажи курс BTC и ETH", "icon": ""},
            ],
            "afternoon": [
                {"label": "Погода", "message": "Какая сейчас погода?", "icon": ""},
                {"label": "Новости", "message": "Последние новости", "icon": ""},
                {"label": "Система", "message": "Как чувствует себя система?", "icon": ""},
            ],
            "evening": [
                {"label": "Новости", "message": "Что нового за сегодня?", "icon": ""},
                {"label": "Крипто", "message": "Покажи курс крипты", "icon": ""},
                {"label": "Заметки", "message": "Покажи мои заметки", "icon": ""},
            ],
            "night": [
                {"label": "Заметки", "message": "Покажи последние заметки", "icon": ""},
                {"label": "Система", "message": "Статус системы", "icon": ""},
            ],
        }

        se = app.state.symbiont_engine
        actions = list(base_actions.get(slot, base_actions["afternoon"]))

        if se and hasattr(se, "habit_tracker") and se.habit_tracker:
            cache = se.habit_tracker._cache
            topic_map = {
                "crypto": {"label": "Крипто", "message": "Покажи курс BTC и ETH", "icon": ""},
                "weather": {"label": "Погода", "message": "Какая погода?", "icon": ""},
                "news": {"label": "Новости", "message": "Последние новости", "icon": ""},
                "code": {"label": "Код", "message": "Помоги с кодом", "icon": ""},
                "notes": {"label": "Заметки", "message": "Покажи мои заметки", "icon": ""},
            }
            existing_labels = {a["label"] for a in actions}
            for topic, btn in topic_map.items():
                entry = cache.get(f"{slot}_{topic}")
                if (
                    entry
                    and entry["confidence"] >= 0.4
                    and btn["label"] not in existing_labels
                ):
                    actions.insert(0, btn)
                    existing_labels.add(btn["label"])
                    if len(actions) >= 4:
                        break

        return {"actions": actions[:4]}

