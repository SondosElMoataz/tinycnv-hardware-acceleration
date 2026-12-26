# AI-written: Claude Opus 5.5 (claude-opus-5-5). Prompt: "yes write and run" (plots 1, 2, 3, 5 of the subagent report: cycles vs PEs, PE use per layer, bandwidth needed vs built, capacity used vs built; read Timeloop outputs directly, not results.csv)
"""Charts of experiment 02, read straight from the Timeloop outputs in results/<pass>/<layer>/<dataflow>/<array>/...

cycles.png     cycles against PE count per layer and for the whole network; dotted: MACs / PEs (every PE busy)
pe_use.png     share of PEs doing MACs per layer, labelled with the loops spread over the array
bandwidth.png  words/cycle each layer needs (bars) against what the port provides (tick)
capacity.png   words each layer keeps in every memory (bars) against its size (tick)
Passes fixed, rs3 and batch (N=1 only); the quick pass is left out (searches stopped too early).
"""

import re
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

results = Path(__file__).parent / "results"
colors = {"OS": "#257de0", "RS": "#f47230"}
good, bad = "#008a17", "#d03b3b"
plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "axes.titlelocation": "left",
                     "font.size": 9, "axes.edgecolor": "#bbbbbb", "xtick.color": "#666666"})


def stats(path):
    """{level: {(data space or None, key): first number}} from timeloop-mapper.stats.txt."""
    levels, level, space = {}, None, None
    for line in map(str.strip, path.read_text().splitlines()):
        if line.startswith("=== "):
            level, space = line.strip("= "), None
            levels.setdefault(level, {})
        elif line in ("Weights:", "Inputs:", "Outputs:"):
            space = line[:-1]
        elif level and ":" in line:
            key, _, value = (part.strip() for part in line.partition(":"))
            number = re.match(r"-?[\d.]+", value)
            if number:
                levels[level].setdefault((space, key), float(number.group()))
        if line.startswith("Summary Stats"):
            level, space = "Summary", None
            levels.setdefault(level, {})
    return levels


rows = []
for path in results.glob("*/*/*/*/*/**/timeloop-mapper.stats.txt"):
    parts = path.parent.relative_to(results).parts
    run, layer, flow, array = parts[:4]
    if run not in ("fixed", "rs3", "batch") or (run == "batch" and parts[5] != "1"):
        continue
    s = stats(path)
    spatial = re.findall(r"for (\w) in \[0:(\d+)\) \(Spatial-(\w)\)", (path.parent / "timeloop-mapper.map.txt").read_text())
    row = {"layer": layer, "design": f"{flow.upper()} {array}", "flow": flow.upper(),
           "pes": s["MAC"][(None, "Instances")], "macs": s["MAC"][(None, "Computes (total)")],
           "cycles": s["Summary"][(None, "Cycles")], "utilization": s["Summary"][(None, "Utilization")],
           "layout": "  ".join(f"{axis}: " + " ".join(f"{d}{n}" for d, n, a in spatial if a == axis and n != "1")
                               for axis in "YX")}
    for level in ("GLB", "AccBuf", "MainMemory", "PsumRF", "WeightRF", "InputRF"):
        values = s[level]
        for direction in ("Read", "Write"):
            row[f"{level} {direction.lower()} need"] = sum(v for (space, key), v in values.items()
                                                          if space and key == f"{direction} Bandwidth (total)")
            row[f"{level} {direction.lower()} port"] = values.get((None, f"{direction} bandwidth"), np.nan)
        row[f"{level} used"] = max([v for (space, key), v in values.items() if space and key == "Utilized capacity"],
                                   default=0) if level.endswith("RF") else sum(
            v for (space, key), v in values.items() if space and key == "Utilized capacity")
        row[f"{level} size"] = values.get((None, "Size"), np.nan)
    rows.append(row)

# Best search of every layer and design over the passes; only designs with all three layers.
table = pd.DataFrame(rows).sort_values("cycles").drop_duplicates(["layer", "design"])
table = table[table.groupby("design")["layer"].transform("count") == 3]
layers = sorted(table["layer"].unique())
order = table.groupby("design")["cycles"].sum().sort_values().index.tolist()   # fastest first


def mark(ax, best, worst):
    for label in ax.get_yticklabels():
        if label.get_text() in (best, worst):
            label.set_color(good if label.get_text() == best else bad)
            label.set_fontweight("bold")


def tidy_bars(ax, title=None):
    ax.set_yticks(range(len(order)), order)
    ax.tick_params(axis="y", length=0)
    ax.invert_yaxis()
    if title:
        ax.set_title(title, fontweight="bold")


# 1. Cycles against PEs.
network = table.groupby("design").agg(pes=("pes", "first"), cycles=("cycles", "sum"), macs=("macs", "sum"),
                                      flow=("flow", "first")).reset_index()
fig, axes = plt.subplots(1, len(layers) + 1, figsize=(17, 4.6), layout="constrained")
for ax, (name, rows) in zip(axes, [*((layer, table[table["layer"] == layer]) for layer in layers),
                                    ("Whole network (conv1-3)", network)]):
    pes = np.geomspace(rows["pes"].min() / 1.3, rows["pes"].max() * 1.3)
    ax.plot(pes, rows["macs"].iloc[0] / pes, color="#999999", ls=":", lw=1.2)
    ax.scatter(rows["pes"], rows["cycles"], c=rows["flow"].map(colors), s=55, edgecolor="white", zorder=3)
    best, worst = rows.loc[rows["cycles"].idxmin(), "design"], rows.loc[rows["cycles"].idxmax(), "design"]
    for _, r in rows.iterrows():
        color = good if r["design"] == best else bad if r["design"] == worst else "#191919"
        ax.annotate(r["design"], (r["pes"], r["cycles"]), xytext=(5, 3), textcoords="offset points", fontsize=7.5,
                    color=color, fontweight="bold" if color != "#191919" else None)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("PEs")
    ax.set_title(name.capitalize(), fontweight="bold")
axes[0].set_ylabel("cycles")
axes[0].legend([plt.Line2D([], [], marker="o", ls="", color=c) for c in colors.values()] +
               [plt.Line2D([], [], ls=":", color="#999999")], [*colors, "every PE busy"], frameon=False)
fig.savefig(results / "cycles.png", dpi=150)

# 2. PE use per layer.
fig, axes = plt.subplots(1, len(layers), figsize=(17, 0.45 * len(order) + 1.2), sharex=True, layout="constrained")
for ax, layer in zip(axes, layers):
    rows = table[table["layer"] == layer].set_index("design").loc[order]
    ax.barh(range(len(order)), rows["utilization"] * 100, color=rows["flow"].map(colors), height=0.6)
    for i, (_, r) in enumerate(rows.iterrows()):
        ax.text(r["utilization"] * 100 + 1, i, f"{r['utilization']:.0%} = {r['macs'] / r['cycles']:,.0f} of {r['pes']:,.0f} PEs   {r['layout']}", va="center", fontsize=7.5)
    ax.set_xlim(0, 170)
    ax.set_xticks([0, 50, 100], ["0%", "50%", "100%"])
    ax.set_xlabel("PEs doing MACs")
    tidy_bars(ax, layer.capitalize())
    mark(ax, rows["cycles"].idxmin(), rows["cycles"].idxmax())
fig.savefig(results / "pe_use.png", dpi=150)

# 3 and 5: need per layer (bars) against what is built (tick).
layer_colors = dict(zip(layers, ["#257de0", "#f47230", "#00b894"]))


def need_vs_built(panels, unit, name):
    fig, axes = plt.subplots(1, len(panels), figsize=(3.4 * len(panels) + 1, 0.6 * len(order) + 1.4),
                             sharey=True, layout="constrained")
    for ax, (title, need, built, *physical) in zip(axes, panels):
        for k, layer in enumerate(layers):
            rows = table[table["layer"] == layer].set_index("design").loc[order]
            ax.barh(np.arange(len(order)) + (k - 1) * 0.26, rows[need], height=0.24, color=layer_colors[layer],
                    label=layer.capitalize())
        port = table.groupby("design")[built].max().loc[order]
        ax.scatter(port, range(len(order)), marker="|", s=420, color="#191919", zorder=3, label="built")
        for i, b in enumerate(port):
            ax.text(b * 1.03, i, f" {b:,.0f}" + (f" = {physical[0](b)}" if physical else ""), va="center", fontsize=7.5)
        ax.set_xlim(0, np.nanmax([table[need].max(), port.max()]) * 1.3)
        ax.set_xlabel(unit)
        tidy_bars(ax, title) if ax is axes[0] else ax.set_title(title, fontweight="bold")
    fig.legend(*axes[0].get_legend_handles_labels(), frameon=False, loc="outside lower center", ncols=4)
    fig.savefig(results / name, dpi=150)


# Ports in hardware: a BRAM36 port gives 64 bits of 4-bit codes, or 72 bits of 18-bit partial sums (4 per word line);
# one HP AXI port to DDR gives 128 bits. The PE register files (LUTRAM) are private to each PE, so they have no
# shared port to plot.
glb = lambda words: f"{words * 4 / 64:.0f} BRAM36"
accbuf = lambda words: f"{words * 18 / 72:.0f} BRAM36"
ddr = lambda words: f"{words * 4 / 128:.0f} HP port"
need_vs_built([("GLB read", "GLB read need", "GLB read port", glb), ("GLB write", "GLB write need", "GLB write port", glb),
               ("AccBuf write", "AccBuf write need", "AccBuf write port", accbuf),
               ("DDR read", "MainMemory read need", "MainMemory read port", ddr),
               ("DDR write", "MainMemory write need", "MainMemory write port", ddr)], "words/cycle", "bandwidth.png")
need_vs_built([("GLB", "GLB used", "GLB size"), ("AccBuf", "AccBuf used", "AccBuf size"),
               ("PsumRF (one PE)", "PsumRF used", "PsumRF size"), ("WeightRF (one PE)", "WeightRF used", "WeightRF size"),
               ("InputRF (one PE)", "InputRF used", "InputRF size")], "words", "capacity.png")
