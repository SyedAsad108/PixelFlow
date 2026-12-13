"""Read back the deployed Phase 6 dashboard and query a bounded test window."""

import argparse
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from typing import Any

import boto3

from tests.integration.sqs_worker_flow import check
from tests.integration.ecs_service_e2e import wait_for


def read_charts(cw, cluster, start, end):
    dashboard = json.loads(cw.get_dashboard(DashboardName=cluster)["DashboardBody"])
    charts = [w["properties"] for w in dashboard["widgets"] if w["type"] == "metric"]
    check(len(charts) == 9, "Expected nine charts")
    queries: list[dict[str, Any]] = []
    labels = {}
    for chart in charts:
        for namespace, name, *params in chart["metrics"]:
            props = params.pop() if params and isinstance(params[-1], dict) else {}
            stat = props.get("stat", chart["stat"])
            dims = [dict(Name=k, Value=v) for k, v in zip(params[::2], params[1::2], strict=True)]
            metric = dict(Namespace=namespace, MetricName=name, Dimensions=dims)
            key = "m" + str(len(queries))
            labels[key] = "/".join([namespace, *(d["Value"] for d in dims), name, stat])
            queries.append(dict(Id=key, MetricStat=dict(Metric=metric, Period=60, Stat=stat)))
    response = cw.get_metric_data(
        MetricDataQueries=queries, StartTime=start, EndTime=end, ScanBy="TimestampAscending"
    )
    check("NextToken" not in response, "Use a shorter interval")
    values = {}
    for r in response["MetricDataResults"]:
        check(r["StatusCode"] == "Complete", r["Id"])
        values[labels[r["Id"]]] = {t.isoformat(): v for t, v in zip(r["Timestamps"], r["Values"])}
    alarms = cw.describe_alarms(AlarmNamePrefix=cluster + "-")["MetricAlarms"]
    states = {a["AlarmName"]: a["StateValue"] for a in alarms}
    check(len(states) == 5 and all(not a["AlarmActions"] for a in alarms), "Check alarms")
    history = {}
    for name in states:
        changes = cw.describe_alarm_history(
            AlarmName=name, HistoryItemType="StateUpdate", StartDate=start, EndDate=end
        )["AlarmHistoryItems"]
        history[name] = {
            h["Timestamp"].isoformat(): json.loads(h["HistoryData"])["newState"]["stateValue"]
            for h in changes
        }
    return dict(metrics=values, alarms=states, transitions=history)


def export_widgets(cw, cluster, start, end, directory):
    """Save native CloudWatch charts for the viva before removing the dashboard."""
    directory.mkdir(parents=True, exist_ok=True)
    body = json.loads(cw.get_dashboard(DashboardName=cluster)["DashboardBody"])
    charts = [w["properties"] for w in body["widgets"] if w["type"] == "metric"]
    for n, chart in enumerate(charts, 1):
        widget = dict(
            chart,
            start=start.isoformat().replace("+00:00", "Z"),
            end=end.replace(microsecond=0).isoformat().replace("+00:00", "Z"),
            width=770,
            height=400,
            timezone="+0530",
        )
        response = cw.get_metric_widget_image(MetricWidget=json.dumps(widget))
        (directory / f"chart-{n}.png").write_bytes(response["MetricWidgetImage"])


def run_query(logs, group, query, start, end):
    request = logs.start_query(
        logGroupName=group, queryString=query, startTime=int(start.timestamp()), endTime=int(end.timestamp())
    )

    def finished():
        result = logs.get_query_results(queryId=request["queryId"])
        if result["status"] in {"Scheduled", "Running"}:
            return None
        check(result["status"] == "Complete", result["status"])
        return result

    response = wait_for("Logs Insights query", finished, 65, 1)
    return [{c["field"]: c["value"] for c in row if c["field"] != "@ptr"} for row in response["results"]]


def insights(logs, cluster, batch, start, end):
    group = f"/ecs/{cluster}-worker"
    saved = logs.describe_query_definitions(queryDefinitionNamePrefix=cluster)
    definitions = {
        q["name"].split("/")[-1]: q["queryString"]
        for q in saved["queryDefinitions"]
        if q["name"].startswith(cluster + "/") and q["logGroupNames"] == [group]
    }
    check(len(definitions) == 7, "Expected seven saved queries for this group")
    result: dict[str, list[dict[str, str]]] = {}
    for name in ("workers", "latency", "throughput", "activity", "retries", "failures", "image"):
        query = definitions[name]
        if name == "image":
            check(result["failures"], "No failure events in this window yet")
            query = query.replace("REPLACE_IMAGE_ID", result["failures"][0]["imageId"])
        result[name] = run_query(logs, group, f'filter batchId = "{batch}" | ' + query, start, end)
    return result


def verify(report, baseline):
    q = report["queries"]
    check(
        len(q["workers"]) == 1
        and int(q["workers"][0]["processed"]) == 100
        and float(q["latency"][0]["p95Ms"]) >= 0
        and float(q["latency"][0]["avgMs"]) >= 0,
        "Incomplete latency or worker counts",
    )
    check(
        len(q["failures"]) == 6
        and len(q["retries"]) == 2
        and len(q["image"]) >= 3
        and all(int(r["lastAttempt"]) == 3 and int(r["events"]) == 3 for r in q["retries"])
        and all(r["error"] == "INVALID_IMAGE" for r in q["failures"]),
        "Missing failure evidence",
    )
    for name in ("throughput", "activity"):
        check(sum(int(row["imagesPerMinute"]) for row in q[name]) == 100, f"Unexpected {name} count")
    metrics = report["metrics"]
    check(len(metrics) == 15 and all(metrics.values()), "Missing dashboard data")

    def series(name):
        return next(v.values() for k, v in metrics.items() if name in k)

    check(
        max(series("jobs/ApproximateNumberOfMessagesVisible")) >= 100
        and max(series("NotVisible")) >= 1
        and max(series("OldestMessage")) > 0
        and max(series("dlq/ApproximateNumberOfMessagesVisible")) >= baseline + 2,
        "Check queue observations",
    )
    check(
        all(
            max(series(s)) > 0
            for s in (
                "CPUUtilization",
                "MemoryUtilization",
                "RunningTaskCount",
                "DesiredTaskCount",
                "NumberOfMessagesSent",
                "NumberOfMessagesReceived",
                "NumberOfMessagesDeleted",
            )
        ),
        "Check SQS and ECS metrics",
    )
    check(
        sum(series("ImagesProcessed")) == 100 and sum(series("ProcessingErrors")) == 6,
        "Check ingestion delay or overlapping runs",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--start", required=True, type=datetime.fromisoformat)
    parser.add_argument("--baseline", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--charts", type=Path, help="Export nine CloudWatch PNG charts")
    parser.add_argument("--metrics-only", action="store_true", help="Preview during ingestion")
    args = parser.parse_args()
    start = args.start.replace(second=0, microsecond=0)
    end = min(datetime.now(UTC), start + timedelta(hours=1))
    check(re.fullmatch("phase6-[0-9a-f]{32}", args.batch) and start < end, "Invalid run or date")
    region, cluster = "ap-south-1", "pixelflow-dev"
    cw = boto3.client("cloudwatch", region_name=region)
    report = dict(
        batch=args.batch,
        start=start.isoformat(),
        end=end.isoformat(),
        dlqBaseline=args.baseline,
        **read_charts(cw, cluster, start, end),
    )
    for key, points in report["metrics"].items():
        print(
            key,
            "samples",
            len(points),
            "max",
            max(points.values(), default=None),
            "sum" if key.endswith("Sum") else "",
            sum(points.values()) if key.endswith("Sum") else "",
        )
    print(report["alarms"])
    if not args.metrics_only:
        report["queries"] = insights(
            boto3.client("logs", region_name=region), cluster, args.batch, start, end
        )
        print(report["queries"]["workers"])
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if not args.metrics_only:
        verify(report, args.baseline)
        print("PASS CloudWatch dashboard metrics, alarms and seven Logs Insights queries")
        if args.charts:
            export_widgets(cw, cluster, start, end, args.charts)
