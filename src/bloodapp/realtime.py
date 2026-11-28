"""In-process real-time hub for WebSocket clients.

Channels: "bank:<id>" (staff of a bank), "user:<id>" (one user), "admin".
Sync route handlers publish from worker threads; delivery is scheduled on the
event loop. This works for a single API instance; running several instances
needs a shared broker (e.g. Redis pub/sub) behind the same interface.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict

log = logging.getLogger("bloodapp.realtime")


class Hub:
    def __init__(self):
        self.channels: dict[str, set[asyncio.Queue]] = defaultdict(set)
        self.loop: asyncio.AbstractEventLoop | None = None

    def subscribe(self, channels: list[str]) -> asyncio.Queue:
        self.loop = asyncio.get_running_loop()
        q: asyncio.Queue = asyncio.Queue(maxsize=100)
        for c in channels:
            self.channels[c].add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        for subs in self.channels.values():
            subs.discard(q)

    def publish(self, channel: str, event: str, data: dict) -> None:
        subs = list(self.channels.get(channel, ()))
        if not subs or self.loop is None:
            return
        msg = json.dumps({"event": event, "channel": channel, "data": data}, default=str)

        def deliver():
            for q in subs:
                if q.full():
                    q.get_nowait()  # drop the oldest message for slow clients
                q.put_nowait(msg)
        try:
            self.loop.call_soon_threadsafe(deliver)
        except RuntimeError:  # loop closed
            pass


hub = Hub()
