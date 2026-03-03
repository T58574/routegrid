# Session Achievements MVP Spec

## Scope
Automated showcase of session achievements built from:
- `sessions`
- `session_messages`
- `session_achievement_unlocks`
- `session_achievement_summary`

All time checks are evaluated in UTC from stored SQLite timestamps.

## Canonical entities

1. `session_achievement_unlocks`
- Event table: one unlock row per `(session_id, achievement_id)`.
- Duplicate safety: `UNIQUE(session_id, achievement_id)` + `INSERT OR IGNORE`.

2. `session_achievement_summary`
- Per-session snapshot for UI counter/progress.
- Recomputed in-place on every recalc (`ON CONFLICT(session_id) DO UPDATE`).

## Metrics

| Metric | Formula |
|---|---|
| `sessions_total` | `COUNT(*) FROM sessions` |
| `session_rank` | 1-based order by `(created_at, id)` |
| `session_messages` | `COUNT(*) FROM session_messages WHERE session_id = ?` |
| `session_user_messages` | same + `role='user'` |
| `session_assistant_messages` | same + `role='assistant'` |
| `night_messages` | messages with `hour(created_at) in [0..4]` |
| `best_day_streak` | max consecutive active days from distinct `DATE(created_at)` over all messages |
| `topic_terms_count` | count of unique user-message tokens (`len>=4`, stopwords filtered) |
| `gap_from_previous_session_hours` | hours between current `sessions.created_at` and previous session `last_active` |

## Achievements (8)

Every achievement has `id`, `title`, `rule`, `period`.

| id | title | rule | period |
|---|---|---|---|
| `first_session` | First Session | `session_rank == 1` | one-time |
| `session_builder_10_msgs` | Session Builder | `session_messages >= 10` | per session |
| `deep_session_20_msgs` | Deep Session | `session_messages >= 20` | per session |
| `night_owl_session` | Night Owl | `night_messages >= 1` | per session |
| `week_streak_3` | 3-Day Streak | `best_day_streak >= 3` | global milestone |
| `consistent_7_days` | Consistent 7 Days | `best_day_streak >= 7` | global milestone |
| `topic_explorer` | Topic Explorer | `topic_terms_count >= 5` | per session |
| `comeback_session` | Comeback | `gap_from_previous_session_hours >= 48` | per session |

## API contract (MVP)

1. `GET /api/sessions/achievements/summary`
- Returns:
  - `totals` (`sessions_total`, `sessions_with_unlocks`, `unlock_events_total`, `achievements_total`, `unique_unlocked`, `unique_progress_pct`)
  - `showcase` (per-achievement aggregate counters)
  - `recent_unlocks`

2. `GET /api/sessions/{session_id}/achievements`
- Returns deterministic per-session calculation:
  - `summary` (session progress)
  - `new_achievements` (new unlocks on this call)
  - `achievements`, `metrics`, `session`
- Status codes: `200`, `404` (session not found), `400` (invalid session id)

3. `GET /api/sessions/achievements/history?limit=50&session_id=...`
- Returns unlock history from `session_achievement_events` with optional session filter.

4. `POST /api/sessions/achievements/recompute?batch_size=...&limit=...`
- Batch recompute for old sessions or targeted recompute via `session_id`.

## Determinism and idempotency

- Fixed DB state + fixed `session_id` => deterministic unlock set and progress.
- Re-run does not duplicate unlock rows due to `INSERT OR IGNORE`.
- Batch recalc continues after per-session errors and reports failures.

## Examples

### Example A
Input:
- first session in DB
- `session_messages=22`
- 2 messages in `00:00-04:59` UTC
- `topic_terms_count=7`
- `best_day_streak=1`

Output:
- unlocked: `first_session`, `session_builder_10_msgs`, `deep_session_20_msgs`, `night_owl_session`, `topic_explorer`
- locked: `week_streak_3`, `consistent_7_days`, `comeback_session`

### Example B
Input:
- `session_rank=4`
- `session_messages=12`
- `night_messages=0`
- `gap_from_previous_session_hours=72`
- `best_day_streak=3`

Output:
- unlocked: `session_builder_10_msgs`, `week_streak_3`, `comeback_session`
- locked: `first_session`, `deep_session_20_msgs`, `night_owl_session`, `consistent_7_days`, `topic_explorer`

### Example C
Input:
- same `session_id`, recompute called twice with unchanged DB

Output:
- second run: `new=[]`
- `counter` unchanged
- `session_achievement_events` row count unchanged for this session

## Manual verification

1. Run `python main.py`.
2. Open `http://localhost:8765` and go to `Сессии`.
3. Send new messages in chat, return to `Сессии`, verify counter/история updated automatically.
4. Click `🏅` on a session card, verify per-session achievements and progress are shown.
5. Click `Открыть` in history and verify quick jump to target session.
6. Click `Пересчитать` and verify batch finishes without duplicate unlock rows.
