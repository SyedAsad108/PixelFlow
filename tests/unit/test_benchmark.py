import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest

spec = importlib.util.spec_from_file_location(
    "benchmark", Path(__file__).resolve().parents[2] / "load-testing/benchmark.py"
)
assert spec is not None and spec.loader is not None
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
report_spec = importlib.util.spec_from_file_location(
    "report", Path(__file__).resolve().parents[2] / "load-testing/report.py"
)
assert report_spec is not None and report_spec.loader is not None
report = importlib.util.module_from_spec(report_spec)
report_spec.loader.exec_module(report)


def test_comparison_checks_and_speedup():
    runs = {
        case: dict(
            datasetSHA256="abc",
            workerDigest="release",
            expected=1000,
            successful=1000,
            concurrency=25,
            delaySeconds=0,
            uploadFailures=0,
            durationSeconds=duration,
        )
        for case, duration in zip(("LT-03", "LT-04", "LT-05"), (100, 80, 25))
    }
    _, automatic, five = report.compare(runs)
    assert automatic["speedup"] == 1.25 and five["timeReductionPct"] == 75
    automatic["datasetSHA256"] = "different"
    with pytest.raises(ValueError, match="datasetSHA256"):
        report.compare(runs)


def test_percentiles_and_mixed_status():
    assert bench.stats(list(range(100, 0, -1))) == {"mean": 50.5, "p50": 50, "p95": 95, "max": 100}
    meta = dict(start="2026-01-01T00:00:00Z", expected=2)
    base = dict(
        started="2026-01-01T00:00:01Z",
        terminal="2026-01-01T00:00:04Z",
        workerId="a",
        waitMs=100,
        endToEndMs=3100,
    )
    jobs = [
        dict(**base, attempts=1, conversionMs=55, status="COMPLETED"),
        dict(**base, attempts=3, conversionMs=None, status="FAILED"),
    ]
    samples = [dict(running=1, seconds=0, waiting=2), dict(running=3, seconds=2, waiting=0)]
    result = bench.summarize(meta, jobs, samples)
    assert result["durationSeconds"] == 4 and result["activeSeconds"] == 3
    assert result["workers"] == {"a": 1}
    assert result["peakWorkers"] == 3 and result["scaleResponseSeconds"] == 2
    assert result["successPercent"] == 50 and result["retries"] == 2
    assert result["imagesPerSecond"] == 0.25
    assert result["conversionMs"]["p95"] == 55


def test_duplicate_event_on_later_page(tmp_path):
    run = bench.Experiment.__new__(bench.Experiment)
    run.logs = Mock()
    run.logs.get_paginator.return_value.paginate.return_value = [
        {"events": []},
        {"events": [{"message": '{"messageId":"msg"}'}]},
    ]
    run.worker = Mock()
    run.worker.jobs.get.return_value = {"status": "COMPLETED"}
    run.out, run.cfg, run.batch = tmp_path, {"log_group": "test"}, "batch"
    run.meta = {"start": "2026-01-01T00:00:00Z"}
    run.verify_replay({"key": {"status": "COMPLETED"}}, [{"imageId": "id", "key": "key", "messageId": "msg"}])
    assert (tmp_path / "duplicate-events.json").exists()


def test_no_cleanup_on_mismatched_output():
    run = bench.Experiment.__new__(bench.Experiment)
    run.expected, run.prefix = {"uploads/test/good"}, "uploads/test/"
    with pytest.raises(RuntimeError, match="manifest"):
        run.cleanup_owned({"wrong": {"status": "COMPLETED", "thumbnailKey": "unrelated"}})
