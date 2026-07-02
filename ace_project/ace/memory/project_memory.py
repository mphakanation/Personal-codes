"""
A.C.E Project Memory
Mission/task storage and history. The full Mission System -- automatic
breakdown, agent assignment, autonomous execution, resume-after-interruption
-- is built in a later pass. This lays down the durable storage and CRUD it
will run on, and is already usable for manual mission tracking today.
"""
import uuid
from datetime import datetime, timezone
from typing import Optional

from ace.memory.db import MemoryDB


class ProjectMemory:
    def __init__(self, db: MemoryDB):
        self._db = db

    def create_mission(self, title: str, description: str = "") -> str:
        mission_id = uuid.uuid4().hex[:8]
        now = datetime.now(timezone.utc).isoformat()
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO missions (id, title, description, status, progress, created_at, updated_at) "
                "VALUES (?, ?, ?, 'pending', 0, ?, ?)",
                (mission_id, title, description, now, now),
            )
            self._db.conn.commit()
        self.log_event(mission_id, f"Mission created: {title}")
        return mission_id

    def update_mission(
        self, mission_id: str, status: Optional[str] = None, progress: Optional[int] = None
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        fields, values = [], []
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if progress is not None:
            fields.append("progress = ?")
            values.append(progress)
        if not fields:
            return
        fields.append("updated_at = ?")
        values.append(now)
        values.append(mission_id)

        with self._db.lock:
            self._db.conn.execute(f"UPDATE missions SET {', '.join(fields)} WHERE id = ?", values)
            self._db.conn.commit()

        summary = []
        if status is not None:
            summary.append(f"status -> {status}")
        if progress is not None:
            summary.append(f"progress -> {progress}%")
        self.log_event(mission_id, "; ".join(summary) or "Mission updated")

    def log_event(self, mission_id: str, event: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._db.lock:
            self._db.conn.execute(
                "INSERT INTO mission_events (mission_id, event, created_at) VALUES (?, ?, ?)",
                (mission_id, event, now),
            )
            self._db.conn.commit()

    def get_mission(self, mission_id: str) -> Optional[dict]:
        row = self._db.conn.execute(
            "SELECT id, title, description, status, progress, created_at, updated_at "
            "FROM missions WHERE id = ?",
            (mission_id,),
        ).fetchone()
        if not row:
            return None
        keys = ["id", "title", "description", "status", "progress", "created_at", "updated_at"]
        return dict(zip(keys, row))

    def list_missions(self, status: Optional[str] = None) -> list:
        if status:
            rows = self._db.conn.execute(
                "SELECT id, title, status, progress, updated_at FROM missions "
                "WHERE status = ? ORDER BY updated_at DESC",
                (status,),
            ).fetchall()
        else:
            rows = self._db.conn.execute(
                "SELECT id, title, status, progress, updated_at FROM missions ORDER BY updated_at DESC"
            ).fetchall()
        keys = ["id", "title", "status", "progress", "updated_at"]
        return [dict(zip(keys, r)) for r in rows]

    def get_history(self, mission_id: str) -> list:
        rows = self._db.conn.execute(
            "SELECT event, created_at FROM mission_events WHERE mission_id = ? ORDER BY created_at ASC",
            (mission_id,),
        ).fetchall()
        return [{"event": e, "created_at": t} for e, t in rows]

    # --- structured step tracking (used by the Mission Runner) ---

    def add_steps(self, mission_id: str, steps: list) -> list:
        """Create ordered step rows for a mission. Returns the new step IDs."""
        now = datetime.now(timezone.utc).isoformat()
        step_ids = []
        with self._db.lock:
            for i, description in enumerate(steps):
                cur = self._db.conn.execute(
                    "INSERT INTO mission_steps (mission_id, step_index, description, status, created_at, updated_at) "
                    "VALUES (?, ?, ?, 'pending', ?, ?)",
                    (mission_id, i, description, now, now),
                )
                step_ids.append(cur.lastrowid)
            self._db.conn.commit()
        return step_ids

    def get_steps(self, mission_id: str) -> list:
        rows = self._db.conn.execute(
            "SELECT id, mission_id, step_index, description, agent_name, status, result_summary, updated_at "
            "FROM mission_steps WHERE mission_id = ? ORDER BY step_index ASC",
            (mission_id,),
        ).fetchall()
        keys = ["id", "mission_id", "step_index", "description", "agent_name", "status", "result_summary", "updated_at"]
        return [dict(zip(keys, r)) for r in rows]

    def get_next_pending_step(self, mission_id: str) -> Optional[dict]:
        row = self._db.conn.execute(
            "SELECT id, mission_id, step_index, description, agent_name, status, result_summary, updated_at "
            "FROM mission_steps WHERE mission_id = ? AND status = 'pending' ORDER BY step_index ASC LIMIT 1",
            (mission_id,),
        ).fetchone()
        if not row:
            return None
        keys = ["id", "mission_id", "step_index", "description", "agent_name", "status", "result_summary", "updated_at"]
        return dict(zip(keys, row))

    def update_step(
        self,
        step_id: int,
        status: Optional[str] = None,
        agent_name: Optional[str] = None,
        result_summary: Optional[str] = None,
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        fields, values = [], []
        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if agent_name is not None:
            fields.append("agent_name = ?")
            values.append(agent_name)
        if result_summary is not None:
            fields.append("result_summary = ?")
            values.append(result_summary)
        if not fields:
            return
        fields.append("updated_at = ?")
        values.append(now)
        values.append(step_id)
        with self._db.lock:
            self._db.conn.execute(f"UPDATE mission_steps SET {', '.join(fields)} WHERE id = ?", values)
            self._db.conn.commit()

    def compute_progress(self, mission_id: str) -> int:
        steps = self.get_steps(mission_id)
        if not steps:
            return 0
        done = sum(1 for s in steps if s["status"] == "done")
        return round(done / len(steps) * 100)

    def reset_interrupted_steps(self) -> list:
        """Find steps stuck in 'running' (the process died mid-execution) and reset them
        to 'pending' so they get retried. Call once at startup -- this is the resume-after-
        interruption mechanism. Returns the affected mission IDs."""
        rows = self._db.conn.execute(
            "SELECT DISTINCT mission_id FROM mission_steps WHERE status = 'running'"
        ).fetchall()
        affected = [r[0] for r in rows]
        if affected:
            now = datetime.now(timezone.utc).isoformat()
            with self._db.lock:
                self._db.conn.execute(
                    "UPDATE mission_steps SET status = 'pending', updated_at = ? WHERE status = 'running'",
                    (now,),
                )
                self._db.conn.commit()
            for mission_id in affected:
                self.log_event(mission_id, "Interrupted steps detected at startup -- reset to pending for resume.")
        return affected

    def retry_failed_steps(self, mission_id: str) -> int:
        """Reset any 'failed' steps for one mission back to 'pending' so a manual resume
        ('run mission <id>') retries them instead of skipping past them forever. Returns
        the number of steps reset."""
        rows = self._db.conn.execute(
            "SELECT id FROM mission_steps WHERE mission_id = ? AND status = 'failed'",
            (mission_id,),
        ).fetchall()
        if not rows:
            return 0
        now = datetime.now(timezone.utc).isoformat()
        with self._db.lock:
            self._db.conn.execute(
                "UPDATE mission_steps SET status = 'pending', updated_at = ? "
                "WHERE mission_id = ? AND status = 'failed'",
                (now, mission_id),
            )
            self._db.conn.commit()
        self.log_event(mission_id, f"Resuming: retrying {len(rows)} previously failed step(s).")
        return len(rows)
