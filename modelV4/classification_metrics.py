"""Accuracy, precision, recall, F1 and related metrics of the model in use (modelV3's INT4 run, and its FP32 twin) on
the validation folds, with the anomaly detector alone beside them. Validation folds only: no locked bearing is read.

  python modelV4/classification_metrics.py        (from the repo root or from modelV4/)

Every row is scored by the fold networks that never saw its bearing (val_outputs*.npz, saved by train.py and
hardware_int4.py; 3 seeds). Positive = faulty. Four scorings of the 7 Paderborn development bearings:
  lab_latched  labelled rows only (first 150 healthy, last 20 end stage), the latched Failing alarm
  lab_call     the same rows, the network's call on each measurement alone (argmax = faulty)
  all_call     every measurement, truth = after the detector's sustained onset, the network's call alone
  all_latched  every measurement, the same truth, the latched Failing alarm
det_lab / det_all: the detector alone (3 scores in a row above its threshold, latched), scored the same way.
Writes modelV4/report/classification_metrics.json. Read-only on v3/."""
import json, sys
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score, average_precision_score

sys.path.insert(0, str(Path(__file__).resolve().parent))
import config as c
import pipeline as F

rows = dict(np.load(c.V3 / "data/rows.npz"))
SRC = {"INT4 (in use)": c.V3 / "runs/20261118-230616_A_int4/val_outputs_int4.npz",
       "FP32 twin": c.V3 / "runs/20261118-230326_A_fp32/val_outputs.npz"}
PAD = [b for b in c.PAD_DEV]


def conf(t, p):
    t, p = np.asarray(t, bool), np.asarray(p, bool)
    return {"tp": int((t & p).sum()), "fp": int((~t & p).sum()), "fn": int((t & ~p).sum()), "tn": int((~t & ~p).sum())}


def scores(m):
    tp, fp, fn, tn = m["tp"], m["fp"], m["fn"], m["tn"]
    n = tp + fp + fn + tn
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    spec = tn / (tn + fp) if tn + fp else float("nan")
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    den = np.sqrt(float((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn)))
    return {**m, "n": n, "accuracy": (tp + tn) / n, "precision": prec, "recall": rec, "specificity": spec,
            "f1": f1, "balanced_accuracy": (rec + spec) / 2, "mcc": (tp * tn - fp * fn) / den if den else 0.0,
            "false_positive_rate": 1 - spec}


def add(a, b):
    return {k: a.get(k, 0) + b[k] for k in b}


def detector_latched(s, tau):
    above, run, on, out = s > tau, 0, False, np.zeros(len(s), bool)
    for k in range(len(s)):
        run = run + 1 if above[k] else 0
        on = on or run >= c.FAIL_N
        out[k] = on
    return out


def evaluate(out):
    """out: (seeds, rows, 4). Confusions summed over bearings and seeds; per bearing too."""
    tot = {k: {} for k in ("lab_latched", "lab_call", "all_call", "all_latched", "det_lab", "det_all")}
    per_b = {}
    p_faulty_all, post_all, p_lab, y_lab = [], [], [], []
    for si in range(out.shape[0]):
        for b in PAD:
            m = rows["bearing"] == b
            o, y, post, s, tau = out[si, m], rows["y"][m], rows["post"][m], rows["s"][m], rows["tau"][m][0]
            call = o[:, :3].argmax(1) == 2
            level, _ = F.status(s, tau, o[:, :3].argmax(1), o[:, 3])
            latched = level == 3
            det = detector_latched(s, tau)
            lab = y >= 0
            e = np.exp(o[:, :3] - o[:, :3].max(1, keepdims=True))
            pf = (e / e.sum(1, keepdims=True))[:, 2]
            parts = {"lab_latched": conf(y[lab] == 2, latched[lab]), "lab_call": conf(y[lab] == 2, call[lab]),
                     "all_call": conf(post, call), "all_latched": conf(post, latched),
                     "det_lab": conf(y[lab] == 2, det[lab]), "det_all": conf(post, det)}
            for k, v in parts.items():
                tot[k] = add(tot[k], v)
            pb = per_b.setdefault(b, {"all_call": {}, "all_latched": {}})
            pb["all_call"], pb["all_latched"] = add(pb["all_call"], parts["all_call"]), add(pb["all_latched"], parts["all_latched"])
            p_faulty_all.append(pf); post_all.append(post); p_lab.append(pf[lab]); y_lab.append(y[lab] == 2)
    pf, po = np.concatenate(p_faulty_all), np.concatenate(post_all)
    pl, yl = np.concatenate(p_lab), np.concatenate(y_lab)
    res = {k: scores(v) for k, v in tot.items()}
    res["per_bearing"] = {b: {k: scores(v) for k, v in d.items()} for b, d in per_b.items()}
    res["auc"] = {"roc_auc_all": float(roc_auc_score(po, pf)), "pr_auc_all": float(average_precision_score(po, pf)),
                  "roc_auc_labelled": float(roc_auc_score(yl, pl)), "pr_auc_labelled": float(average_precision_score(yl, pl)),
                  "positive_share_all": float(po.mean())}
    # Ottawa held-out windows: 3-class confusion, and healthy vs damaged
    m = rows["ds"] == 1
    oc, ob = np.zeros((3, 3), int), {}
    for si in range(out.shape[0]):
        y, pred = rows["y"][m], out[si, m, :3].argmax(1)
        oc += np.array([[((y == i) & (pred == j)).sum() for j in range(3)] for i in range(3)])
        ob = add(ob, conf(y > 0, pred > 0))
    res["ottawa"] = {"confusion_true_rows_pred_cols": oc.tolist(), "damaged_vs_healthy": scores(ob),
                     "three_class_accuracy": float(np.trace(oc) / oc.sum())}
    return res


result = {name: evaluate(np.load(p)["out"]) for name, p in SRC.items()}
result["rows"] = {"paderborn_rows": int((rows["ds"] == 0).sum()), "ottawa_windows": int((rows["ds"] == 1).sum()),
                  "seeds": 3}
c.writable(c.REPORT / "classification_metrics.json").write_text(json.dumps(result, indent=1, default=float))
f = lambda v: f"{v:.4f}" if isinstance(v, float) else str(v)
for name in SRC:
    r = result[name]
    print("=====", name)
    for k in ("lab_latched", "lab_call", "all_call", "all_latched", "det_lab", "det_all"):
        x = r[k]
        print(f"{k:12s} n={x['n']:6d} TP={x['tp']:5d} FP={x['fp']:4d} FN={x['fn']:4d} TN={x['tn']:5d} acc={x['accuracy']:.4f} "
              f"prec={x['precision']:.4f} rec={x['recall']:.4f} spec={x['specificity']:.4f} f1={x['f1']:.4f} "
              f"bal={x['balanced_accuracy']:.4f} mcc={x['mcc']:.4f}")
    print("auc", {k: round(v, 4) for k, v in r["auc"].items()})
    for b, d in r["per_bearing"].items():
        x, z = d["all_call"], d["all_latched"]
        print(f"  {b} call acc={x['accuracy']:.4f} prec={x['precision']:.4f} rec={x['recall']:.4f} f1={x['f1']:.4f} | "
              f"latched acc={z['accuracy']:.4f} prec={z['precision']:.4f} rec={z['recall']:.4f} f1={z['f1']:.4f} FP={z['fp']} FN={z['fn']}")
    o = r["ottawa"]
    print("ottawa", o["confusion_true_rows_pred_cols"], "3class acc", round(o["three_class_accuracy"], 4),
          {k: f(v) for k, v in o["damaged_vs_healthy"].items()})
print(result["rows"])
