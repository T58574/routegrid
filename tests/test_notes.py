"""Tests for tools/notes.py — create, list, toggle, delete, update notes."""

from unittest.mock import patch



class TestNotesCreate:

    async def test_create_note(self, test_db):
        """Create a note and verify it exists."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.create_note("Buy milk", "2 liters", "shopping")
            assert "created" in result.lower()
            assert "Buy milk" in result

    async def test_create_note_default_list(self, test_db):
        """Create without list_name should use 'default'."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.create_note("Test note")
            assert "created" in result.lower()
            # Should NOT mention list name for default
            assert "(list:" not in result

    async def test_create_via_dispatcher_requires_title(self, test_db):
        """Dispatcher with action='create' but no title should error."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.notes(action="create")
            assert "error" in result.lower()


class TestNotesList:

    async def test_list_empty(self, test_db):
        """list_notes on empty DB should say 'No notes'."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.list_notes()
            assert "no notes" in result.lower()

    async def test_list_shows_created_notes(self, test_db):
        """list_notes should show previously created notes."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            await notes_mod.create_note("Task A")
            await notes_mod.create_note("Task B")

            result = await notes_mod.list_notes()
            assert "Task A" in result
            assert "Task B" in result
            assert "(2)" in result

    async def test_list_filters_by_list_name(self, test_db):
        """list_notes with list_name should filter results."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            await notes_mod.create_note("Work task", list_name="work")
            await notes_mod.create_note("Home task", list_name="home")

            result = await notes_mod.list_notes(list_name="work")
            assert "Work task" in result
            assert "Home task" not in result

    async def test_list_hides_done_by_default(self, test_db):
        """Done notes should be hidden by default."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            await notes_mod.create_note("Active")
            result1 = await notes_mod.create_note("Done task")
            # Extract note_id from result
            note_id = int(result1.split("#")[1].split(" ")[0])
            await notes_mod.toggle_note(note_id)

            result = await notes_mod.list_notes()
            assert "Active" in result
            assert "Done task" not in result

    async def test_list_shows_done_when_requested(self, test_db):
        """show_done=True should include done notes."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            await notes_mod.create_note("Active")
            result1 = await notes_mod.create_note("Done task")
            note_id = int(result1.split("#")[1].split(" ")[0])
            await notes_mod.toggle_note(note_id)

            result = await notes_mod.list_notes(show_done=True)
            assert "Done task" in result


class TestNotesToggle:

    async def test_toggle_marks_done(self, test_db):
        """toggle_note should mark a note as done."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.create_note("Toggleable")
            note_id = int(result.split("#")[1].split(" ")[0])

            result = await notes_mod.toggle_note(note_id)
            assert "done" in result.lower()

    async def test_toggle_back_to_undone(self, test_db):
        """Double toggle should return to not done."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.create_note("Toggleable")
            note_id = int(result.split("#")[1].split(" ")[0])

            await notes_mod.toggle_note(note_id)
            result = await notes_mod.toggle_note(note_id)
            assert "not done" in result.lower()

    async def test_toggle_nonexistent(self, test_db):
        """Toggling nonexistent note should say 'not found'."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.toggle_note(9999)
            assert "not found" in result.lower()


class TestNotesDelete:

    async def test_delete_existing(self, test_db):
        """delete_note should remove a note."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.create_note("To delete")
            note_id = int(result.split("#")[1].split(" ")[0])

            result = await notes_mod.delete_note(note_id)
            assert "deleted" in result.lower()

            # Verify gone
            listing = await notes_mod.list_notes()
            assert "To delete" not in listing

    async def test_delete_nonexistent(self, test_db):
        """Deleting nonexistent note should say 'not found'."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.delete_note(9999)
            assert "not found" in result.lower()


class TestNotesUpdate:

    async def test_update_title(self, test_db):
        """update_note should change the title."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.create_note("Old Title", "content")
            note_id = int(result.split("#")[1].split(" ")[0])

            result = await notes_mod.update_note(note_id, title="New Title")
            assert "updated" in result.lower()

    async def test_update_nonexistent(self, test_db):
        """Updating nonexistent note should say 'not found'."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.update_note(9999, title="Nope")
            assert "not found" in result.lower()


class TestNotesDispatcher:

    async def test_unknown_action(self, test_db):
        """Unknown action should return error message."""
        import tools.notes as notes_mod

        async def _fake_conn():
            return test_db

        with patch.object(notes_mod, "get_connection", _fake_conn):
            result = await notes_mod.notes(action="explode")
            assert "unknown action" in result.lower()
