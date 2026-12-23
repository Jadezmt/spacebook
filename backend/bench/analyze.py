"""Turn bench/results/local/*.json (and results/aws/*.json when present) into graphs and summary.md."""
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

HERE = Path(__file__).resolve().parent
LOCAL, AWS = HERE / "results" / "local", HERE / "results" / "aws"
GRAPHS = HERE / "results" / "graphs"

BEFORE, AFTER, THIRD = "#eb6834", "#2a78d6", "#1baf7a"
INK, MUTED, GRID, SURFACE = "#1f2328", "#6b7280", "#e5e7eb", "#fcfcfb"

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "text.color": INK,
    "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "axes.titlesize": 11, "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False,
})


def load(folder: Path, name: str):
    path = folder / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else None


def save(figure, name: str) -> None:
    GRAPHS.mkdir(parents=True, exist_ok=True)
    figure.tight_layout()
    figure.savefig(GRAPHS / f"{name}.png", dpi=160)
    plt.close(figure)


def label_bars(axis, bars, texts) -> None:
    for bar, text in zip(bars, texts):
        axis.annotate(text, (bar.get_x() + bar.get_width() / 2, bar.get_height()), ha="center", va="bottom",
                      xytext=(0, 3), textcoords="offset points", fontsize=9, color=INK)


def contention(data) -> list:
    free, taken = data["free"], data["taken"]
    rounds, clients = free["before"]["rounds"], free["before"]["clients"]

    figure, axis = plt.subplots(figsize=(5.6, 3.6))
    accepted = [rounds + free[k]["extra_bookings"] for k in ("before", "read_transaction")]
    bars = axis.bar(["before\n(read, then write)", "after\n(conditional transaction)"], accepted,
                    color=[BEFORE, AFTER], width=0.5)
    label_bars(axis, bars, [f"{v:,}" for v in accepted])
    axis.axhline(rounds, color=MUTED, linewidth=1, linestyle=(0, (4, 3)))
    axis.annotate(f"correct: {rounds}", (1.42, rounds), ha="right", va="bottom", fontsize=9, color=MUTED,
                  xytext=(0, 3), textcoords="offset points")
    axis.set_ylabel("bookings accepted")
    axis.set_title(f"{rounds} free slots, {clients} simultaneous requests for each")
    axis.grid(axis="x", visible=False)
    save(figure, "double_booking")

    figure, axes = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True)
    order = [("before", "before", BEFORE), ("transaction", "transaction only", AFTER),
             ("read_transaction", "read, then transaction", THIRD)]
    for axis, (situation, title) in zip(axes, (("free", "slot is free: one request wins"),
                                               ("taken", "slot already taken: all refused"))):
        for offset, (key, label, colour) in enumerate(order):
            values = [data[situation][key]["latency"][p] for p in ("p50_ms", "p95_ms", "p99_ms")]
            positions = [x + (offset - 1) * 0.26 for x in range(3)]
            bars = axis.bar(positions, values, width=0.24, color=colour, label=label)
            label_bars(axis, bars, [f"{v:.0f}" for v in values])
        axis.set_xticks(range(3), ["median", "95th percentile", "99th percentile"])
        axis.set_title(title)
        axis.grid(axis="x", visible=False)
    axes[0].set_ylabel("response time (ms)")
    axes[0].legend(loc="upper left")
    save(figure, "contention_latency")

    rows = ["| situation | implementation | accepted / expected | median | p95 | p99 | transactions tried |",
            "|---|---|---|---|---|---|---|"]
    for situation, expected in (("free", rounds), ("taken", 0)):
        for key, label, _ in order:
            r = data[situation][key]
            rows.append(f"| slot {situation} | {label} | {expected + r['extra_bookings']:,} / {expected} | "
                        f"{r['latency']['p50_ms']:.0f} ms | {r['latency']['p95_ms']:.0f} ms | "
                        f"{r['latency']['p99_ms']:.0f} ms | {r['transactions']['attempts']:,} |")
    return rows


def history(data) -> list:
    sizes = data["sizes"]
    figure, axes = plt.subplots(1, 2, figsize=(9, 3.6))
    for axis, key, title, unit in (
        (axes[0], lambda r: r["latency"]["p50_ms"], "Time to book a free slot (median)", "ms"),
        (axes[1], lambda r: r["read_units_per_request"], "Read capacity per booking request", "read units"),
    ):
        for name, label, colour in (("before", "before", BEFORE), ("after", "after", AFTER)):
            values = [key(r) for r in data[name]]
            axis.plot(sizes, values, color=colour, linewidth=2, marker="o", markersize=5, label=label)
            axis.annotate(f"{values[-1]:.0f}" if values[-1] >= 10 else f"{values[-1]:.1f}", (sizes[-1], values[-1]),
                          xytext=(6, 0), textcoords="offset points", va="center", fontsize=9, color=INK)
        axis.set_title(title)
        axis.set_xlabel("past bookings of the room")
        axis.set_ylabel(unit)
        axis.set_xlim(-300, sizes[-1] * 1.09)
    axes[0].legend(loc="upper left")
    save(figure, "history")

    rows = ["| past bookings of the room | before: median | before: read units | after: median | after: read units |",
            "|---|---|---|---|---|"]
    for size, b, a in zip(sizes, data["before"], data["after"]):
        rows.append(f"| {size:,} | {b['latency']['p50_ms']:.1f} ms | {b['read_units_per_request']:.1f} | "
                    f"{a['latency']['p50_ms']:.1f} ms | {a['read_units_per_request']:.1f} |")
    return rows


def analytics(data) -> list:
    dimensions = sorted(data["before"]["error"])
    figure, axis = plt.subplots(figsize=(7.4, 3.6))
    for offset, (name, colour) in enumerate((("before", BEFORE), ("after", AFTER))):
        values = [-data[name]["error"][d] for d in dimensions]
        positions = [x + (offset - 0.5) * 0.38 for x in range(len(dimensions))]
        bars = axis.bar(positions, values, width=0.36, color=colour, label=name)
        label_bars(axis, bars, [str(v) for v in values])
    axis.set_xticks(range(len(dimensions)), [d.lower() for d in dimensions], fontsize=8)
    axis.set_ylim(0, max(-e for e in data["before"]["error"].values()) * 1.15)
    axis.set_ylabel("events missing from the counter")
    axis.set_title(f"Counter error after {data['before']['events']:,} events with injected faults")
    axis.grid(axis="x", visible=False)
    axis.legend(loc="upper left")
    save(figure, "analytics_faults")

    rows = ["| implementation | counters wrong | worst error | dead-lettered messages | function invocations |",
            "|---|---|---|---|---|"]
    for name in ("before", "after"):
        r = data[name]
        rows.append(f"| {name} | {r['dimensions_wrong']} of {len(dimensions)} | {r['worst_error']} of {r['events']:,} | "
                    f"{r['delivery']['dead_lettered']} | {r['delivery']['invocations']} |")
    return rows


def read_cost(data) -> list:
    rows_in = data["rows"]
    figure, axis = plt.subplots(figsize=(6.4, 3.6))
    sizes = [r["bookings"] for r in rows_in]
    for key, label, colour, above in (("scan_read_units", "scan the Bookings table", BEFORE, True),
                                      ("dashboard_read_units", "read the aggregates", AFTER, False)):
        values = [r[key] for r in rows_in]
        axis.plot(sizes, values, color=colour, linewidth=2, marker="o", markersize=5, label=label)
        for size, value in zip(sizes, values):
            axis.annotate(f"{value:.0f}", (size, value), xytext=(0, 7 if above else -13),
                          textcoords="offset points", ha="center", fontsize=9, color=INK)
    axis.set_ylim(-45, max(r["scan_read_units"] for r in rows_in) * 1.12)
    axis.set_xlabel("bookings in the system")
    axis.set_ylabel("read units for one dashboard load")
    axis.set_title("Cost of loading the analytics dashboard")
    axis.legend(loc="upper left")
    save(figure, "read_cost")

    rows = ["| bookings | scan | aggregates | saving | old no-show job, read units per day |", "|---|---|---|---|---|"]
    for r in rows_in:
        rows.append(f"| {r['bookings']:,} | {r['scan_read_units']:.1f} | {r['dashboard_read_units']:.1f} | "
                    f"{r['saving_percent']:.1f}% | {r['old_noshow_job_read_units_per_day']:,} |")
    return rows


def aws_section() -> list:
    lines = []
    checks = load(AWS, "checks")
    if checks:
        c = checks["contention"]
        lines += [f"* **Contention** ({c['clients']} simultaneous requests x {c['rounds']} slots): "
                  f"{c['rounds_with_exactly_one_winner']} of {c['rounds']} slots had exactly one winner and exactly one "
                  f"booking holding them afterwards; statuses {c['statuses']}; "
                  f"{c['requests_refused_by_the_platform']:,} requests were refused by the platform before reaching "
                  f"the function and sent again with their key; median {c['latency_ms']['p50']} ms, "
                  f"p95 {c['latency_ms']['p95']} ms, p99 {c['latency_ms']['p99']} ms."]
        i = checks["idempotency"]
        lines += [f"* **Idempotency** (one request sent 10 times at once, {i['trials']} trials): "
                  f"{i['trials_with_one_booking_returned_to_all']} of {i['trials']} trials returned the same single "
                  f"booking to all ten; statuses {i['statuses']}."]
        w = checks["waitlist"]
        if w.get("cancel_to_offer_ms"):
            lines += [f"* **Waitlist**: from cancelling to the offer being visible to the next person, median "
                      f"{w['cancel_to_offer_ms']['median']} ms, max {w['cancel_to_offer_ms']['max']} ms "
                      f"({w['offers_seen']} of {w['repeats']} offers seen)."]
    for path in sorted(AWS.rglob("release*.json")):
        report = json.loads(path.read_text()).get("release", {})
        seconds = report.get("seconds_after_deadline")
        if seconds:
            lines += [f"* **No-show release** (`{path.relative_to(AWS)}`): {report['released']} of {report['bookings']} "
                      f"bookings released, {seconds['min']:.0f} to {seconds['max']:.0f} s after their deadline "
                      f"(median {seconds['median']:.0f} s)."]
    return lines


if __name__ == "__main__":
    sections = [("Simultaneous requests for one slot", contention, "contention"),
                ("Booking as a room's history grows", history, "history"),
                ("Dashboard counters under faults", analytics, "analytics_faults"),
                ("Read capacity", read_cost, "read_cost")]
    out = ["# Results", "", "Generated by `python -m bench.analyze` from the JSON files next to this one.", ""]
    for title, render, name in sections:
        data = load(LOCAL, name)
        if data:
            out += [f"## {title}", ""] + render(data) + [""]
    live = aws_section()
    if live:
        out += ["## On AWS", ""] + live + [""]
    (HERE / "results" / "summary.md").write_text("\n".join(out))
    print("\n".join(out))
