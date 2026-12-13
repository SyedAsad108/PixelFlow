"""Bounded Phase 7 direct S3 experiments. No infrastructure mutations."""

import argparse
import csv
import hashlib
import json
import math
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from statistics import mean
from uuid import uuid4

import boto3
from botocore.config import Config

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.integration.sqs_worker_flow import check
from tests.integration.ecs_service_e2e import CloudChecks, wait_for
from worker.database import timestamp
from worker.queue_service import InvalidEvent
from worker.reconcile import observe
from worker.storage_service import image_id, thumbnail_key

CASES = {
    "LT-01": (100, "one"),
    "LT-02": (500, "one"),
    "LT-03": (1000, "one"),
    "LT-04": (1000, "auto"),
    "LT-05": (1000, "five"),
    "LT-06": (2000, "auto"),
    "LT-07": (500, "one"),
    "LT-08": (1000, "five"),
}


def save(path, value):
    path.write_text(json.dumps(value, indent=2, default=int) + "\n", encoding="utf-8")


def table(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        out = csv.DictWriter(stream, fieldnames=list(rows[0]))
        out.writeheader()
        out.writerows(rows)


def stats(values):
    ordered = sorted(values)
    if not ordered:
        return {}
    return {
        k: round(v, 3)
        for k, v in {
            "mean": mean(ordered),
            "p50": ordered[math.ceil(len(ordered) * 0.50) - 1],
            "p95": ordered[math.ceil(len(ordered) * 0.95) - 1],
            "max": ordered[-1],
        }.items()
    }


def seconds(end, start):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def job_summary(row):
    uploaded = row["uploadedAt"]
    end = row.get("completedAt") or row["failedAt"]
    return dict(
        imageId=row["imageId"],
        workerId=row["workerId"],
        status=row["status"],
        uploaded=uploaded,
        started=row["processingStartedAt"],
        terminal=end,
        attempts=int(row["attempts"]),
        conversionMs=row.get("processingTimeMs"),
        waitMs=round(seconds(row["processingStartedAt"], uploaded) * 1000, 2),
        endToEndMs=round(seconds(end, uploaded) * 1000, 2),
    )


def summarize(meta, jobs, series):
    ok = [r for r in jobs if r["status"] == "COMPLETED"]
    end = max(j["terminal"] for j in jobs)
    elapsed = seconds(end, meta["start"])
    active = seconds(end, min(j["started"] for j in jobs))
    check(elapsed > 0 and active > 0, "Check clock synchronization")
    scaled = [s for s in series if s["running"] > series[0]["running"]]
    task_seconds = sum(a["running"] * (b["seconds"] - a["seconds"]) for a, b in zip(series, series[1:]))
    # Mumbai marginal cost model. Excludes shared hourly monitoring and idle time.
    n, good = len(jobs), len(ok)
    cost = (
        task_seconds * 0.0179675 / 3600
        + (n + good) * 0.000005
        + n * 0.0000004
        + 3 * n * 0.0000004
        + n * 12 * 0.00000071
        + n * 0.000002 * 0.67
    )
    return dict(
        **meta,
        terminal=end,
        durationSeconds=round(elapsed, 3),
        activeSeconds=round(active, 3),
        successful=good,
        failed=n - good,
        successPercent=round(100 * good / meta["expected"], 3),
        retries=sum(r["attempts"] - 1 for r in jobs),
        workers=dict(Counter(r["workerId"] for r in ok)),
        conversionMs=stats([int(r["conversionMs"]) for r in ok]),
        firstAttemptWaitMs=stats([r["waitMs"] for r in jobs if r["attempts"] == 1]),
        endToEndMs=stats([r["endToEndMs"] for r in jobs]),
        imagesPerSecond=round(good / elapsed, 3),
        processingPerSecond=round(good / active, 3),
        peakQueue=max(s["waiting"] for s in series),
        peakWorkers=max(s["running"] for s in series),
        scaleResponseSeconds=scaled[0]["seconds"] if scaled else None,
        estimatedMarginalUSD=round(cost, 5),
    )


class Experiment(CloudChecks):
    def __init__(self, case, args):
        super().__init__()
        self.case = case
        self.count, self.mode = CASES[case]
        self.batch = f"p7-{case.lower()}-{uuid4().hex}"
        self.prefix = self.worker.prefix = f"uploads/{self.batch}/"
        self.region = os.environ["AWS_REGION"]
        self.scaler = boto3.client("application-autoscaling", region_name=self.region)
        self.resource = dict(
            ServiceNamespace="ecs",
            ScalableDimension="ecs:service:DesiredCount",
            ResourceId=f"service/{self.cluster}/{self.service}",
        )
        self.pool = args.threads
        self.s3 = boto3.client(
            "s3",
            region_name=self.region,
            config=Config(
                max_pool_connections=self.pool + 2,
                connect_timeout=8,
                read_timeout=30,
                retries={"total_max_attempts": 3, "mode": "standard"},
            ),
        )
        self.out = args.out / case
        self.out.mkdir(parents=True, exist_ok=False)
        self.series = []
        self.stopped = False
        self.initial = 5 if self.mode == "five" else 1
        self.bad = 10 if case == "LT-08" else 0
        corrupt = sorted((args.dataset.parent / "bad").glob("*"))
        if self.bad:
            check(len(corrupt) == 5, "Generate the five corrupt fixtures")
        self.files = [(f"bad-{i}-{corrupt[i % 5].name}", corrupt[i % 5]) for i in range(self.bad)]
        self.files += [
            (f"image-{n:05d}.jpg", args.dataset / f"image-{n:05d}.jpg") for n in range(1, self.count + 1)
        ]
        self.expected = {self.prefix + name for name, _ in self.files}

    def service_state(self):
        return self.ecs.describe_services(cluster=self.cluster, services=[self.service])["services"][0]

    def ready(self):
        s = self.service_state()
        if (s["runningCount"], s["desiredCount"], s["pendingCount"]) != (self.initial, self.initial, 0):
            return False
        arns = self.ecs.list_tasks(cluster=self.cluster, serviceName=self.service)["taskArns"]
        if len(arns) != self.initial:
            return False
        tasks = self.ecs.describe_tasks(cluster=self.cluster, tasks=arns)["tasks"]
        return all(
            t["lastStatus"] == "RUNNING"
            and t["taskDefinitionArn"] == s["taskDefinition"]
            and t["containers"][0]["imageDigest"] == self.cfg["digest"]
            for t in tasks
        )

    def precheck(self):
        check(
            self.cluster == "pixelflow-dev"
            and self.service == "pixelflow-dev-worker"
            and self.region == "ap-south-1",
            "Only run against the Mumbai dev stack",
        )

        def idle():
            try:
                self.preflight(allow_retained_dlq=True)
                return True
            except RuntimeError as error:
                if str(error) != "Use idle queues":
                    raise
                return False

        # SQS reports approximate, eventually consistent counts after deletion.
        wait_for("Idle queue before the next experiment", idle, 150, 8)
        self.baseline = int(self.attributes(self.dlq)["ApproximateNumberOfMessages"])
        target = self.scaler.describe_scalable_targets(
            ServiceNamespace="ecs", ResourceIds=[self.resource["ResourceId"]]
        )["ScalableTargets"][0]
        check(
            (target["MinCapacity"], target["MaxCapacity"])
            == (self.initial, 5 if self.mode == "auto" else self.initial),
            "Wrong capacity bounds",
        )
        policies = self.scaler.describe_scaling_policies(**self.resource)["ScalingPolicies"]
        check(len(policies) == (2 if self.mode == "auto" else 0), "Wrong scaling policies")
        wait_for("Stable initial worker count", self.ready, 360, 8)
        task = self.ecs.describe_task_definition(taskDefinition=self.service_state()["taskDefinition"])[
            "taskDefinition"
        ]
        env = {v["name"]: v["value"] for v in task["containerDefinitions"][0]["environment"]}
        check(
            task["cpu"] == "256" and task["memory"] == "512" and env["DEMO_PROCESSING_DELAY"] == "0",
            "Unexpected benchmark settings",
        )
        digest = hashlib.sha256()
        for name, path in self.files:
            digest.update(name.encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
        self.meta = dict(
            case=self.case,
            mode=self.mode,
            batch=self.batch,
            expected=len(self.files),
            datasetSHA256=digest.hexdigest(),
            concurrency=self.pool,
            workerDigest=self.cfg["digest"],
            delaySeconds=0,
            initial=self.initial,
            dlqBaseline=self.baseline,
            start=timestamp(),
        )
        self.begin = time.monotonic()
        save(self.out / "run.json", self.meta)
        self.sample()

    def put_one(self, pair):
        name, path = pair
        key = self.prefix + name
        record = dict(key=key, start=timestamp(), finish="", error="")
        try:
            self.s3.put_object(
                Bucket=self.source,
                Key=key,
                Body=path.read_bytes(),
                ExpectedBucketOwner=self.account,
                IfNoneMatch="*",
            )
        except Exception as error:
            record["error"] = type(error).__name__
        record["finish"] = timestamp()
        return record

    def sample(self):
        s = self.service_state()
        attrs = self.attributes(self.url)
        row = dict(
            seconds=round(time.monotonic() - self.begin, 2),
            timestamp=timestamp(),
            waiting=int(attrs["ApproximateNumberOfMessages"]),
            inflight=int(attrs["ApproximateNumberOfMessagesNotVisible"]),
            desired=s["desiredCount"],
            running=s["runningCount"],
            pending=s["pendingCount"],
        )
        if not self.series or any(self.series[-1][k] != row[k] for k in ("desired", "running")):
            print(self.case, row, flush=True)
        self.series.append(row)
        table(self.out / "samples.csv", self.series)
        return row

    def stop_one(self):
        arn = self.running_task()
        check(arn and self.service_state()["runningCount"] == 1, "Expected one verified task")
        active = self.ecs.get_task_protection(cluster=self.cluster, tasks=[arn])["protectedTasks"]
        if not active or not active[0]["protectionEnabled"]:
            return
        self.ecs.stop_task(cluster=self.cluster, task=arn, reason="PixelFlow LT-07 controlled interruption")
        self.stopped = True
        self.meta["stop"] = dict(task=arn.split("/")[-1], timestamp=timestamp(), protected=True)
        save(self.out / "run.json", self.meta)
        print("LT-07 StopTask during protected work", self.meta["stop"])

    def reconcile(self):
        identities = {image_id(self.prefix + name) for name, _ in self.files[: self.bad]}
        found: set[str] = set()

        def poll():
            try:
                states = observe(self.worker, self.dlq, wait=1, hide=20)
            except InvalidEvent:
                return False
            found.update(k for k, v in (states or {}).items() if v == "FAILED")
            return found == identities

        wait_for("DLQ reconciliation", poll, 120, 0.2)

    def terminal(self):
        seen_dlq = False
        deadline = self.begin + (1800 if self.count >= 1000 else 1000)
        while time.monotonic() < deadline:
            row = self.sample()
            if (
                self.bad
                and not seen_dlq
                and int(self.attributes(self.dlq)["ApproximateNumberOfMessages"]) >= self.baseline + self.bad
            ):
                self.reconcile()
                seen_dlq = True
            if row["waiting"] <= 5 and row["inflight"] <= 5:
                items = {j["originalKey"]: j for j in self.worker.jobs.batch(self.batch)}
                if set(items) == self.expected and all(
                    j["status"] in {"COMPLETED", "FAILED"} for j in items.values()
                ):
                    return items
            time.sleep(6)
        raise TimeoutError(f"{self.batch} did not reach all terminal states")

    def cleanup_owned(self, items):
        keys = {r["thumbnailKey"] for r in items.values() if r["status"] == "COMPLETED"}
        check(
            keys == {thumbnail_key(k) for k in self.expected if not k.startswith(self.prefix + "bad-")},
            "Unexpected thumbnail manifest",
        )
        for bucket, owned in ((self.source, self.expected), (self.target, keys)):
            listed = {
                obj["Key"]
                for page in self.s3.get_paginator("list_objects_v2").paginate(
                    Bucket=bucket, ExpectedBucketOwner=self.account
                )
                for obj in page.get("Contents", [])
            }
            check(owned <= listed, "Missing fixture objects")
            ordered = sorted(owned)
            for i in range(0, len(ordered), 1000):
                result = self.s3.delete_objects(
                    Bucket=bucket,
                    ExpectedBucketOwner=self.account,
                    Delete={"Objects": [{"Key": k} for k in ordered[i : i + 1000]]},
                )
                check(not result.get("Errors"), "Fixture removal error")
        print("Removed", len(self.expected), "originals and", len(keys), "thumbnails")

    def replay(self, items):
        # Reconstruct the original object-created records for exactly three successes.
        replay = []
        for key in sorted(items)[:3]:
            j = items[key]
            body = {
                "Records": [
                    {
                        "eventSource": "aws:s3",
                        "eventName": "ObjectCreated:Put",
                        "eventTime": j["uploadedAt"],
                        "s3": {
                            "bucket": {"name": self.source},
                            "object": {"key": key, "eTag": j["originalETag"], "size": int(j["originalSize"])},
                        },
                    }
                ]
            }
            msg = self.sqs.send_message(QueueUrl=self.url, MessageBody=json.dumps(body))
            replay.append(dict(key=key, messageId=msg["MessageId"], imageId=j["imageId"]))
        save(self.out / "LT-09.json", replay)
        self.verify_replay(items, replay)

    def verify_replay(self, items, replay):
        def duplicates():
            pages = self.logs.get_paginator("filter_log_events").paginate(
                logGroupName=self.cfg["log_group"],
                startTime=int(datetime.fromisoformat(self.meta["start"]).timestamp() * 1000),
                filterPattern='{ ($.event = "duplicate_completed") && ($.batchId = "' + self.batch + '") }',
            )
            events = [json.loads(e["message"]) for p in pages for e in p["events"]]
            if {r["messageId"] for r in replay} <= {e["messageId"] for e in events}:
                save(self.out / "duplicate-events.json", events)
                return True
            return False

        wait_for("Replay acknowledgements", duplicates, 120)
        for r in replay:
            check(self.worker.jobs.get(r["imageId"]) == items[r["key"]], "Replay modified metadata")
        print("PASS LT-09 three duplicate events logged with unchanged job rows")

    def run_case(self, replay):
        self.precheck()
        self.meta["uploadStart"] = timestamp()
        with ThreadPoolExecutor(max_workers=self.pool) as pool:
            futures = [pool.submit(self.put_one, f) for f in self.files]
            while not all(f.done() for f in futures):
                if time.monotonic() - self.begin > 1200:
                    for f in futures:
                        f.cancel()
                    raise TimeoutError("Upload timeout")
                self.sample()
                time.sleep(3)
            results = [f.result() for f in futures]
        table(self.out / "uploads.csv", results)
        finish = max(r["finish"] for r in results)
        duration = seconds(finish, self.meta["uploadStart"])
        errors = [r for r in results if r["error"]]
        self.meta.update(
            uploadFinish=finish,
            uploadSeconds=duration,
            uploads=len(results) - len(errors),
            uploadFailures=len(errors),
            uploadsPerSecond=round((len(results) - len(errors)) / duration, 3),
        )
        save(self.out / "run.json", self.meta)
        check(not errors, "Upload failure, inspect uploads.csv")
        print(self.case, "uploaded", len(results), "in", duration, "seconds")
        if self.case == "LT-07":

            def busy():
                row = self.sample()
                if row["waiting"] == 0:
                    return False
                self.stop_one()
                return self.stopped

            wait_for("Protected worker with backlog", busy, 90, 3)
        items = self.terminal()
        jobs = [job_summary(r) for r in items.values()]
        table(self.out / "jobs.csv", jobs)
        report = summarize(self.meta, jobs, self.series)
        save(self.out / "result.json", report)
        print(
            self.case,
            "terminal",
            report["successful"],
            "ok",
            report["failed"],
            "failed",
            report["durationSeconds"],
            "seconds",
            report["workers"],
        )
        check(report["successful"] == self.count and report["failed"] == self.bad, "Unexpected outcomes")
        if replay:
            self.replay(items)
        self.cleanup_owned(items)
        if self.mode == "auto":
            # No capacity changes here. Wait for the alarm and the step policy.
            def settled():
                row = self.sample()
                return (
                    max(s["running"] for s in self.series) > 1
                    and row["desired"] == row["running"] == 1
                    and row["pending"] == 0
                    and row["waiting"] + row["inflight"] == 0
                )

            wait_for("Automatic return to one worker", settled, 1100, 15)
            report["scaleInObservedAt"] = self.series[-1]["timestamp"]
            report["peakWorkers"] = max(s["running"] for s in self.series)
            report["scaleResponseSeconds"] = next(s["seconds"] for s in self.series if s["running"] > 1)
            report["desiredResponseSeconds"] = next(s["seconds"] for s in self.series if s["desired"] > 1)
            records = self.scaler.describe_scaling_activities(**self.resource, MaxResults=50)
            activities = [
                {
                    "start": a["StartTime"].isoformat(),
                    "status": a["StatusCode"],
                    "description": a["Description"].replace(self.account, "<account>"),
                    "cause": a["Cause"].replace(self.account, "<account>"),
                }
                for a in records["ScalingActivities"]
                if a["StartTime"] >= datetime.fromisoformat(self.meta["start"])
            ]
            save(self.out / "scaling.json", activities)
            save(self.out / "result.json", report)
        wait_for(
            "Previous queue idle",
            lambda: all(
                int(v) == 0
                for k, v in self.attributes(self.url).items()
                if k.startswith("ApproximateNumberOfMessages")
            ),
            100,
            6,
        )
        print("PASS", self.case, timestamp())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", choices=CASES, nargs="+", required=True)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--threads", type=int, default=25, choices=range(1, 33))
    parser.add_argument("--replay", action="store_true", help="LT-09 after LT-01 only")
    parser.add_argument("--run-live", required=True, action="store_true")
    args = parser.parse_args()
    check(
        len(set(args.cases)) == len(args.cases) and len({CASES[k][1] for k in args.cases}) == 1,
        "Use one mode, no repeated runs",
    )
    for case in args.cases:
        run = Experiment(case, args)
        try:
            run.run_case(args.replay and case == "LT-01")
        except Exception as error:
            save(
                run.out / "interrupted.json",
                dict(error=type(error).__name__, at=timestamp(), batch=run.batch),
            )
            raise
