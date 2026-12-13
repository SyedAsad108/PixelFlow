"""Export service metrics and scaling evidence for completed direct-S3 runs."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import boto3

from benchmark import CloudChecks, check, save
from tests.integration.cloudwatch import export_widgets, read_charts, run_query


def capture(path):
    c = CloudChecks()
    check(c.cluster == "pixelflow-dev" and c.service == "pixelflow-dev-worker"
          and c.logs.meta.region_name == "ap-south-1", "Unexpected environment")
    cw = boto3.client("cloudwatch", region_name="ap-south-1")
    runs = [json.loads(p.read_text()) for p in sorted(path.glob("LT-*/result.json"))]
    check(runs, "No completed runs")
    first = min(datetime.fromisoformat(r["start"]) for r in runs).replace(second=0, microsecond=0)
    last = min(datetime.now(UTC), max(datetime.fromisoformat(r.get("scaleInObservedAt", r["terminal"]))
                                      for r in runs) + timedelta(minutes=3))
    # The Phase 6 reader checks that no scaling actions remain in this fixed phase.
    report = read_charts(cw, c.cluster, first, last)
    save(path / "cloudwatch.json", report)
    for r in runs:
        if r["mode"] != "auto":
            continue
        start = datetime.fromisoformat(r["start"]).replace(second=0, microsecond=0)
        end = datetime.fromisoformat(r["scaleInObservedAt"]) + timedelta(minutes=1)
        export_widgets(cw, c.cluster, start, end, path / r["case"] / "cloudwatch")
    details = {}
    for name, q in {
        "completions": 'filter event = "thumbnail_written" and batchId like /^p7-/ '
                       '| stats count(*) as processed, avg(processingTimeMs) as avgMs, '
                       'pct(processingTimeMs,95) as p95Ms by batchId, workerId',
        "protection": 'filter event = "task_protection" or event = "protection_unavailable" '
                      '| stats count(*) as events by workerId, event, enabled',
        "failures": 'filter event = "record_failed" and batchId like /^p7-/ '
                    '| stats count(*) as attempts by batchId, imageId, error',
        "shutdown": 'fields @timestamp, workerId, event, failedMessages '
                    '| filter event = "worker_stopped" | sort @timestamp asc',
    }.items():
        details[name] = run_query(c.logs, c.cfg["log_group"], q, first, last)
    save(path / "insights.json", details)
    for r in runs:
        observed = {line["workerId"]: int(line["processed"]) for line in details["completions"]
                    if line["batchId"] == r["batch"]}
        check(observed == r["workers"], f"Check logs ingestion or worker totals for {r['case']}")
        print(r["case"], "DynamoDB and CloudWatch agree on", sum(observed.values()), "jobs")
    print("Metric series", len(report["metrics"]), "protection summaries", len(details["protection"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    capture(parser.parse_args().out)
