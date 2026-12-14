"""Operator-only telemetry. Preserve missing and delayed CloudWatch data."""

from datetime import UTC, datetime, timedelta

from botocore.exceptions import BotoCoreError, ClientError

from .contracts import iso, require


class Monitoring:
    def __init__(
        self,
        sqs,
        ecs,
        cloudwatch,
        queue,
        dlq,
        cluster,
        service,
        environment,
        scaling=None,
        *,
        alarm_prefix="",
    ):
        self.sqs, self.ecs, self.cw, self.scaling = sqs, ecs, cloudwatch, scaling
        self.queue, self.dlq = queue, dlq
        self.cluster, self.service, self.environment = cluster, service, environment
        self.alarm_prefix = alarm_prefix

    def capacity(self):
        result = self.ecs.describe_services(cluster=self.cluster, services=[self.service])
        require(not result.get("failures") and len(result["services"]) == 1, 503, "SERVICE_UNAVAILABLE")
        service = result["services"][0]
        return {
            "running": service["runningCount"],
            "desired": service["desiredCount"],
            "pending": service["pendingCount"],
        }

    def autoscaling(self):
        if self.scaling is None:
            return {}, []
        resource_id = f"service/{self.cluster}/{self.service}"
        targets = self.scaling.describe_scalable_targets(
            ServiceNamespace="ecs",
            ResourceIds=[resource_id],
            ScalableDimension="ecs:service:DesiredCount",
        ).get("ScalableTargets", [])
        bounds = {}
        if targets:
            bounds = {"min": targets[0]["MinCapacity"], "max": targets[0]["MaxCapacity"]}
        activities = self.scaling.describe_scaling_activities(
            ServiceNamespace="ecs",
            ResourceId=resource_id,
            ScalableDimension="ecs:service:DesiredCount",
            MaxResults=15,
        ).get("ScalingActivities", [])
        events = []
        for item in activities:
            entry = {
                "id": item["ActivityId"],
                "startedAt": iso(item["StartTime"].timestamp()),
                "statusCode": item["StatusCode"],
                "description": item["Description"],
                "cause": item.get("Cause", ""),
            }
            if item.get("EndTime") is not None:
                entry["endedAt"] = iso(item["EndTime"].timestamp())
            events.append(entry)
        return bounds, events

    def snapshot(self, now):
        capacity = self.capacity()
        bounds, scaling_events = self.autoscaling()
        capacity.update(bounds)
        visible = "ApproximateNumberOfMessages"
        busy = "ApproximateNumberOfMessagesNotVisible"
        main = self.sqs.get_queue_attributes(QueueUrl=self.queue, AttributeNames=[visible, busy])[
            "Attributes"
        ]
        dead = self.sqs.get_queue_attributes(QueueUrl=self.dlq, AttributeNames=[visible])["Attributes"]
        dims = {"ClusterName": self.cluster, "ServiceName": self.service}
        queue = {"QueueName": self.queue.rsplit("/", 1)[-1]}
        custom = f"PixelFlow/{self.environment}"
        definitions = {
            "cpuPercent": ("AWS/ECS", "CPUUtilization", dims, "Average"),
            "memoryPercent": ("AWS/ECS", "MemoryUtilization", dims, "Average"),
            "runningTasks": ("ECS/ContainerInsights", "RunningTaskCount", dims, "Maximum"),
            "desiredTasks": ("ECS/ContainerInsights", "DesiredTaskCount", dims, "Maximum"),
            "visible": ("AWS/SQS", "ApproximateNumberOfMessagesVisible", queue, "Maximum"),
            "oldestSeconds": ("AWS/SQS", "ApproximateAgeOfOldestMessage", queue, "Maximum"),
            "imagesPerMinute": (custom, "ImagesProcessed", {}, "Sum"),
            "failedAttempts": (custom, "ProcessingErrors", {}, "Sum"),
            "processingP95Ms": (custom, "ProcessingTimeMs", {}, "p95"),
        }
        extended_definitions: dict[str, tuple[str, str, dict[str, str], str]] = {
            "retries": (custom, "Retries", {}, "Sum"),
            "duplicateEvents": (custom, "DuplicateEvents", {}, "Sum"),
            "leaseConflicts": (custom, "LeaseConflicts", {}, "Sum"),
            "leaseRecoveries": (custom, "LeaseRecoveries", {}, "Sum"),
            "workerInterruptions": (custom, "WorkerInterruptions", {}, "Sum"),
            "compressionSavedBytes": (custom, "CompressionSavedBytes", {}, "Sum"),
        }
        queries = []
        for identity, (ns, metric, dimensions, stat) in {**definitions, **extended_definitions}.items():
            spec = {
                "Namespace": ns,
                "MetricName": metric,
                "Dimensions": [{"Name": name, "Value": value} for name, value in dimensions.items()],
            }
            queries.append({"Id": identity, "MetricStat": {"Metric": spec, "Period": 60, "Stat": stat}})
        end = datetime.fromtimestamp(now, UTC).replace(second=0, microsecond=0)
        result = self.cw.get_metric_data(
            StartTime=end - timedelta(minutes=30),
            EndTime=end,
            MetricDataQueries=queries,
            ScanBy="TimestampAscending",
        )
        series: dict[str, dict[str, object]] = {
            name: {"state": "missing", "points": []} for name in definitions
        }
        totals: dict[str, float] = {name: 0.0 for name in extended_definitions}
        for metric in result["MetricDataResults"]:
            pairs = sorted(zip(metric["Timestamps"], metric["Values"], strict=True))
            if metric["Id"] in extended_definitions:
                totals[metric["Id"]] = sum(value for _, value in pairs)
                continue
            points = [{"at": iso(t.timestamp()), "value": value} for t, value in pairs]
            if metric["StatusCode"] != "Complete" or result.get("NextToken"):
                state = "partial"
            elif not points:
                state = "missing"
            else:
                state = "stale" if now - pairs[-1][0].timestamp() > 300 else "current"
            series[metric["Id"]] = {"state": state, "points": points}
        alarms = []
        if self.alarm_prefix and hasattr(self.cw, "describe_alarms"):
            try:
                raw_alarms = self.cw.describe_alarms(AlarmNamePrefix=self.alarm_prefix).get(
                    "MetricAlarms", []
                )
                alarms = [
                    {
                        "name": a["AlarmName"],
                        "state": a["StateValue"],
                        "reason": a.get("StateReason", ""),
                        "updatedAt": iso(a["StateUpdatedTimestamp"].timestamp())
                        if a.get("StateUpdatedTimestamp")
                        else iso(now),
                    }
                    for a in raw_alarms[:20]
                ]
            except (BotoCoreError, ClientError, KeyError, AttributeError):
                alarms = []
        return {
            "observedAt": iso(now),
            "capacity": capacity,
            "waiting": int(main[visible]),
            "inFlight": int(main[busy]),
            "dlqVisible": int(dead[visible]),
            "scalingEvents": scaling_events,
            "series": series,
            "reliability": {
                "retries": int(totals["retries"]),
                "duplicateEvents": int(totals["duplicateEvents"]),
                "leaseConflicts": int(totals["leaseConflicts"]),
                "leaseRecoveries": int(totals["leaseRecoveries"]),
                "workerInterruptions": int(totals["workerInterruptions"]),
                "compressionSavedBytes": int(totals["compressionSavedBytes"]),
            },
            "alarms": alarms,
        }
