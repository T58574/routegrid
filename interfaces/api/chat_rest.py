"""Chat REST API — session management, message history."""

import base64
import uuid

from fastapi import Depends, File, HTTPException, Form, UploadFile


def register_chat_rest_routes(app, auth_dep):
    @app.post("/api/chat/image")
    async def post_chat_image(
        file: UploadFile = File(...), caption: str = Form(""), _=Depends(auth_dep)
    ):
        allowed_mime = {"image/jpeg", "image/png", "image/gif", "image/webp"}
        if file.content_type not in allowed_mime:
            raise HTTPException(
                status_code=415, detail=f"Unsupported image type: {file.content_type}"
            )
        image_bytes = await file.read()
        if len(image_bytes) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File too large (max 10MB)")
        b64 = base64.b64encode(image_bytes).decode()
        mime = file.content_type
        content = [
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            {"type": "text", "text": caption or "What's in this image?"},
        ]
        sm = app.state.session_manager
        session_id = None
        request_id = uuid.uuid4().hex
        user_message_id = 0
        user_text = caption or "What's in this image?"
        if sm:
            session_id = await sm.create_session()
            user_message_id = await sm.add_message(
                session_id,
                "user",
                user_text,
                metadata={
                    "mode": "image",
                    "backend": "provider_api",
                    "provider": "",
                    "model": "",
                    "tokens": {"total": 0, "input": 0, "output": 0},
                    "tools": [],
                    "request_id": request_id,
                },
            )
        response = await app.state.orchestrator.process_message(content)
        stats = app.state.orchestrator.get_session_stats()
        message_metadata = {
            "mode": "image",
            "backend": "provider_api",
            "provider": stats.get("last_provider", ""),
            "model": stats.get("last_model", ""),
            "tokens": {
                "total": stats.get("total_tokens", 0),
                "input": stats.get("input_tokens", 0),
                "output": stats.get("output_tokens", 0),
            },
            "tools": [],
            "request_id": request_id,
        }
        if sm and session_id:
            await sm.update_message_metadata(user_message_id, message_metadata)
            await sm.add_message(
                session_id,
                "assistant",
                response,
                metadata=message_metadata,
            )
        return {"response": response}

