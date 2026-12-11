# Stage 3 — Graph and electrical-signature analysis

All 17 figures are in `reports/graphs/` at 200 dpi. They are built from `dataset/processed/clean_dataset.csv` (13,872 trainable rows, 578 recordings).

## How to read the time-series figures

Each thin line is one **original recording** plotted against seconds since its own first sample (0–211 s). Recordings are never concatenated into a single timeline and no resampling or interpolation was applied, so steps and plateaus are genuine 5 s-sampled behaviour. The bold black line is the median across recordings of that category and is only a visual guide — not a resampled signal.

## Harmonic figures

Figures 13–14 plot the measured odd harmonic columns (`ih3…ih29`, `vh3…vh29`) — harmonic **order** on the x-axis, not frequency, and no FFT is computed. The left panel shows the median absolute magnitude, the right panel the same spectrum normalised to its own sum so the *shape* (relative harmonic signature) can be compared across loads. As established in Stage 1 these magnitudes are internally consistent but of unverified absolute scale, and `current_thd` / `voltage_thd` are harmonic vector norms, not THD percentages — so figures 13–15 must be read as relative signatures.

## Which features separate the loads

Variance explained by appliance category (η², 0–1) for the Config-A quantities:

| Feature | η² (between-class variance share) |
|---|---|
| `active_power_w` | 0.802 |
| `current_a` | 0.774 |
| `apparent_power_va` | 0.770 |
| `reactive_power_var` | 0.755 |
| `voltage_thd` | 0.231 |
| `power_factor` | 0.216 |
| `current_thd` | 0.175 |
| `voltage_v` | 0.000 |

The strongest single discriminators are **`active_power_w`, `current_a`, `apparent_power_va`** — the four power-family quantities, which are strongly collinear with each other (figure 11) and therefore carry largely the same information. `voltage_v` explains no class variance at all, which is expected because it is fixed by the test condition, not by the load.

Concretely, the separation works like this:
- **Active power level** splits the data into three tiers: standby/Sleep loads (< 20 W), mid-power electronics (20–200 W: CPU, laptop, monitor, printer idle, switch) and high-power heating or projection (> 300 W: kettle, projector). This is visible in figures 3, 7 and 9.
- **Power factor** is the axis that splits *within* a tier: the kettle and most projector rows sit near unity (PF > 0.9), while standby states of CPU, laptop, monitor and printer sit at very low PF (0.1–0.4). Its global η² is only 0.216 because each class spans both its on-state and its standby state, which bracket almost the whole PF range — the feature is useful after the power tier is known, not on its own. Figures 8 and 10 show this clearly.
- **Reactive power** behaves like PF but is not a transform of it: S includes harmonics while Q is fundamental (Stage 1). It separates the low-PF standby cluster from the near-unity resistive loads.
- **Current** is almost perfectly collinear with active power at constant voltage (figure 11), so it adds nothing beyond P as a class cue; its real value is as a consistency check and as the denominator for harmonic ratios.
- **Voltage** is *not* a discriminator (η² ≈ 0.00): it encodes the 200/210/220/230 V test condition. Keep it as an operating-condition input and a robustness test, never as a class cue.
- **Harmonic norms** (`current_thd`, `voltage_thd`) carry modest global signal (η² ≈ 0.18–0.23); 

## Redundancy inside Config B

Figure 11 shows a block of voltage-harmonic columns (`vh3…vh29`) that are almost perfectly correlated with each other (r > 0.9) and with `voltage_thd`; `power_factor` is strongly negatively correlated with current/apparent/reactive power, because the low-PF rows are exactly the low-power standby rows. Config B therefore contains far fewer independent dimensions than its 36 columns suggest. When training on Config B, expect strong multicollinearity: use regularised models, tree ensembles, or the PCA view in figure 16 (Config B needs 36 components to explain what Config A explains with 6, and PC1 drops from 69 % to 36 % of variance because the harmonic block adds many correlated, low-variance directions). This is a property of the features, not evidence that Config B is more informative.

## Which categories overlap

Pairwise distance between class centroids in standardised Config-A space (larger = more separable):

| Pair | distance |
|---|---|
| CPU ↔ Monitor | 0.12 |
| Laptop ↔ Network switch | 0.16 |
| CPU ↔ Laptop | 0.38 |
| Printer ↔ Projector | 0.39 |
| Laptop ↔ Monitor | 0.45 |
| CPU ↔ Network switch | 0.51 |

Nearest-centroid assignment (a descriptive check of signature overlap, **not** the trained model):

| true \ nearest | CPU | Kettle | Laptop | Monitor | Network switch | Printer | Projector |
|---|---|---|---|---|---|---|---|
| **CPU** | 166 | 0 | 289 | 638 | 577 | 153 | 97 |
| **Kettle** | 0 | 791 | 0 | 0 | 0 | 97 | 72 |
| **Laptop** | 57 | 0 | 991 | 478 | 1875 | 0 | 127 |
| **Monitor** | 100 | 0 | 737 | 730 | 1055 | 42 | 0 |
| **Network switch** | 96 | 0 | 105 | 133 | 615 | 0 | 11 |
| **Printer** | 5 | 2 | 133 | 262 | 693 | 772 | 53 |
| **Projector** | 3 | 0 | 56 | 243 | 658 | 0 | 960 |

The overlapping groups that matter for a real deployment:

- **CPU ↔ Monitor (centroid distance 0.12, the closest pair)** — the two mid-power classes genuinely overlap: 638 of 1,920 CPU rows and 737 of 2,880 monitor rows are nearest to the *other* centroid. Their standby states also collapse into the zero-current/low-PF corner of figures 7 and 8, together with laptop and printer standby.
- **Laptop ↔ Network switch (0.16)** — 1,875 of 3,840 laptop rows (all of them the `sl` standby state) sit closer to the switch centroid than to the laptop's own, because a sleeping laptop and an idle network switch are both small, steady, low-PF loads. This is the single largest confusion in the table and the main reason a snapshot-only Config-A model will struggle.
- **Printer ↔ Projector (0.39)** — both draw several hundred watts intermittently (printer fuser heating, projector lamp). Their peaks overlap in figure 9, but the projector's on-state is a stable plateau while the printer's is spiky — only the time-series view (figure 3) exposes that.
- **Kettle** is by far the most separable class: 791 of 960 rows are assigned to their own centroid (~82 %), driven by the highest active power, near-unity PF and a distinctive harmonic shape (figures 9, 10, 13). It should be essentially perfect from Config A alone.
- **Network switch as an attractor** — 577 CPU, 1,055 monitor, 693 printer and 658 projector rows are nearest to the switch centroid. This is not because switches look like projectors at full power, but because every class contributes standby rows to the same tiny-P/low-PF region and the switch centroid sits closest to it. State-aware features or per-state models will help far more than adding more harmonics.

## Signature profiles

`reports/signature_profiles.csv` holds median/mean/std of the six Config-A quantities, the two harmonic norms and the 3rd/5th/7th current harmonics for **every appliance category × operating state** combination (13 combinations). Figure 17 renders those medians as a heatmap. The on/sleep contrast inside a category is usually larger than the contrast between categories, which is why state-aware modelling (or at least retaining state-diverse training rows) matters.

## Caveats carried over from Stages 1–2

- 22 duplicate-export recordings were excluded from these plots (see Stage 2).
- Zero-current standby rows are included; they are real and make the standby cluster dense.
- Harmonic magnitudes and THD columns have unverified absolute scale; Config B results must be reported as relative-signature performance.
