"""Build a reproducible offline report from measured runs, using only the standard library."""

import argparse
import csv
import json
import math
from collections import defaultdict
from datetime import datetime
from html import escape
from pathlib import Path

COLORS = ["#147c77", "#2559ad", "#b34720"]
NAMES = {"one": "One worker", "auto": "Auto 1–5", "five": "Five workers"}


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def compare(runs):
    trio = [runs[k] for k in ("LT-03", "LT-04", "LT-05")]
    for key in ("datasetSHA256", "workerDigest", "expected", "concurrency", "delaySeconds"):
        if len({r[key] for r in trio}) != 1:
            raise ValueError(f"Different {key}, comparison refused")
    if any(r["successful"] != 1000 or r["delaySeconds"] or r["uploadFailures"] for r in trio):
        raise ValueError("Comparison needs three complete, undelayed runs")
    base = trio[0]["durationSeconds"]
    for r in trio:
        r["speedup"] = round(base / r["durationSeconds"], 3)
        r["timeReductionPct"] = round(100 * (1 - r["durationSeconds"] / base), 2)
    return trio


def save_summary(path, runs):
    (path / "summary.json").write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8")
    flat = []
    for r in runs.values():
        row = {k: v for k, v in r.items() if not isinstance(v, dict)}
        row["distinctWorkers"] = len(r["workers"])
        for field in ("conversionMs", "firstAttemptWaitMs", "endToEndMs"):
            row.update({field + "_" + k: v for k, v in r[field].items()})
        flat.append(row)
    with (path / "summary.csv").open("w", newline="", encoding="utf-8") as stream:
        columns = list(dict.fromkeys(k for row in flat for k in row))
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(flat)


def bars(title, data, unit):
    maximum = max(v for _, v in data) or 1
    result = f"<article><h3>{title}</h3>"
    for n, (name, value) in enumerate(data):
        width = value / maximum * 100
        result += (
            f'<div class="bar"><span>{name}</span><div><i style="width:{width:.2f}%;'
            f'background:{COLORS[n % 3]}"></i></div><b>{value:,.2f} {unit}</b></div>'
        )
    return result + "</article>"


def timeline(path, case, r):
    rows = read_csv(path / case / "samples.csv")
    limit = float(rows[-1]["seconds"])
    ymax = max(100, math.ceil(r["peakQueue"] / 100) * 100)

    def x(t):
        return 62 + 772 * t / limit

    svg = ['<svg viewBox="0 0 860 310" role="img" aria-label="Sampled queue and worker counts over time">']
    for i in range(6):
        t = limit * i / 5
        svg.append(
            f'<path d="M{x(t)} 15V270" stroke="#e2e9ee"/><text text-anchor="middle" '
            f'x="{x(t)}" y="291">{round(t)}s</text>'
        )
    for y, cap, ticks in ((140, ymax, 2), (270, 5, 5)):
        for i in range(ticks + 1):
            h = y - i * 110 / ticks
            svg.append(
                f'<path d="M62 {h}H834" stroke="#dce4e8"/><text x="54" y="{h + 4}" '
                f'text-anchor="end">{round(cap * i / ticks)}</text>'
            )
    for i, (field, cap, y) in enumerate((("waiting", ymax, 140), ("desired", 5, 270), ("running", 5, 270))):
        points: list[str] = []
        for row in rows:
            a = x(float(row["seconds"]))
            b = y - int(row[field]) / cap * 110
            points.append(f"M{a:.2f} {b:.2f}" if not points else f"H{a:.2f}V{b:.2f}")
        dash = 'stroke-dasharray="6 4"' if i == 1 else ""
        svg.append(
            f'<path d="{"".join(points)}" stroke="{COLORS[i]}" stroke-width="2.6" fill="none" {dash}/>'
        )
    svg.append("</svg>")
    count = escape(", ".join(f"{w} · {n}" for w, n in sorted(r["workers"].items())))
    return (
        f"<article><h3>{case} · {r['expected']:,} uploads</h3>"
        '<div class="legend">Waiting messages <span>Desired tasks</span> <em>Running tasks</em></div>'
        + "".join(svg)
        + f"<p>First extra running task at {r['scaleResponseSeconds']} s. "
        f"Last job at {r['durationSeconds']:.1f} s. Final observation at {limit:.1f} s.</p>"
        f"<details><summary>Completions per worker</summary><p>{count}</p></details>"
        f'<p><a href="{case}/samples.csv">Samples</a> · <a href="{case}/scaling.json">AWS scaling history</a>'
        f' · <a href="{case}/cloudwatch/chart-6.png">CloudWatch task counts</a></p></article>'
    )


def rates(path, case):
    # Match completions with consecutive samples of unchanged running count.
    # Omit transition intervals and time after the last successful job.
    rows = read_csv(path / case / "samples.csv")
    stamps = [
        datetime.fromisoformat(r["terminal"])
        for r in read_csv(path / case / "jobs.csv")
        if r["status"] == "COMPLETED"
    ]
    seconds: dict[int, float] = defaultdict(float)
    counts: dict[int, int] = defaultdict(int)
    for a, b in zip(rows, rows[1:]):
        n = int(a["running"])
        start = datetime.fromisoformat(a["timestamp"])
        end = min(datetime.fromisoformat(b["timestamp"]), max(stamps))
        if end <= start or not n or n != int(b["running"]):
            continue
        seconds[n] += (end - start).total_seconds()
        counts[n] += sum(start < t <= end for t in stamps)
    return [(f"{n} running", counts[n] / s) for n, s in sorted(seconds.items())]


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f2f5f7;color:#142c42;font:16px/1.5 system-ui,sans-serif}
main{max-width:1380px;margin:auto;padding:30px 4vw}header{background:#102942;padding:32px;border-radius:17px;color:#fff}
h1{font-size:clamp(1.8rem,4vw,3.25rem);letter-spacing:-.04em;line-height:1.1;margin:.35em 0}
small{font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:#77ddcf}
h2{letter-spacing:-.02em;margin:1.7em 0 .35em}h3{margin:.2em 0 1em;font-size:1.08em}
p{max-width:80ch;margin:.6em 0}a{color:#2058a4;text-underline-offset:.16em}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:18px}
article,.scroller{background:white;border:1px solid #dae3e8;border-radius:15px;padding:20px;min-width:0;overflow:auto}
.bar{display:grid;grid-template-columns:105px minmax(60px,1fr) 102px;align-items:center;font-size:.9em;gap:8px;margin:12px 0}
.bar div{background:#f2f5f7;border-radius:3px}.bar b{text-align:right;font-variant-numeric:tabular-nums}
i{display:block;height:18px;border-radius:3px}svg{width:100%;min-width:490px}text{fill:#4d6476;font:14px system-ui}
.legend{color:#147c77;font-size:.85em;font-weight:700}.legend span{color:#2559ad;margin:0 1em}.legend em{color:#b34720;font-style:normal}
table{border-collapse:collapse;width:100%;white-space:nowrap;font-size:.9em;font-variant-numeric:tabular-nums}
th,td{padding:12px 8px;text-align:right;border-bottom:1px solid #dce4eb}th:first-child,td:first-child{text-align:left}
th{color:#475d76;background:#f8fafb}summary{cursor:pointer;color:#2058a4}details{margin:1em 0}
article p{font-size:.92em;color:#405569}tr:hover{background:#f4f9fd}
@media(max-width:950px){.grid{grid-template-columns:1fr}main{padding:15px}}
@media print{article,.scroller{break-inside:avoid}header{background:white;color:#132c42}svg{min-width:0}}
"""


def render(path):
    runs = {p.parent.name: json.loads(p.read_text()) for p in sorted(path.glob("LT-*/result.json"))}
    trio = compare(runs)
    save_summary(path, runs)
    parts = [
        f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>PixelFlow · Fargate benchmark</title>
<style>{STYLE}</style></head><body><main><header><small>PixelFlow / Mumbai / {trio[0]["start"][:10]}</small>
<h1>How fast does the queue drain?</h1>
<p>Three runs, the same 1,000 textured JPEGs and {trio[0]["concurrency"]} upload threads. Each Fargate task had 0.25 vCPU and 512 MiB. Artificial delay was zero.</p></header>
<h2>One worker versus automatic and fixed capacity</h2>
<p>Elapsed time includes uploads. For each comparison the clock stops at the last terminal job, before scale-in. Each mode was run once.</p><section class="grid">"""
    ]
    for field, label, unit in (
        ("durationSeconds", "Batch duration", "s"),
        ("imagesPerSecond", "Completed images per second", "/s"),
    ):
        parts.append(bars(label, [(NAMES[r["mode"]], r[field]) for r in trio], unit))
    parts.append(
        '</section><div class="scroller"><table><thead><tr><th>Mode</th><th>Speedup</th>'
        "<th>Time saved</th><th>First extra worker</th><th>P95 queue wait</th>"
        "<th>P95 end to end</th></tr></thead><tbody>"
    )
    for r in trio:
        response = f"{r['scaleResponseSeconds']:.1f} s" if r["scaleResponseSeconds"] else "—"
        parts.append(
            f"<tr><td>{NAMES[r['mode']]}</td><td>{r['speedup']:.2f}×</td>"
            f"<td>{r['timeReductionPct']:.1f}%</td><td>{response}</td>"
            f"<td>{r['firstAttemptWaitMs']['p95'] / 1000:.1f} s</td>"
            f"<td>{r['endToEndMs']['p95'] / 1000:.1f} s</td></tr>"
        )
    parts.append(
        "</tbody></table></div><h2>Scale-out and return to one task</h2>"
        "<p>The upper plot shows approximate visible messages. The lower plot tracks ECS task counts. "
        "Samples are held until the next observation. Times are seconds since each run started.</p>"
        '<section class="grid">'
    )
    for case in ("LT-04", "LT-06"):
        parts.append(timeline(path, case, runs[case]))
    parts.append(bars("Throughput by running tasks · LT-06", rates(path, "LT-06"), "/s"))
    parts.append(
        bars(
            "P95 conversion latency · successes",
            [(k, r["conversionMs"]["p95"]) for k, r in runs.items()],
            "ms",
        )
    )
    parts.append(
        "</section><p>Throughput by task count uses completions between adjacent samples with the same running count, up to the last successful job. Short intervals can be noisy.</p>"
        '<h2>All direct S3 workloads</h2><div class="scroller"><table><thead><tr>'
        "<th>Run</th><th>Mode</th><th>Uploads</th><th>Completed</th><th>Failed</th>"
        "<th>Retries</th><th>Upload s</th><th>Total s</th><th>Peak queue</th>"
        "<th>Peak tasks</th><th>Est. USD</th></tr></thead><tbody>"
    )
    for key, r in runs.items():
        parts.append(
            f'<tr><td><a href="{key}/result.json">{key}</a></td><td>{NAMES[r["mode"]]}</td>'
            f"<td>{r['uploads']}</td><td>{r['successful']}</td><td>{r['failed']}</td>"
            f"<td>{r['retries']}</td><td>{r['uploadSeconds']:.1f}</td><td>{r['durationSeconds']:.1f}</td>"
            f"<td>{r['peakQueue']}</td><td>{r['peakWorkers']}</td><td>{r['estimatedMarginalUSD']:.4f}</td></tr>"
        )
    parts.append("""</tbody></table></div>
<p>LT-07 includes a supervised worker stop. LT-08 includes ten corrupt uploads and terminal DLQ reconciliation. LT-09 replayed three events from LT-01 without new uploads. Costs exclude shared monitoring and idle time.</p>
<p><a href="summary.csv">Summary CSV</a> · <a href="summary.json">Full metrics</a> · <a href="cloudwatch.json">CloudWatch</a> · <a href="insights.json">Worker counts</a> · <a href="LT-01/duplicate-events.json">Replay evidence</a></p>
</main></body></html>""")
    (path / "index.html").write_text("\n".join(parts), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    render(parser.parse_args().out)
