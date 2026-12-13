"""Offline integrity and cross-source checks. Never rewrites an experiment."""

import csv
import hashlib
import json
import math
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

EVIDENCE = Path(__file__).resolve().parents[1] / "docs" / "evidence"
RUN = EVIDENCE / "phase-7"
# Public archive after identifier redaction. Original manifest is in the historical audit.
SIGNATURE = "7007310d25494d4f8c65c8b13b8a1a99f8f715e419f1a03d76ae0a70162cd1d4"


def require(condition, description):
    if not condition:
        raise ValueError(description)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def diff(end, start):
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def main():
    historical = {
        p.relative_to(EVIDENCE.parents[1]).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in EVIDENCE.rglob("*")
        if p.is_file() and re.match(r"phase-[1-7](?:-|$)", p.relative_to(EVIDENCE).parts[0])
    }
    signature = hashlib.sha256(json.dumps(historical, sort_keys=True).encode()).hexdigest()
    print("Phase 1-7 archive", len(historical), "files, SHA256 of path/hash manifest", signature)
    require(signature == SIGNATURE, "Historical files or line endings differ from the audited snapshot")
    summary = read(RUN / "summary.json")
    logs = read(RUN / "insights.json")
    cloudwatch = read(RUN / "cloudwatch.json")
    seen: set[str] = set()
    totals: Counter[str] = Counter()
    require(set(summary) == {f"LT-{n:02d}" for n in range(1, 9)}, "Wrong case set")
    for case, result in sorted(summary.items()):
        directory = RUN / case
        require(all(result[k] == v for k, v in read(directory / "result.json").items()), case)
        uploads = rows(directory / "uploads.csv")
        jobs = rows(directory / "jobs.csv")
        samples = rows(directory / "samples.csv")
        identities = {hashlib.sha256(r["key"].encode()).hexdigest() for r in uploads}
        require(
            all(not r["error"] and r["key"].startswith(f"uploads/{result['batch']}/") for r in uploads),
            case + " upload error or prefix",
        )
        require(
            len(identities) == len(uploads) == len(jobs) == result["expected"]
            and identities == {j["imageId"] for j in jobs}
            and not seen.intersection(identities),
            case + " identity mismatch",
        )
        seen.update(identities)
        status = Counter(r["status"] for r in jobs)
        require(
            status == Counter(COMPLETED=result["successful"], FAILED=result["failed"]),
            case + " terminal count",
        )
        totals.update(status)
        success = [r for r in jobs if r["status"] == "COMPLETED"]
        workers = Counter(r["workerId"] for r in success)
        counts = {
            r["workerId"]: int(r["processed"]) for r in logs["completions"] if r["batchId"] == result["batch"]
        }
        require(workers == counts == result["workers"], case + " logs vs metadata")
        latencies = sorted(int(r["conversionMs"]) for r in success)
        for name, percentile in (("p50", 0.50), ("p95", 0.95)):
            require(
                latencies[math.ceil(percentile * len(success)) - 1] == result["conversionMs"][name],
                case + " " + name,
            )
        duration = diff(max(j["terminal"] for j in jobs), result["start"])
        require(round(duration, 3) == result["durationSeconds"], case + " elapsed")
        require(sum(int(j["attempts"]) - 1 for j in jobs) == result["retries"], case + " retries")
        print(
            case,
            dict(status),
            "workers",
            len(workers),
            "seconds",
            duration,
            "conversion P50/P95 ms",
            result["conversionMs"]["p50"],
            result["conversionMs"]["p95"],
        )
        if result["mode"] == "auto":
            activity = sorted(read(directory / "scaling.json"), key=lambda r: r["start"])
            require(all(r["status"] == "Successful" for r in activity), case + " scaling status")
            require(
                [r["description"] for r in activity]
                == [f"Setting desired count to {n}." for n in [5, 4, 3, 2, 1]],
                case + " decisions",
            )
            require(
                samples[0]["running"] == samples[-1]["running"] == "1"
                and max(int(s["running"]) for s in samples) == 5
                and len(workers) == 5,
                case + " observed capacity",
            )
            alarm = min(
                t
                for t, v in cloudwatch["transitions"]["pixelflow-dev-backlog"].items()
                if v == "ALARM" and 0 < diff(t, result["start"]) < duration
            )
            running = next(s["timestamp"] for s in samples if int(s["running"]) > 1)
            print(
                "  observed seconds",
                dict(
                    start_to_alarm=diff(alarm, result["start"]),
                    alarm_to_policy=diff(activity[0]["start"], alarm),
                    policy_to_running_sample=diff(running, activity[0]["start"]),
                    terminal_to_one=diff(samples[-1]["timestamp"], result["terminal"]),
                ),
            )
    for field in ("datasetSHA256", "workerDigest", "concurrency", "delaySeconds"):
        require(len({summary[c][field] for c in ("LT-03", "LT-04", "LT-05")}) == 1, field)
    replay = read(RUN / "LT-01/LT-09.json")
    events = read(RUN / "LT-01/duplicate-events.json")
    require(
        len(replay) == 3
        and {(e["imageId"], e["messageId"]) for e in replay}
        == {(e["imageId"], e["messageId"]) for e in events if e["event"] == "duplicate_completed"},
        "Replay evidence",
    )
    require(
        len(logs["failures"]) == 10 and all(int(r["attempts"]) == 3 for r in logs["failures"]),
        "Attempt counts",
    )
    require(totals == Counter(COMPLETED=7100, FAILED=10), "Unexpected final count")
    print("PASS", len(seen), "unique IDs,", dict(totals), "and 3 matched replays")


if __name__ == "__main__":
    main()
