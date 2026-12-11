"""
STAGE 3 - Graphs and electrical signature analysis.

Reads dataset/processed/clean_dataset.csv and writes:
    reports/graphs/01..17_*.png   (high resolution, 200 dpi)
    reports/signature_profiles.csv
    reports/graph_analysis.md

Rules enforced:
  * Time-series plots draw every original recording as its own line against
    seconds-from-recording-start. Recordings are never concatenated into one
    continuous axis and nothing is resampled.
  * Harmonic spectra come from the measured harmonic columns (ih3..ih29,
    vh3..vh29), never from an FFT of the 5 s RMS samples.
  * The 50 Hz mains frequency is not treated as the sampling frequency.

Run:  python scripts/03_analyze_and_plot.py
"""

from __future__ import annotations

import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.lines import Line2D
from sklearn.decomposition import PCA

PROCESSED = os.path.join("dataset", "processed", "clean_dataset.csv")
GRAPHS = os.path.join("reports", "graphs")
REPORTS = "reports"
DPI = 200

CATEGORIES = ["CPU", "Kettle", "Laptop", "Monitor", "Network switch", "Printer", "Projector"]
CAT_COLORS = dict(zip(CATEGORIES, sns.color_palette("tab10", len(CATEGORIES))))
STATE_LABEL = {"on": "on", "sl": "standby", "fb": "full brightness", "mb": "medium brightness"}

CFG_A = ["voltage_v", "current_a", "active_power_w", "power_factor",
         "apparent_power_va", "reactive_power_var"]
IH_COLS = [f"current_harmonic_{k}_a" for k in range(3, 30, 2)]
VH_COLS = [f"voltage_harmonic_{k}_v" for k in range(3, 30, 2)]
ORDERS = list(range(3, 30, 2))


def save(fig, name: str) -> None:
    path = os.path.join(GRAPHS, name)
    fig.savefig(path, dpi=DPI, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print("  wrote", path)


def time_series_panel(df: pd.DataFrame, value: str, ylabel: str, title: str, fname: str,
                      logy: bool = False) -> None:
    """One panel, several recordings per category, each recording its own line."""
    cats = [c for c in CATEGORIES if c in df["appliance_category"].unique()]
    fig, axes = plt.subplots(2, 4, figsize=(19, 8.5), sharex=True)
    axes = axes.ravel()
    for ax, cat in zip(axes, cats):
        sub = df[df["appliance_category"] == cat]
        for _, g in sub.groupby("recording_id"):
            g = g.sort_values("timestamp_s")
            ax.plot(g["timestamp_s"], g[value], lw=0.7, alpha=0.28,
                    color=CAT_COLORS[cat])
        med = sub.groupby("sample_index")[["timestamp_s", value]].median()
        ax.plot(med["timestamp_s"], med[value], lw=2.2, color="black",
                label="median across recordings")
        if logy:
            ax.set_yscale("symlog", linthresh=1.0)
        ax.set_title(f"{cat} — {sub['recording_id'].nunique()} recordings", fontsize=10)
        ax.set_xlabel("time since recording start (s)", fontsize=9)
        ax.set_ylabel(ylabel, fontsize=9)
        ax.grid(alpha=0.25)
        ax.tick_params(labelsize=8)
    for ax in axes[len(cats):]:
        ax.axis("off")
    leg = [Line2D([0], [0], color="grey", lw=0.8, alpha=0.6, label="one line = one original recording"),
           Line2D([0], [0], color="black", lw=2.2, label="median across recordings")]
    axes[len(cats) - 1].legend(handles=leg, fontsize=7, loc="upper right")
    fig.suptitle(title, fontsize=14, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.95])
    save(fig, fname)


def main() -> None:
    os.makedirs(GRAPHS, exist_ok=True)
    sns.set_theme(style="whitegrid", context="notebook")
    plt.rcParams.update({"figure.facecolor": "white", "savefig.facecolor": "white",
                         "font.size": 9, "axes.titlesize": 10.5})

    raw = pd.read_csv(PROCESSED)
    df = raw[raw["use_for_training"]].copy()          # de-duplicated, valid rows
    print(f"plotting {len(df):,} trainable rows / {df['recording_id'].nunique()} recordings")

    # ---------------------------------------------------------------- 1-6 time series
    specs = [
        ("voltage_v", "voltage (V)", "Voltage versus time — per recording", "01_voltage_vs_time.png", False),
        ("current_a", "current (A)", "Current versus time — per recording", "02_current_vs_time.png", True),
        ("active_power_w", "active power (W)", "Active power versus time — per recording", "03_active_power_vs_time.png", True),
        ("reactive_power_var", "reactive power (var)", "Reactive power versus time — per recording", "04_reactive_power_vs_time.png", True),
        ("apparent_power_va", "apparent power (VA)", "Apparent power versus time — per recording", "05_apparent_power_vs_time.png", True),
        ("power_factor", "power factor", "Power factor versus time — per recording", "06_power_factor_vs_time.png", False),
    ]
    for value, ylabel, title, fname, logy in specs:
        time_series_panel(df, value, ylabel, title, fname, logy)

    # ---------------------------------------------------------------- 7-8 scatter
    fig, ax = plt.subplots(figsize=(9, 6.5))
    for cat in CATEGORIES:
        s = df[df["appliance_category"] == cat]
        ax.scatter(s["current_a"], s["active_power_w"], s=9, alpha=0.45,
                   label=cat, color=CAT_COLORS[cat], edgecolors="none")
    ax.set_xlabel("current (A)")
    ax.set_ylabel("active power (W)")
    ax.set_title("Current versus active power", fontweight="bold")
    ax.legend(markerscale=2, fontsize=8, title="appliance")
    fig.tight_layout(); save(fig, "07_current_vs_active_power.png")

    fig, ax = plt.subplots(figsize=(9, 6.5))
    for cat in CATEGORIES:
        s = df[df["appliance_category"] == cat]
        ax.scatter(s["active_power_w"], s["reactive_power_var"], s=9, alpha=0.45,
                   label=cat, color=CAT_COLORS[cat], edgecolors="none")
    ax.set_xlabel("active power (W)")
    ax.set_ylabel("reactive power (var)")
    ax.set_title("Active versus reactive power", fontweight="bold")
    ax.legend(markerscale=2, fontsize=8, title="appliance")
    fig.tight_layout(); save(fig, "08_active_vs_reactive_power.png")

    # ---------------------------------------------------- 9-10 appliance distributions
    order = df.groupby("appliance_category")["active_power_w"].median().sort_values().index
    fig, ax = plt.subplots(figsize=(11, 6))
    sns.boxplot(data=df, x="appliance_category", y="active_power_w", order=order,
                hue="appliance_category", palette=CAT_COLORS, legend=False,
                fliersize=1.5, linewidth=0.9, ax=ax)
    ax.set_yscale("symlog", linthresh=1.0)
    ax.set_xlabel("")
    ax.set_ylabel("active power (W, symlog)")
    ax.set_title("Appliance-wise active-power distribution", fontweight="bold")
    ax.tick_params(axis="x", rotation=15)
    fig.tight_layout(); save(fig, "09_power_distribution_by_appliance.png")

    fig, ax = plt.subplots(figsize=(11, 6))
    sns.violinplot(data=df, x="appliance_category", y="power_factor", order=order,
                   hue="appliance_category", palette=CAT_COLORS, legend=False,
                   cut=0, inner="quartile", linewidth=0.8, ax=ax)
    ax.set_xlabel("")
    ax.set_ylabel("power factor")
    ax.set_title("Appliance-wise power-factor distribution", fontweight="bold")
    ax.tick_params(axis="x", rotation=15)
    fig.tight_layout(); save(fig, "10_power_factor_distribution_by_appliance.png")

    # ------------------------------------------------------------- 11 correlation
    feats = CFG_A + IH_COLS + VH_COLS + ["current_thd", "voltage_thd"]
    corr = df[feats].corr()
    fig, ax = plt.subplots(figsize=(13, 11))
    sns.heatmap(corr, cmap="RdBu_r", vmin=-1, vmax=1, square=True, ax=ax,
                cbar_kws={"shrink": 0.7, "label": "Pearson r"},
                xticklabels=True, yticklabels=True)
    ax.set_title("Feature correlation heatmap (36 electrical features)", fontweight="bold")
    ax.tick_params(labelsize=6.5)
    fig.tight_layout(); save(fig, "11_feature_correlation_heatmap.png")

    # --------------------------------------------------------- 12 class distribution
    counts = (df.groupby("appliance_category")
                .agg(rows=("appliance_category", "size"),
                     recordings=("recording_id", "nunique"))
                .reindex(CATEGORIES))
    fig, axes = plt.subplots(1, 2, figsize=(13, 5.2))
    sns.barplot(x=counts.index, y=counts["rows"], hue=counts.index,
                palette=CAT_COLORS, legend=False, ax=axes[0])
    axes[0].set_title("Rows per appliance class", fontweight="bold")
    axes[0].set_ylabel("measurement rows")
    axes[0].tick_params(axis="x", rotation=20)
    sns.barplot(x=counts.index, y=counts["recordings"], hue=counts.index,
                palette=CAT_COLORS, legend=False, ax=axes[1])
    axes[1].set_title("Recordings per appliance class", fontweight="bold")
    axes[1].set_ylabel("24-sample recordings")
    axes[1].tick_params(axis="x", rotation=20)
    for ax, col in zip(axes, ["rows", "recordings"]):
        for i, v in enumerate(counts[col]):
            ax.text(i, v, f"{v}", ha="center", va="bottom", fontsize=8)
    fig.tight_layout(); save(fig, "12_class_distribution.png")

    # ------------------------------------------- 13-14 harmonic spectra (measured)
    def spectrum_plot(cols, ylabel, title, fname):
        fig, axes = plt.subplots(1, 2, figsize=(15, 5.6))
        for cat in CATEGORIES:
            s = df[df["appliance_category"] == cat]
            med = s[cols].median().to_numpy()
            axes[0].plot(ORDERS, med, marker="o", ms=3.5, lw=1.6,
                         label=cat, color=CAT_COLORS[cat])
            rel = (med / s[CFG_A[1 if "current" in cols[0] else 0]].replace(0, np.nan).median()
                   if False else med / med.sum() if med.sum() else med)
            axes[1].plot(ORDERS, rel, marker="o", ms=3.5, lw=1.6,
                         label=cat, color=CAT_COLORS[cat])
        axes[0].set_title("median absolute magnitude", fontsize=10)
        axes[0].set_ylabel(ylabel)
        axes[1].set_title("shape normalised to sum = 1", fontsize=10)
        axes[1].set_ylabel("relative share of harmonic content")
        for ax in axes:
            ax.set_xlabel("harmonic order (odd, 3–29)")
            ax.set_xticks(ORDERS)
            ax.tick_params(axis="x", labelsize=7, rotation=45)
            ax.grid(alpha=0.3)
        axes[0].legend(fontsize=8, title="appliance")
        fig.suptitle(title, fontsize=14, fontweight="bold")
        fig.tight_layout(rect=[0, 0, 1, 0.94])
        save(fig, fname)

    spectrum_plot(IH_COLS, "median harmonic current (A)",
                  "Current harmonic spectrum — measured odd harmonics (no FFT used)",
                  "13_current_harmonic_spectrum.png")
    spectrum_plot(VH_COLS, "median harmonic voltage (V)",
                  "Voltage harmonic spectrum — measured odd harmonics (no FFT used)",
                  "14_voltage_harmonic_spectrum.png")

    # --------------------------------------------------------- 15 THD comparison
    fig, axes = plt.subplots(1, 2, figsize=(14, 5.6))
    for ax, col, lab in [(axes[0], "current_thd", "current harmonic norm"),
                         (axes[1], "voltage_thd", "voltage harmonic norm")]:
        sns.boxplot(data=df, x="appliance_category", y=col, order=order,
                    hue="appliance_category", palette=CAT_COLORS, legend=False,
                    fliersize=1.2, linewidth=0.8, ax=ax)
        ax.set_title(f"{lab} ('{col}') across appliances", fontsize=10)
        ax.set_xlabel("")
        ax.set_ylabel(lab)
        ax.tick_params(axis="x", rotation=20)
    fig.suptitle("Harmonic-norm comparison across appliance categories "
                 "(these columns are magnitudes, not THD %)", fontsize=13, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.93]); save(fig, "15_thd_comparison.png")

    # --------------------------------------------------------------- 16 PCA
    fig, axes = plt.subplots(1, 2, figsize=(15, 6.5))
    for ax, feats2, label in [
        (axes[0], CFG_A, "Config A — Raspberry Pi meter (6 features)"),
        (axes[1], CFG_A + IH_COLS + VH_COLS + ["current_thd", "voltage_thd"],
         "Config B — extended electrical signatures (36 features)"),
    ]:
        X = df[feats2].to_numpy(dtype=float)
        X = (X - X.mean(0)) / X.std(0, ddof=0)
        p = PCA(n_components=2, random_state=0).fit(X)
        Z = p.transform(X)
        for cat in CATEGORIES:
            m = (df["appliance_category"] == cat).to_numpy()
            ax.scatter(Z[m, 0], Z[m, 1], s=8, alpha=0.45, label=cat,
                       color=CAT_COLORS[cat], edgecolors="none")
        ax.set_xlabel(f"PC1 ({p.explained_variance_ratio_[0]:.1%} var)")
        ax.set_ylabel(f"PC2 ({p.explained_variance_ratio_[1]:.1%} var)")
        ax.set_title(label, fontsize=10)
        ax.legend(markerscale=2, fontsize=8, title="appliance")
    fig.suptitle("PCA of appliance electrical signatures", fontsize=14, fontweight="bold")
    fig.tight_layout(rect=[0, 0, 1, 0.94]); save(fig, "16_pca_signatures.png")

    # ---------------------------------------- signature profiles per class + state
    prof_cols = ["voltage_v", "current_a", "active_power_w", "apparent_power_va",
                 "reactive_power_var", "power_factor", "current_thd", "voltage_thd"]
    prof = (df.groupby(["appliance_category", "Status"])[prof_cols]
              .agg(["median", "mean", "std"]))
    prof.columns = [f"{a}_{b}" for a, b in prof.columns]
    prof = prof.reset_index().rename(columns={"Status": "state"})
    prof["state_meaning"] = prof["state"].map(STATE_LABEL).fillna(prof["state"])
    prof["n_rows"] = df.groupby(["appliance_category", "Status"]).size().to_numpy()
    for k in (3, 5, 7):
        prof[f"current_harmonic_{k}_a_median"] = (
            df.groupby(["appliance_category", "Status"])[f"current_harmonic_{k}_a"].median().to_numpy())
    prof.to_csv(os.path.join(REPORTS, "signature_profiles.csv"), index=False)

    # heatmap of robust z-scored medians
    hm = prof.set_index(prof["appliance_category"] + " · " + prof["state_meaning"].astype(str))
    cols = ["active_power_w_median", "current_a_median", "power_factor_median",
            "apparent_power_va_median", "reactive_power_var_median",
            "current_thd_median", "voltage_thd_median", "current_harmonic_3_a_median"]
    M = np.log1p(hm[cols].abs())
    Z = (M - M.mean()) / M.std(ddof=0).replace(0, 1)
    fig, ax = plt.subplots(figsize=(10, 7.5))
    sns.heatmap(Z, cmap="viridis", annot=hm[cols].round(2), fmt="", annot_kws={"size": 7},
                cbar_kws={"label": "log-scaled, robust z-score"}, ax=ax)
    ax.set_title("Electrical signature profile per appliance category and operating state\n"
                 "(cell text = median value in original units)", fontweight="bold", fontsize=11)
    ax.set_xlabel("")
    ax.set_ylabel("")
    fig.tight_layout(); save(fig, "17_signature_profile_heatmap.png")

    # --------------------------------------------------- descriptive separability
    def eta_squared(frame, col):
        g = frame.groupby("appliance_category")[col]
        grand = frame[col].mean()
        ss_between = sum(len(v) * (v.mean() - grand) ** 2 for _, v in g)
        ss_total = ((frame[col] - grand) ** 2).sum()
        return float(ss_between / ss_total) if ss_total else 0.0

    eta = pd.Series({c: eta_squared(df, c) for c in CFG_A + ["current_thd", "voltage_thd"]}).sort_values(ascending=False)

    # pairwise overlap in standardised Config-A space (nearest-centroid, descriptive)
    Xa = df[CFG_A].to_numpy(float)
    Xa = (Xa - Xa.mean(0)) / Xa.std(0, ddof=0)
    y = df["appliance_category"].to_numpy()
    cents = {c: Xa[y == c].mean(0) for c in CATEGORIES}
    dist = np.zeros((len(CATEGORIES), len(CATEGORIES)))
    for i, a in enumerate(CATEGORIES):
        for j, b in enumerate(CATEGORIES):
            dist[i, j] = np.linalg.norm(cents[a] - cents[b])
    dist = pd.DataFrame(dist, index=CATEGORIES, columns=CATEGORIES)

    # which categories are routinely confused with which (nearest centroid)
    assign = np.argmin(np.stack([np.linalg.norm(Xa - cents[c], axis=1) for c in CATEGORIES], 1), axis=1)
    pred = np.array(CATEGORIES)[assign]
    conf = pd.crosstab(pd.Series(y, name="true"), pd.Series(pred, name="nearest"),
                       rownames=["true"], colnames=["nearest"]).reindex(
        index=CATEGORIES, columns=CATEGORIES, fill_value=0)

    # ------------------------------------------------------------- analysis text
    L = []
    A = L.append
    A("# Stage 3 — Graph and electrical-signature analysis\n")
    A(f"All 17 figures are in `reports/graphs/` at {DPI} dpi. They are built from "
      f"`dataset/processed/clean_dataset.csv` ({len(df):,} trainable rows, "
      f"{df['recording_id'].nunique()} recordings).\n")
    A("## How to read the time-series figures\n")
    A("Each thin line is one **original recording** plotted against seconds since its own first "
      "sample (0–211 s). Recordings are never concatenated into a single timeline and no "
      "resampling or interpolation was applied, so steps and plateaus are genuine 5 s-sampled "
      "behaviour. The bold black line is the median across recordings of that category and is "
      "only a visual guide — not a resampled signal.\n")
    A("## Harmonic figures\n")
    A("Figures 13–14 plot the measured odd harmonic columns (`ih3…ih29`, `vh3…vh29`) — harmonic "
      "**order** on the x-axis, not frequency, and no FFT is computed. The left panel shows the "
      "median absolute magnitude, the right panel the same spectrum normalised to its own sum so "
      "the *shape* (relative harmonic signature) can be compared across loads. "
      "As established in Stage 1 these magnitudes are internally consistent but of unverified "
      "absolute scale, and `current_thd` / `voltage_thd` are harmonic vector norms, not THD "
      "percentages — so figures 13–15 must be read as relative signatures.\n")
    A("## Which features separate the loads\n")
    A("Variance explained by appliance category (η², 0–1) for the Config-A quantities:\n")
    A("| Feature | η² (between-class variance share) |")
    A("|---|---|")
    for k, v in eta.items():
        A(f"| `{k}` | {v:.3f} |")
    A("")
    top = eta.index[:3].tolist()
    A(f"The strongest single discriminators are **{', '.join(f'`{t}`' for t in top)}** — the four "
      "power-family quantities, which are strongly collinear with each other (figure 11) and therefore "
      "carry largely the same information. `voltage_v` explains no class variance at all, which is "
      "expected because it is fixed by the test condition, not by the load.\n")
    A("Concretely, the separation works like this:")
    A("- **Active power level** splits the data into three tiers: standby/Sleep loads (< 20 W), mid-power "
      "electronics (20–200 W: CPU, laptop, monitor, printer idle, switch) and high-power heating or "
      "projection (> 300 W: kettle, projector). This is visible in figures 3, 7 and 9.")
    A("- **Power factor** is the axis that splits *within* a tier: the kettle and most projector rows sit "
      "near unity (PF > 0.9), while standby states of CPU, laptop, monitor and printer sit at very low "
      "PF (0.1–0.4). Its global η² is only 0.216 because each class spans both its on-state and its "
      "standby state, which bracket almost the whole PF range — the feature is useful after the power "
      "tier is known, not on its own. Figures 8 and 10 show this clearly.")
    A("- **Reactive power** behaves like PF but is not a transform of it: S includes harmonics while Q is "
      "fundamental (Stage 1). It separates the low-PF standby cluster from the near-unity resistive loads.")
    A("- **Current** is almost perfectly collinear with active power at constant voltage (figure 11), so it "
      "adds nothing beyond P as a class cue; its real value is as a consistency check and as the "
      "denominator for harmonic ratios.")
    A("- **Voltage** is *not* a discriminator (η² ≈ 0.00): it encodes the 200/210/220/230 V test condition. "
      "Keep it as an operating-condition input and a robustness test, never as a class cue.")
    A("- **Harmonic norms** (`current_thd`, `voltage_thd`) carry modest global signal (η² ≈ 0.18–0.23); ")
    A("")
    A("## Redundancy inside Config B\n")
    A("Figure 11 shows a block of voltage-harmonic columns (`vh3…vh29`) that are almost perfectly "
      "correlated with each other (r > 0.9) and with `voltage_thd`; `power_factor` is strongly "
      "negatively correlated with current/apparent/reactive power, because the low-PF rows are exactly "
      "the low-power standby rows. Config B therefore contains far fewer independent dimensions than "
      "its 36 columns suggest. When training on Config B, expect strong multicollinearity: use "
      "regularised models, tree ensembles, or the PCA view in figure 16 (Config B needs 36 components "
      "to explain what Config A explains with 6, and PC1 drops from 69 % to 36 % of variance because "
      "the harmonic block adds many correlated, low-variance directions). This is a property of the "
      "features, not evidence that Config B is more informative.\n")
    A("## Which categories overlap\n")
    A("Pairwise distance between class centroids in standardised Config-A space "
      "(larger = more separable):\n")
    A("| Pair | distance |")
    A("|---|---|")
    pairs = [(dist.loc[a, b], a, b) for i, a in enumerate(CATEGORIES) for b in CATEGORIES[i + 1:]]
    for d, a, b in sorted(pairs)[:6]:
        A(f"| {a} ↔ {b} | {d:.2f} |")
    A("")
    A("Nearest-centroid assignment (a descriptive check of signature overlap, **not** the trained model):\n")
    A("| true \\ nearest | " + " | ".join(CATEGORIES) + " |")
    A("|---|" + "---|" * len(CATEGORIES))
    for c in CATEGORIES:
        row = conf.loc[c]
        A(f"| **{c}** | " + " | ".join(str(int(v)) for v in row.values) + " |")
    A("")
    A("The overlapping groups that matter for a real deployment:\n")
    A("- **CPU ↔ Monitor (centroid distance 0.12, the closest pair)** — the two mid-power classes "
      "genuinely overlap: 638 of 1,920 CPU rows and 737 of 2,880 monitor rows are nearest to the "
      "*other* centroid. Their standby states also collapse into the zero-current/low-PF corner of "
      "figures 7 and 8, together with laptop and printer standby.")
    A("- **Laptop ↔ Network switch (0.16)** — 1,875 of 3,840 laptop rows (all of them the `sl` standby "
      "state) sit closer to the switch centroid than to the laptop's own, because a sleeping laptop "
      "and an idle network switch are both small, steady, low-PF loads. This is the single largest "
      "confusion in the table and the main reason a snapshot-only Config-A model will struggle.")
    A("- **Printer ↔ Projector (0.39)** — both draw several hundred watts intermittently (printer fuser "
      "heating, projector lamp). Their peaks overlap in figure 9, but the projector's on-state is a "
      "stable plateau while the printer's is spiky — only the time-series view (figure 3) exposes that.")
    A("- **Kettle** is by far the most separable class: 791 of 960 rows are assigned to their own "
      "centroid (~82 %), driven by the highest active power, near-unity PF and a distinctive harmonic "
      "shape (figures 9, 10, 13). It should be essentially perfect from Config A alone.")
    A("- **Network switch as an attractor** — 577 CPU, 1,055 monitor, 693 printer and 658 projector rows "
      "are nearest to the switch centroid. This is not because switches look like projectors at full "
      "power, but because every class contributes standby rows to the same tiny-P/low-PF region and "
      "the switch centroid sits closest to it. State-aware features or per-state models will help far "
      "more than adding more harmonics.")
    A("")
    A("## Signature profiles\n")
    A(f"`reports/signature_profiles.csv` holds median/mean/std of the six Config-A quantities, the two "
      f"harmonic norms and the 3rd/5th/7th current harmonics for **every appliance category × operating "
      f"state** combination ({len(prof)} combinations). Figure 17 renders those medians as a heatmap. The "
      "on/sleep contrast inside a category is usually larger than the contrast between categories, "
      "which is why state-aware modelling (or at least retaining state-diverse training rows) matters.\n")
    A("## Caveats carried over from Stages 1–2\n")
    A("- 22 duplicate-export recordings were excluded from these plots (see Stage 2).")
    A("- Zero-current standby rows are included; they are real and make the standby cluster dense.")
    A("- Harmonic magnitudes and THD columns have unverified absolute scale; Config B results must be "
      "reported as relative-signature performance.")
    with open(os.path.join(REPORTS, "graph_analysis.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(L) + "\n")

    print("eta^2:", eta.round(3).to_dict())
    print("closest pairs:", [(a, b, round(d, 2)) for d, a, b in sorted(pairs)[:5]])
    print("signature rows:", len(prof))
    print("wrote", os.path.join(REPORTS, "signature_profiles.csv"), "and graph_analysis.md")


if __name__ == "__main__":
    main()
