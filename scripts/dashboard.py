"""
scripts/dashboard.py — Live terminal dashboard (Part E: +10 bonus points).

Shows real-time store metrics updating live as events flow from the pipeline.
Uses the `rich` library for a clean terminal UI.

Usage:
    python scripts/dashboard.py                          # default store
    python scripts/dashboard.py --store STORE_BLR_002
    python scripts/dashboard.py --url http://localhost:8000

Requirements: pip install rich httpx
"""
from __future__ import annotations

import argparse
import sys
import os
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import httpx
    from rich.columns import Columns
    from rich.console import Console
    from rich.layout import Layout
    from rich.live import Live
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich import box
except ImportError:
    print("Install dashboard deps: pip install rich httpx")
    sys.exit(1)


def _fetch(client: httpx.Client, url: str) -> dict | None:
    try:
        resp = client.get(url, timeout=5.0)
        if resp.status_code == 200:
            return resp.json()
    except Exception:
        pass
    return None


def _metrics_panel(data: dict | None) -> Panel:
    if not data:
        return Panel("[red]API unavailable[/red]", title="Store Metrics")

    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="bold white")

    uv = data.get("unique_visitors", 0)
    cr = data.get("conversion_rate", 0)
    dwell = data.get("avg_dwell_ms", 0)
    dwell_min = dwell / 60000 if dwell else 0
    queue = data.get("queue_depth_current", 0)
    abandon = data.get("abandonment_rate", 0)
    txns = data.get("total_transactions", 0)
    peak = data.get("peak_hour", "N/A")

    cr_color = "green" if cr > 0.2 else "yellow" if cr > 0.1 else "red"
    queue_color = "red" if queue > 8 else "yellow" if queue > 4 else "green"

    table.add_row("Unique Visitors", f"{uv:,}")
    table.add_row("Conversion Rate", f"[{cr_color}]{cr:.1%}[/{cr_color}]")
    table.add_row("Avg Dwell Time", f"{dwell_min:.1f} min")
    table.add_row("Queue Depth", f"[{queue_color}]{queue}[/{queue_color}]")
    table.add_row("Abandonment Rate", f"{abandon:.1%}")
    table.add_row("POS Transactions", f"{txns}")
    table.add_row("Peak Hour", peak)

    return Panel(table, title="[bold cyan]Store Metrics[/bold cyan]", border_style="cyan")


def _funnel_panel(data: dict | None) -> Panel:
    if not data or "stages" not in data:
        return Panel("[red]No funnel data[/red]", title="Customer Funnel")

    table = Table(box=box.SIMPLE_HEAVY, padding=(0, 1))
    table.add_column("Stage", style="white")
    table.add_column("Count", justify="right", style="bold")
    table.add_column("Drop-off", justify="right")
    table.add_column("Bar", min_width=20)

    stages = data["stages"]
    for i, stage in enumerate(stages):
        name = stage["name"].replace("_", " ").title()
        count = stage["count"]
        pct = stage["pct"]

        bar_len = int(pct * 20)
        bar = "█" * bar_len + "░" * (20 - bar_len)

        if pct > 0.6:
            pct_color = "green"
        elif pct > 0.3:
            pct_color = "yellow"
        else:
            pct_color = "red"

        table.add_row(name, str(count), f"[{pct_color}]{pct:.0%}[/{pct_color}]", f"[{pct_color}]{bar}[/{pct_color}]")

    return Panel(table, title="[bold green]Customer Funnel[/bold green]", border_style="green")


def _heatmap_panel(data: dict | None) -> Panel:
    if not data or "zones" not in data:
        return Panel("[red]No heatmap data[/red]", title="Zone Heatmap")

    table = Table(box=box.SIMPLE, padding=(0, 1))
    table.add_column("Zone", style="white")
    table.add_column("Visits", justify="right")
    table.add_column("Avg Dwell", justify="right")
    table.add_column("Heat", min_width=15)

    for zone in data["zones"]:
        score = zone.get("score", 0)
        bar_len = int(score / 100 * 15)
        bar = "█" * bar_len + "░" * (15 - bar_len)
        color = "red" if score > 70 else "yellow" if score > 40 else "blue"
        dwell_s = zone["avg_dwell_ms"] / 1000 if zone["avg_dwell_ms"] else 0
        table.add_row(
            zone["zone_id"],
            str(zone["visit_frequency"]),
            f"{dwell_s:.0f}s",
            f"[{color}]{bar}[/{color}]",
        )

    return Panel(table, title="[bold yellow]Zone Heatmap[/bold yellow]", border_style="yellow")


def _anomalies_panel(data: dict | None) -> Panel:
    if not data or not data.get("anomalies"):
        return Panel("[green]No active anomalies[/green]", title="Anomalies")

    lines = []
    for a in data["anomalies"][:5]:
        sev = a["severity"]
        color = "red" if sev == "CRITICAL" else "yellow" if sev == "WARN" else "blue"
        lines.append(f"[{color}][{sev}][/{color}] {a['type']}: {a['description'][:60]}")
        lines.append(f"  → {a['suggested_action'][:70]}")
        lines.append("")

    return Panel("\n".join(lines) or "[green]No anomalies[/green]",
                 title="[bold red]Anomalies[/bold red]", border_style="red")


def _health_bar(health: dict | None, store_id: str) -> Text:
    if not health:
        return Text("● API OFFLINE", style="bold red")

    store_status = next(
        (s for s in health.get("stores", []) if s["store_id"] == store_id),
        None,
    )
    if not store_status:
        return Text(f"● {store_id}: NO DATA", style="bold yellow")

    status = store_status["status"]
    lag = store_status.get("lag_seconds")
    lag_str = f"  lag: {lag:.0f}s" if lag else ""

    if status == "OK":
        return Text(f"● {store_id}: LIVE{lag_str}", style="bold green")
    elif status == "STALE_FEED":
        return Text(f"● {store_id}: STALE FEED{lag_str}", style="bold yellow")
    else:
        return Text(f"● {store_id}: {status}{lag_str}", style="bold red")


def run_dashboard(base_url: str, store_id: str, refresh_secs: float = 2.0) -> None:
    console = Console()

    with httpx.Client(base_url=base_url) as client:
        with Live(console=console, refresh_per_second=1, screen=True) as live:
            while True:
                metrics = _fetch(client, f"/stores/{store_id}/metrics")
                funnel  = _fetch(client, f"/stores/{store_id}/funnel")
                heatmap = _fetch(client, f"/stores/{store_id}/heatmap")
                anomaly = _fetch(client, f"/stores/{store_id}/anomalies")
                health  = _fetch(client, "/health")

                now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                status_bar = _health_bar(health, store_id)

                layout = Layout()
                layout.split_column(
                    Layout(name="header", size=3),
                    Layout(name="top", size=14),
                    Layout(name="bottom"),
                )
                layout["top"].split_row(
                    Layout(name="metrics"),
                    Layout(name="funnel"),
                )
                layout["bottom"].split_row(
                    Layout(name="heatmap"),
                    Layout(name="anomalies"),
                )

                layout["header"].update(
                    Panel(
                        Text.assemble(
                            "  Store Intelligence System  |  ",
                            status_bar,
                            f"  |  Updated: {now}  |  Refresh: {refresh_secs}s",
                        ),
                        border_style="dim",
                    )
                )
                layout["metrics"].update(_metrics_panel(metrics))
                layout["funnel"].update(_funnel_panel(funnel))
                layout["heatmap"].update(_heatmap_panel(heatmap))
                layout["anomalies"].update(_anomalies_panel(anomaly))

                live.update(layout)
                time.sleep(refresh_secs)


def main() -> None:
    parser = argparse.ArgumentParser(description="Store Intelligence Live Dashboard")
    parser.add_argument("--url", default="http://localhost:8000", help="API base URL")
    parser.add_argument("--store", default="STORE_BLR_002", help="Store ID to display")
    parser.add_argument("--refresh", type=float, default=2.0, help="Refresh interval (seconds)")
    args = parser.parse_args()

    print(f"Connecting to {args.url} — store {args.store}")
    print("Press Ctrl+C to exit")
    try:
        run_dashboard(args.url, args.store, args.refresh)
    except KeyboardInterrupt:
        print("\nDashboard stopped.")


if __name__ == "__main__":
    main()
