import base64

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
        if sm:
            session_id = await sm.create_session()
            await sm.add_message(session_id, "user", caption or "What's in this image?")
        response = await app.state.orchestrator.process_message(content)
        if sm and session_id:
            await sm.add_message(session_id, "assistant", response)
        return {"response": response}

