"""Tests for tools/reminders.py — create, list, delete reminders."""

from datetime import datetime, timedelta
from unittest.mock import patch



def _future_iso(minutes: int = 30) -> str:
    """Return an ISO datetime string N minutes in the future."""
    return (datetime.now() + timedelta(minutes=minutes)).isoformat()


def _past_iso(minutes: int = 30) -> str:
    """Return an ISO datetime string N minutes in the past."""
    return (datetime.now() - timedelta(minutes=minutes)).isoformat()


class TestRemindersCreate:

    async def test_create_reminder(self, test_db):
        """Create a future reminder successfully."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.create_reminder(
                text="Call dentist",
                remind_at=_future_iso(60),
            )
            assert "created" in result.lower()
            assert "Call dentist" in result

    async def test_create_with_execute_mode(self, test_db):
        """Create reminder with action_mode='execute'."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.create_reminder(
                text="Check weather",
                remind_at=_future_iso(60),
                action_mode="execute",
            )
            assert "LLM execution" in result

    async def test_create_rejects_past_date(self, test_db):
        """Reminder in the past (non-cron) should be rejected."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.create_reminder(
                text="Past reminder",
                remind_at=_past_iso(60),
            )
            assert "past" in result.lower()

    async def test_create_rejects_invalid_date(self, test_db):
        """Invalid date format should be rejected."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.create_reminder(
                text="Bad date",
                remind_at="not-a-date",
            )
            assert "invalid" in result.lower()

    async def test_create_rejects_invalid_action_mode(self, test_db):
        """Invalid action_mode should be rejected."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.create_reminder(
                text="Test",
                remind_at=_future_iso(),
                action_mode="invalid",
            )
            assert "invalid action_mode" in result.lower()

    async def test_create_with_cron(self, test_db):
        """Create recurring reminder with cron pattern."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.create_reminder(
                text="Daily standup",
                remind_at=_future_iso(),
                repeat_cron="0 9 * * *",
            )
            assert "recurring" in result.lower()

    async def test_create_rejects_bad_cron(self, test_db):
        """Invalid cron format should be rejected."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.create_reminder(
                text="Bad cron",
                remind_at=_future_iso(),
                repeat_cron="bad cron",
            )
            assert "invalid cron" in result.lower()


class TestRemindersList:

    async def test_list_empty(self, test_db):
        """list_reminders on empty DB should say 'No active reminders'."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.list_reminders()
            assert "no active" in result.lower()

    async def test_list_shows_created(self, test_db):
        """list_reminders should show created reminders."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            await rem_mod.create_reminder("Buy groceries", _future_iso(60))
            result = await rem_mod.list_reminders()
            assert "Buy groceries" in result
            assert "active" in result.lower()


class TestRemindersDelete:

    async def test_delete_existing(self, test_db):
        """delete_reminder should remove a reminder."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            create_result = await rem_mod.create_reminder("To delete", _future_iso())
            # Extract ID
            rid = int(create_result.split("#")[1].split(" ")[0])

            result = await rem_mod.delete_reminder(rid)
            assert "deleted" in result.lower()

    async def test_delete_nonexistent(self, test_db):
        """Deleting nonexistent reminder should say 'not found'."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.delete_reminder(9999)
            assert "not found" in result.lower()


class TestRemindersDispatcher:

    async def test_create_requires_text(self, test_db):
        """Dispatcher create without text should error."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.reminders(action="create")
            assert "error" in result.lower()

    async def test_create_requires_remind_at(self, test_db):
        """Dispatcher create without remind_at should error."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.reminders(action="create", text="test")
            assert "error" in result.lower()

    async def test_delete_requires_id(self, test_db):
        """Dispatcher delete without reminder_id should error."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.reminders(action="delete")
            assert "error" in result.lower()

    async def test_unknown_action(self, test_db):
        """Unknown action should return error."""
        import tools.reminders as rem_mod

        async def _fake_conn():
            return test_db

        with patch.object(rem_mod, "get_connection", _fake_conn):
            result = await rem_mod.reminders(action="explode")
            assert "unknown action" in result.lower()
