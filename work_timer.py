"""Task time from authoritative agent timestamps; no request/idle heuristics."""
import math
import time


class WorkTimer:
    def __init__(self, saved=None):
        self.task = None

    def observe(self, server):
        task = server.get('agent_task') if server else None
        if not isinstance(task, dict):
            self.task = None
            return
        start = task.get('started_at')
        end = task.get('finished_at')
        if (not isinstance(start, (int, float)) or not math.isfinite(start) or start <= 0
                or (end is not None and (not isinstance(end, (int, float))
                    or not math.isfinite(end) or end < start))):
            self.task = None
            return
        self.task = task

    def seconds(self):
        if self.task is None:
            return None
        end = self.task.get('finished_at')
        return max(0, int((time.time() if end is None else end)-self.task['started_at']))

    def dump(self):
        return None  # Task truth stays in the agent database, not local settings.
