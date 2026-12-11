"""Stage 3 - remaining diagnostic graphs (delta power, switching events, energy,
sampling interval). The voltage / current / power / harmonics / correlation /
signature graphs already exist as reports/graphs/01..17.

Fan-count and bulb-count scatter plots are intentionally NOT produced: the
dataset has no such labels, and plotting fabricated ones is forbidden.
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "dataset" / "processed" / "train_ready.csv"
OUT = ROOT / "reports" / "graphs"
OUT.mkdir(parents=True, exist_ok=True)
DPI = 170


def save(fig, name: str) -> None:
    fig.savefig(OUT / name, dpi=DPI, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def main() -> None:
    df = pd.read_csv(DATA)
    df = df.sort_values(["recording_id", "sample_index"])

    # 1. Change in active power (switching signatures)
    fig, ax = plt.subplots(2, 1, figsize=(12, 6), sharex=True)
    ax[0].plot(df["timestamp_s"], df["active_power_w"], lw=0.4, color="#1f77b4")
    ax[0].set_ylabel("P (W)")
    ax[0].set_title("Active power and switching transients (all recordings concatenated)")
    ax[1].plot(df["timestamp_s"], df["d_power_w"], lw=0.4, color="#d62728")
    ax[1].set_ylabel("dP (W/sample)")
    ax[1].set_xlabel("time within recording (s)")
    for a in ax:
        a.grid(alpha=0.3)
    fig.tight_layout()
    save(fig, "18_active_power_change.png")

    # 2. Switching events per appliance category
    events = df[df["d_power_w"].abs() > 5]
    counts = events.groupby("appliance_category")["d_power_w"].size().sort_values()
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.barh(counts.index, counts.values, color="#2ca02c")
    ax.set_xlabel("detected switching events (|dP| > 5 W)")
    ax.set_title("Switching events per appliance category")
    ax.grid(axis="x", alpha=0.3)
    fig.tight_layout()
    save(fig, "19_switching_events_by_category.png")

    # 3. Energy accumulation per category (measured timestamps only)
    fig, ax = plt.subplots(figsize=(9, 4.5))
    for cat, g in df.groupby("appliance_category"):
        g = g.sort_values(["recording_id", "sample_index"])
        dt = g.groupby("recording_id")["timestamp_s"].diff().fillna(0).clip(lower=0)
        kwh = (g["active_power_w"] * dt).cumsum() / 3_600_000
        ax.plot(np.arange(len(kwh)), kwh.to_numpy(), lw=1.1, label=cat)
    ax.set_xlabel("sample index (concatenated)")
    ax.set_ylabel("cumulative energy (kWh)")
    ax.set_title("Energy accumulation vs samples")
    ax.legend(fontsize=8)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    save(fig, "20_energy_vs_time.png")

    # 4. Sampling interval verification
    dt = df.groupby("recording_id")["timestamp_s"].diff().dropna()
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.hist(dt, bins=40, color="#9467bd", edgecolor="white")
    ax.set_xlabel("sampling interval (s)")
    ax.set_ylabel("count")
    ax.set_title(f"Sampling interval distribution (median {dt.median():.2f} s)")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    save(fig, "21_sampling_interval_histogram.png")

    # 5. Data availability matrix for required targets
    targets = {
        "appliance_category": True,
        "appliance active power": True,
        "on / standby state": True,
        "fan_count (0-7)": False,
        "bulb_count (0-5)": False,
        "fan_power_w": False,
        "bulb_power_w": False,
        "heater / ac / motor power": False,
        "supply frequency (Hz)": False,
    }
    fig, ax = plt.subplots(figsize=(8, 4.2))
    names = list(targets)[::-1]
    vals = [1 if targets[n] else 0 for n in names]
    ax.barh(names, vals, color=["#2ca02c" if v else "#d62728" for v in vals])
    ax.set_xlim(0, 1.05)
    ax.set_xticks([0, 1], ["not available", "available"])
    ax.set_title("Dataset readiness for requested NILM targets")
    fig.tight_layout()
    save(fig, "22_target_availability.png")

    print("wrote 18-22 to", OUT)


if __name__ == "__main__":
    main()
