from pathlib import Path


def test_sessions_ui_contains_achievement_showcase_hooks():
    js_path = Path(__file__).resolve().parent.parent / "web" / "js" / "sessions.js"
    source = js_path.read_text(encoding="utf-8")

    assert "sessions-achievements-showcase" in source
    assert "/api/sessions/achievements/summary" in source
    assert "/api/sessions/achievements/history" in source
    assert "/api/sessions/achievements/recompute" in source
    assert '"/api/sessions/" + encodeURIComponent(sessionId) + "/achievements"' in source
    assert "session-card-showcase-btn" in source

