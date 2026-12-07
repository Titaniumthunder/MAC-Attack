"""A run's training curves as one self-contained HTML page (train.py's live.html, which reloads itself while training)."""
import base64, io

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

INK, MUTED, GRID, BLUE, ORANGE = "#191919", "#666666", "#e6e6e6", "#257de0", "#f47230"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "text.color": INK, "axes.labelcolor": MUTED, "axes.edgecolor": GRID,
                     "xtick.color": MUTED, "ytick.color": MUTED, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.grid": True, "grid.color": GRID, "axes.axisbelow": True, "legend.frameon": False})
PANELS = [("Status loss", "train_status", "val_status"), ("Health loss", "train_health", "val_health"),
          ("Measurements called right, %", None, "val_right"), ("Health error, % points", None, "val_error")]


def curves(history):
    """history: train.py's table. Means over the networks; the faint lines are the held-out bearings. A held-out loss that
    rises while the training loss falls would be overfitting (the training rows also contain simulated faults)."""
    h = history[history.fold != "final"]
    fig, axs = plt.subplots(2, 2, figsize=(10, 6.4), layout="constrained")
    for ax, (title, train, held) in zip(axs.flat, PANELS):
        for _, g in h.groupby(["fold", "seed"]):
            ax.plot(g.step, g[held], color=ORANGE, alpha=0.15, linewidth=0.8)
        ax.plot(h.groupby("step")[held].mean(), color=ORANGE, linewidth=2, label="bearing the network never saw")
        if train:
            ax.plot(h.groupby("step")[train].mean(), color=BLUE, linewidth=2, label="training")
        ax.set_title(title, loc="left", fontsize=10)
        ax.set_xlabel("training step")
    fig.legend(*axs[0, 0].get_legend_handles_labels(), loc="outside upper right", ncols=2)
    return fig


def html(title, fig, refresh):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=110)
    plt.close(fig)
    return (f"<html><head>{'<meta http-equiv=refresh content=5>' if refresh else ''}<title>{title}</title></head>"
            f"<body style='font-family:sans-serif;max-width:1150px;margin:auto'><h2>{title}</h2><img alt='training curves' "
            f"src='data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}' style='max-width:100%'></body></html>")


def write_atomic(path, text):
    """A browser refreshing the page never sees a half-written file."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.replace(path)
