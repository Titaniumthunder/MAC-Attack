"""Figures for the CMSI 5350 report. Reads MAC-Attack's saved feature rows and validation outputs.
Usage: python make_figures.py <MAC-Attack repo root> <output folder>"""
import sys, json, numpy as np, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

root, out = sys.argv[1], sys.argv[2]
d = np.load(f"{root}/modelV4/v3/data/rows.npz", allow_pickle=True)
o = np.load(f"{root}/modelV4/v3/runs/20261118-230616_A_int4/val_outputs_int4.npz")
summ = json.load(open(f"{root}/modelV4/v3/data/summary.json"))["paderborn"]
plt.rcParams.update({"font.size": 7, "font.family": "serif", "axes.linewidth": 0.6})
B = ["B02", "B03", "B04", "B08", "B09", "B11", "B12"]
pad = d["ds"] == 0

# Fig 2: detector score / threshold over each bearing's life
fig, ax = plt.subplots(figsize=(3.4, 1.9))
for b in B:
    m = pad & (d["bearing"] == b)
    t = d["minutes"][m]; left = (t.max() - t) / 60
    r = d["s"][m] / d["tau"][m]
    ax.plot(left[::3], r[::3], lw=0.6, label=b, color="k" if b == "B12" else None, zorder=3 if b == "B12" else 2)
ax.axhline(1, color="k", ls="--", lw=0.6)
ax.set_yscale("log"); ax.invert_xaxis()
ax.set_xlabel("hours before the end of the test"); ax.set_ylabel(r"detector score $s/\tau$")
ax.legend(ncol=4, fontsize=5.5, frameon=False, loc="upper left")
fig.tight_layout(pad=0.2); fig.savefig(f"{out}/life_scores.pdf")

# Fig 3: INT4 network P(faulty) on held-out B02 and B12, seed 0, with the onset label
def softmax(z): e = np.exp(z - z.max(-1, keepdims=True)); return e / e.sum(-1, keepdims=True)
fig, axs = plt.subplots(1, 2, figsize=(3.4, 1.4), sharey=True)
for ax, b in zip(axs, ["B02", "B12"]):
    m = np.flatnonzero(pad & (d["bearing"] == b)); t = d["minutes"][m]; left = t.max() - t
    for s, c in zip(range(3), ["C0", "C1", "C2"]):
        p = softmax(o["out"][s, m, :3].astype(float))[:, 2]
        ax.plot(left, p, lw=0.5, color=c, label=f"seed {s}")
    on = summ[b]["onset_row"]; ax.axvline(left[on], color="k", ls="--", lw=0.6)
    ax.set_title(f"{b} (held out)", fontsize=7); ax.invert_xaxis(); ax.set_xlabel("minutes before end")
    if b == "B12": ax.set_xlim(240, 0)
    else: ax.set_xlim(240, 0)
axs[0].set_ylabel("P(faulty)"); axs[0].legend(fontsize=5, frameon=False, loc="center left")
fig.tight_layout(pad=0.2); fig.savefig(f"{out}/pfaulty_b02_b12.pdf")

# Fig 4: model comparison. Panel (a): truth = detector's sustained onset, every measurement, latched Failing
# (modelV4/report/classification_metrics.json). Panel (b): truth = hindsight loudness labels (docs/Model/21, sec. 6.2).
# The two truths differ, so the panels are not comparable with each other.
fig, axs = plt.subplots(1, 2, figsize=(3.4, 1.6), gridspec_kw={"width_ratios": [3, 4]})
a = (["Detector\nalone", "MLP-13\nFP32", "MLP-13\nINT4"], [0.911, 0.980, 0.987])
axs[0].bar(a[0], a[1], color=["0.6", "C0", "C0"], width=0.6)
for x, v in enumerate(a[1]): axs[0].text(x, v + 0.002, f"{v:.3f}", ha="center", fontsize=5.5)
axs[0].set_ylim(0.88, 1.01); axs[0].set_ylabel("F1"); axs[0].set_title("(a) onset truth, Failing", fontsize=6.5)
n = ["MLP-13\n+rules", "MLP-12\nINT4", "Simple\nrule"]
w, f = [0.9477, 0.9925, 0.9917], [0.9838, 0.9927, 0.9935]
x = np.arange(3)
axs[1].bar(x - 0.18, w, 0.36, label="Warning", color="C1"); axs[1].bar(x + 0.18, f, 0.36, label="Failing", color="C2")
axs[1].set_xticks(x, n); axs[1].set_ylim(0.88, 1.025); axs[1].legend(fontsize=5, frameon=False, loc="upper left", ncol=2)
axs[1].set_title("(b) loudness truth", fontsize=6.5)
for ax in axs: ax.tick_params(labelsize=5.5)
fig.tight_layout(pad=0.2); fig.savefig(f"{out}/model_f1.pdf")
print("ok")
