"""Tests for memory/fact_store.py — fact storage, search, deduplication, access tracking."""


from memory.fact_store import FactStore


class TestFactStoreBasic:

    async def test_store_new_fact(self, db_factory):
        """store_fact() should insert a new fact and return its ID."""
        fs = FactStore(db_factory=db_factory)
        fact_id = await fs.store_fact("Python", "is", "programming language")
        assert fact_id is not None
        assert fact_id > 0

    async def test_store_returns_id(self, db_factory):
        """Stored fact ID should be usable for retrieval."""
        fs = FactStore(db_factory=db_factory)
        fid = await fs.store_fact("Ekaterinburg", "is_in", "Russia")

        facts = await fs.get_facts_about("Ekaterinburg")
        assert len(facts) == 1
        assert facts[0]["id"] == fid

    async def test_store_multiple_facts(self, db_factory):
        """Multiple facts about the same subject should coexist."""
        fs = FactStore(db_factory=db_factory)
        await fs.store_fact("Alex", "likes", "Python")
        await fs.store_fact("Alex", "lives_in", "Ekaterinburg")
        await fs.store_fact("Alex", "plays", "Path of Exile")

        facts = await fs.get_facts_about("Alex")
        assert len(facts) == 3
        predicates = {f["predicate"] for f in facts}
        assert predicates == {"likes", "lives_in", "plays"}


class TestFactDeduplication:

    async def test_same_fact_bumps_confidence(self, db_factory):
        """Storing the exact same fact should bump confidence, not create duplicate."""
        fs = FactStore(db_factory=db_factory)
        fid1 = await fs.store_fact("Python", "is", "language", confidence=0.5)
        fid2 = await fs.store_fact("Python", "is", "language", confidence=0.5)

        # Same ID returned
        assert fid1 == fid2

        # Confidence should have increased
        facts = await fs.get_facts_about("Python")
        assert len(facts) == 1
        assert facts[0]["confidence"] > 0.5

    async def test_conflicting_fact_updates_value(self, db_factory):
        """Same subject+predicate but different object should update."""
        fs = FactStore(db_factory=db_factory)
        fid1 = await fs.store_fact("Alex", "city", "Moscow")
        fid2 = await fs.store_fact("Alex", "city", "Ekaterinburg")

        # Same ID — updated in-place
        assert fid1 == fid2

        facts = await fs.get_facts_about("Alex")
        assert len(facts) == 1
        assert facts[0]["object"] == "Ekaterinburg"


class TestFactSearch:

    async def test_search_by_subject(self, db_factory):
        """search_facts should find facts by subject."""
        fs = FactStore(db_factory=db_factory)
        await fs.store_fact("Python", "is", "programming language")
        await fs.store_fact("Rust", "is", "systems language")

        results = await fs.search_facts("Python")
        assert len(results) >= 1
        assert any(r["subject"] == "Python" for r in results)

    async def test_search_by_object(self, db_factory):
        """search_facts should find facts by object content."""
        fs = FactStore(db_factory=db_factory)
        await fs.store_fact("Alex", "likes", "chess")

        results = await fs.search_facts("chess")
        assert len(results) >= 1
        assert results[0]["object"] == "chess"

    async def test_search_empty_results(self, db_factory):
        """search_facts for nonexistent query should return empty list."""
        fs = FactStore(db_factory=db_factory)
        results = await fs.search_facts("nonexistent_query_xyz")
        assert results == []

    async def test_search_respects_limit(self, db_factory):
        """search_facts should respect the limit parameter."""
        fs = FactStore(db_factory=db_factory)
        for i in range(10):
            await fs.store_fact(f"item_{i}", "has_property", "searchable")

        results = await fs.search_facts("searchable", limit=3)
        assert len(results) <= 3


class TestFactAccess:

    async def test_bump_access_increments_count(self, db_factory):
        """bump_access should increment access_count."""
        fs = FactStore(db_factory=db_factory)
        fid = await fs.store_fact("Python", "type", "language")

        await fs.bump_access(fid)
        await fs.bump_access(fid)

        facts = await fs.get_facts_about("Python")
        assert facts[0]["access_count"] >= 2


class TestFactsAbout:

    async def test_get_facts_about_filters_low_confidence(self, db_factory):
        """get_facts_about should filter out facts with confidence <= 0.2."""
        fs = FactStore(db_factory=db_factory)

        # Insert a low-confidence fact directly
        db = await db_factory()
        await db.execute(
            "INSERT INTO semantic_facts (subject, predicate, object, confidence, pinned) "
            "VALUES (?, ?, ?, ?, ?)",
            ("Ghost", "is", "invisible", 0.1, 0),
        )
        await db.commit()

        facts = await fs.get_facts_about("Ghost")
        assert len(facts) == 0  # Filtered out

    async def test_get_facts_about_keeps_pinned_low_confidence(self, db_factory):
        """Pinned facts should be kept even with low confidence."""
        fs = FactStore(db_factory=db_factory)

        db = await db_factory()
        await db.execute(
            "INSERT INTO semantic_facts (subject, predicate, object, confidence, pinned) "
            "VALUES (?, ?, ?, ?, ?)",
            ("Important", "is", "fact", 0.1, 1),
        )
        await db.commit()

        facts = await fs.get_facts_about("Important")
        assert len(facts) == 1

    async def test_get_facts_ordered_by_confidence(self, db_factory):
        """Facts should be returned ordered by confidence DESC."""
        fs = FactStore(db_factory=db_factory)
        await fs.store_fact("Alex", "skill", "Python", confidence=0.9)
        await fs.store_fact("Alex", "hobby", "gaming", confidence=0.5)

        facts = await fs.get_facts_about("Alex")
        assert len(facts) == 2
        assert facts[0]["confidence"] >= facts[1]["confidence"]
