"""Supervised monitoring run. Start on an idle dev stack before the approved apply."""

import argparse
import json
import os
from datetime import UTC, datetime
from uuid import uuid4

from tests.integration.sqs_worker_flow import check, fixture
from tests.integration.ecs_service_e2e import CloudChecks, wait_for
from worker.queue_service import InvalidEvent
from worker.reconcile import observe
from worker.storage_service import image_id, thumbnail_key


class MonitoringRun(CloudChecks):
    def run(self):
        check(
            self.cluster == "pixelflow-dev"
            and self.service == "pixelflow-dev-worker"
            and os.environ["AWS_REGION"] == "ap-south-1",
            "Unexpected dev service",
        )
        service = self.ecs.describe_services(cluster=self.cluster, services=[self.service])["services"][0]
        check(
            all(service[k] == 0 for k in ("desiredCount", "runningCount", "pendingCount")),
            "Start with zero tasks so the queue backlog can be sampled",
        )
        self.batch = "phase6-" + uuid4().hex
        self.worker.prefix = self.prefix = f"uploads/{self.batch}/"
        self.preflight(allow_retained_dlq=True)
        baseline = int(self.attributes(self.dlq)["ApproximateNumberOfMessages"])
        start = datetime.now(UTC).isoformat()
        print(json.dumps(dict(start=start, batch=self.batch, dlqBaseline=baseline)))
        bad = {self.put(f"invalid-{n}.jpg", b"unreadable") for n in range(2)}
        for n in range(100):
            data, fmt = fixture(n)
            self.put(f"image-{n}.{fmt}", data)
        good = self.keys - bad
        print("Uploaded 100 valid and two invalid objects. Waiting for supervised deployment.")
        wait_for(
            "Queue filled", lambda: int(self.attributes(self.url)["ApproximateNumberOfMessages"]) >= 100, 120
        )
        print("Backlog visible", datetime.now(UTC).isoformat())

        def ready():
            svc = self.ecs.describe_services(cluster=self.cluster, services=[self.service])["services"][0]
            return svc["desiredCount"] == 1 and self.running_task()

        task = wait_for("Start approved service", ready, 720, interval=8)
        worker = wait_for("Task identity", lambda: self.verified_worker(task), 120)
        wait_for("100 acknowledged jobs", lambda: self.check_acknowledged(task, good), 300, 8)
        print("PASS 100 acknowledged on", worker, datetime.now(UTC).isoformat())
        wait_for(
            "Natural DLQ redrive",
            lambda: int(self.attributes(self.dlq)["ApproximateNumberOfMessages"]) >= baseline + 2,
            540,
            10,
        )
        print("DLQ increased by two", datetime.now(UTC).isoformat())
        failed: set[str] = set()

        def terminal():
            try:
                result = observe(self.worker, self.dlq, wait=2, hide=5)
            except InvalidEvent:  # Historical message outside this batch. Leave untouched.
                return False
            failed.update(k for k, status in (result or {}).items() if status == "FAILED")
            return failed == {image_id(key) for key in bad}

        wait_for("Reconcile only the two DLQ fixtures", terminal, 90, 1)

        def committed():
            rows = {row["originalKey"]: row for row in self.worker.jobs.batch(self.batch)}
            return (
                set(rows) == self.keys
                and all(rows[k]["status"] == "FAILED" and rows[k]["attempts"] == 3 for k in bad)
                and all(
                    rows[k]["status"] == "COMPLETED"
                    and rows[k]["workerId"] == worker
                    and rows[k]["thumbnailKey"] == thumbnail_key(k)
                    for k in good
                )
            )

        wait_for("Final batch states", committed, 60)
        self.outputs = {thumbnail_key(k) for k in good}
        print("PASS 100 COMPLETED, 2 FAILED after 3 attempts each, sample", image_id(sorted(bad)[0]))
        # Keep inputs available for retries if execution was interrupted.
        self.cleanup()
        print("Finished", datetime.now(UTC).isoformat())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--run-live",
        required=True,
        action="store_true",
        help="Stage 102 dev uploads and await the separately approved apply",
    )
    parser.parse_args()
    MonitoringRun().run()
