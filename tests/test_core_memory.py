"""Tests for memory/core_memory.py — CoreMemoryManager CRUD, eviction, pinning."""


from memory.core_memory import CoreMemoryManager, VALID_SECTIONS, MAX_ENTRIES


class TestCoreMemoryInit:

    async def test_initialize_loads_cache(self, db_factory):
        """initialize() should load existing entries into cache."""
        mgr = CoreMemoryManager(db_factory=db_factory)

        # Pre-insert a record
        db = await db_factory()
        await db.execute(
            "INSERT INTO core_memory (section, key, value) VALUES (?, ?, ?)",
            ("user_profile", "name", "Alex"),
        )
        await db.commit()

        await mgr.initialize()
        entries = await mgr.get_section("user_profile")
        assert len(entries) == 1
        assert entries[0]["key"] == "name"
        assert entries[0]["value"] == "Alex"

    async def test_initialize_empty_db(self, db_factory):
        """initialize() on empty DB should result in empty cache."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        for section in VALID_SECTIONS:
            entries = await mgr.get_section(section)
            assert entries == []


class TestCoreMemoryUpsert:

    async def test_upsert_new_entry(self, db_factory):
        """upsert() should create a new entry."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        result = await mgr.upsert("user_profile", "language", "Russian")
        assert "Remembered" in result
        assert "language" in result

        entries = await mgr.get_section("user_profile")
        assert len(entries) == 1
        assert entries[0]["value"] == "Russian"

    async def test_upsert_update_existing(self, db_factory):
        """upsert() on existing key should update the value."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        await mgr.upsert("user_profile", "city", "Moscow")
        await mgr.upsert("user_profile", "city", "Ekaterinburg")

        entries = await mgr.get_section("user_profile")
        assert len(entries) == 1
        assert entries[0]["value"] == "Ekaterinburg"

    async def test_upsert_invalid_section(self, db_factory):
        """upsert() with invalid section should return error message."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        result = await mgr.upsert("invalid_section", "key", "value")
        assert "Invalid section" in result

    async def test_upsert_empty_key_rejected(self, db_factory):
        """upsert() with empty key should return error."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        result = await mgr.upsert("user_profile", "", "value")
        assert "required" in result.lower()

    async def test_upsert_empty_value_rejected(self, db_factory):
        """upsert() with empty value should return error."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        result = await mgr.upsert("user_profile", "key", "")
        assert "required" in result.lower()


class TestCoreMemoryEviction:

    async def test_eviction_when_section_full(self, db_factory):
        """When section is at max capacity, upsert should evict lowest-confidence entry."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        limit = MAX_ENTRIES["current_goals"]  # 5

        # Fill section to capacity
        for i in range(limit):
            await mgr.upsert("current_goals", f"goal_{i}", f"Goal {i}", confidence=0.5 + i * 0.1)

        entries_before = await mgr.get_section("current_goals")
        assert len(entries_before) == limit

        # Insert one more — should evict lowest confidence
        await mgr.upsert("current_goals", "new_goal", "New Goal", confidence=0.9)

        entries_after = await mgr.get_section("current_goals")
        assert len(entries_after) == limit  # Still at max

        keys = [e["key"] for e in entries_after]
        assert "new_goal" in keys
        # goal_0 had lowest confidence (0.5), should be evicted
        assert "goal_0" not in keys

    async def test_pinned_entries_not_evicted(self, db_factory):
        """Pinned entries should never be evicted."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        limit = MAX_ENTRIES["current_goals"]  # 5

        # Fill with one pinned entry + rest unpinned
        await mgr.upsert("current_goals", "pinned_goal", "Important", confidence=0.1)
        await mgr.pin("current_goals", "pinned_goal")

        for i in range(limit - 1):
            await mgr.upsert("current_goals", f"goal_{i}", f"Goal {i}", confidence=0.5)

        # Insert one more — should evict unpinned, not pinned
        await mgr.upsert("current_goals", "new_goal", "New Goal", confidence=0.9)

        entries = await mgr.get_section("current_goals")
        keys = [e["key"] for e in entries]
        assert "pinned_goal" in keys


class TestCoreMemoryDelete:

    async def test_delete_existing(self, db_factory):
        """delete() should remove an entry and return confirmation."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        await mgr.upsert("user_profile", "name", "Alex")
        result = await mgr.delete("user_profile", "name")
        assert "Forgot" in result

        entries = await mgr.get_section("user_profile")
        assert len(entries) == 0

    async def test_delete_nonexistent(self, db_factory):
        """delete() for missing key should return 'Not found'."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        result = await mgr.delete("user_profile", "nonexistent")
        assert "Not found" in result

    async def test_delete_invalid_section(self, db_factory):
        """delete() with invalid section should return error."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        result = await mgr.delete("bad_section", "key")
        assert "Invalid section" in result


class TestCoreMemoryPin:

    async def test_pin_and_unpin(self, db_factory):
        """pin() should toggle pinned state."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        await mgr.upsert("user_profile", "fav_lang", "Python")

        result = await mgr.pin("user_profile", "fav_lang", True)
        assert "Pinned" in result
        entries = await mgr.get_section("user_profile")
        assert entries[0]["pinned"] == 1

        result = await mgr.pin("user_profile", "fav_lang", False)
        assert "Unpinned" in result
        entries = await mgr.get_section("user_profile")
        assert entries[0]["pinned"] == 0


class TestCoreMemoryContext:

    async def test_get_context_string(self, db_factory):
        """get_context_string() should build readable context."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        await mgr.upsert("user_profile", "name", "Alex")
        await mgr.upsert("user_profile", "lang", "Russian")

        ctx = mgr.get_context_string()
        assert "User Profile" in ctx
        assert "name: Alex" in ctx
        assert "lang: Russian" in ctx

    async def test_get_context_string_empty(self, db_factory):
        """get_context_string() on empty memory should return ''."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        ctx = mgr.get_context_string()
        assert ctx == ""

    async def test_get_context_string_truncation(self, db_factory):
        """get_context_string(max_chars=N) should truncate."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        await mgr.upsert("user_profile", "bio", "A" * 500)
        ctx = mgr.get_context_string(max_chars=50)
        assert len(ctx) <= 50 + len("\n... [truncated]")
        assert "[truncated]" in ctx

    async def test_get_all_sections(self, db_factory):
        """get_all() should return all sections."""
        mgr = CoreMemoryManager(db_factory=db_factory)
        await mgr.initialize()

        await mgr.upsert("user_profile", "name", "Alex")
        await mgr.upsert("agent_persona", "style", "friendly")

        all_data = await mgr.get_all()
        assert "user_profile" in all_data
        assert "agent_persona" in all_data
        assert len(all_data["user_profile"]) == 1
        assert len(all_data["agent_persona"]) == 1
