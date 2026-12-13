"""Protect a burst of receipts using the ECS agent on this task."""

import json
import time
from urllib.request import ProxyHandler, Request, build_opener


class TaskProtection:
    def __init__(self, agent_uri, log):
        self.endpoint = agent_uri.rstrip("/") + "/task-protection/v1/state" if agent_uri else None
        self.log = log
        self.active = False
        self.retry_at = 0.0
        self.http = build_opener(ProxyHandler({})) if agent_uri else None

    def set_busy(self, busy):
        now = time.monotonic()
        if (
            self.http is None
            or not self.endpoint
            or (not busy and not self.active)
            or (busy and now < self.retry_at)
        ):
            return
        payload = {"ProtectionEnabled": busy}
        if busy:
            payload["ExpiresInMinutes"] = 3
        request = Request(
            self.endpoint, json.dumps(payload).encode(), {"Content-Type": "application/json"}, method="PUT"
        )
        try:
            with self.http.open(request, timeout=2) as response:
                result = json.load(response)
            if result["protection"]["ProtectionEnabled"] is not busy:
                raise ValueError("Unexpected protection state")
        except (OSError, ValueError, TypeError, KeyError) as error:
            # A transient agent outage must not strand the queue. The lease, heartbeat,
            # graceful SIGTERM handler and SQS redelivery still protect the job.
            self.log("protection_unavailable", error=type(error).__name__, requested=busy)
            self.retry_at = now + 10 if busy else 0
            return
        self.active = busy
        self.retry_at = now + 60 if busy else 0
        self.log("task_protection", enabled=busy)
