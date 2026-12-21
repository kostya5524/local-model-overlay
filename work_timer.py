"""Persistent elapsed work-session time across requests and widget restarts."""
import math
import time


class WorkTimer:
    def __init__(self, saved=None):
        self.server = None
        self.started_at = None
        self.started_monotonic = None
        if isinstance(saved, dict):
            server, started = saved.get('server'), saved.get('started_at')
            if (isinstance(server, list) and len(server) == 2
                    and isinstance(started, (int, float)) and math.isfinite(started)
                    and 0 < started <= time.time()):
                self.server = tuple(server)
                self.started_at = started
                self.started_monotonic = time.monotonic()-max(0, time.time()-started)

    def observe(self, server):
        identity = (server['pid'], server['created']) if server else None
        if identity != self.server:
            self.server = identity
            self.started_at = self.started_monotonic = None
        if server and server['state'] in ('Работает', 'Думает') and self.started_at is None:
            self.started_at = time.time()
            self.started_monotonic = time.monotonic()

    def reset(self):
        self.started_at = self.started_monotonic = None

    def seconds(self):
        if self.started_monotonic is None:
            return None
        return max(0, int(time.monotonic()-self.started_monotonic))

    def dump(self):
        if self.started_at is None:
            return None
        return dict(server=list(self.server), started_at=self.started_at)
