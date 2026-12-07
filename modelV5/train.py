"""Trains the network: 12 inputs, 3 status outputs and a health output, in INT4 for Tiny-TPU Version 1 (int4.py).

  python modelV5/train.py                              about a minute
  python modelV5/train.py --quick                      a dry run of a few seconds
  python modelV5/train.py --name repeat --seeds 3,4,5

Every call makes a new folder modelV5/runs/<date-time>_<name>/ and never touches an older one; its live.html shows the
curves. Per seed it trains one network for each bearing that never sees that bearing (evaluate.py tests these) and a
final one on all the bearings (hardware_int4.py exports it). Ottawa is never trained on.
"""
import argparse, hashlib, json, subprocess, time
from datetime import datetime

import numpy as np
import pandas as pd
import torch
from torch.nn.functional import cross_entropy

import config as c
import int4 as I
import page
import pipeline as F
from simulate import Simulator


def odds(rows, train, groups):
    """The odds of drawing each row. groups [(rows, share)]: a group by its share, then one of its bearings, then a row."""
    p = np.zeros(len(train))
    for mask, share in groups:
        bearings = np.unique(rows["bearing"][train & mask])
        for b in bearings:
            m = train & mask & (rows["bearing"] == b)
            p[m] = share / len(bearings) / m.sum()
    return p / p.sum()


def draw(rows, train, steps, rng, simulated):
    """The rows one network trains on, (steps, 4, BATCH): real rows and healthy rows (to simulate a fault on) for the status
    output, then the same for the health output."""
    status = odds(rows, train, [(rows["y"] == y, c.PRIOR[y]) for y in (0, 1, 2)])
    healthy = odds(rows, train, [(rows["y"] == 0, 1)])
    health = odds(rows, train, [(~rows["damaged"], 0.5), (rows["damaged"], 0.5)])
    kinds = (status, healthy, health, healthy) if simulated else (status, status, health, health)
    return np.stack([rng.choice(len(train), (steps, c.BATCH), p=p) for p in kinds], axis=1).astype(np.int32)


def validate(out, rows, bearing):
    """One network's outputs on the bearing it never saw (None: the final networks have none)."""
    if bearing is None:
        return {}
    m = rows["bearing"] == bearing
    y, o = rows["y"][m], torch.as_tensor(out[m])
    loss = cross_entropy(o[:, :3], torch.tensor(y).clamp(min=0), reduction="none").numpy()
    err = torch.sigmoid(o[:, 3]).numpy() - rows["health"][m]
    by_class = lambda v: float(np.mean([v[y == k].mean() for k in np.unique(y[y >= 0])]))
    return {"val_status": by_class(loss), "val_right": 100 * float((o[:, :3].argmax(1).numpy() == y)[y >= 0].mean()),
            "val_health": float((err ** 2).mean()), "val_error": 100 * float(np.abs(err).mean())}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", default="int4")
    ap.add_argument("--seeds", default=",".join(map(str, c.SEEDS)), help="e.g. 3,4,5 (a repeat with new seeds)")
    ap.add_argument("--hidden", default=",".join(map(str, c.HIDDEN)), help="hidden layer sizes, e.g. 32,16")
    ap.add_argument("--quick", action="store_true", help="dry run: one seed, few steps")
    ap.add_argument("--fp32", action="store_true", help="no INT4: to see what INT4 costs (cannot be exported)")
    ap.add_argument("--no-sim", action="store_true", help="real rows only: to see what the simulated faults buy")
    a = ap.parse_args()
    missing = json.loads((c.DATA / "summary.json").read_text())["missing"]
    if missing and not a.quick:
        raise SystemExit(f"raw data of {missing} is missing: add it, run prep.py, then train (or use --quick)")
    rows, folds = dict(np.load(c.DATA / "rows.npz")), json.loads((c.DATA / "folds.json").read_text())
    steps, seeds = (c.QUICK_STEPS, [0]) if a.quick else (c.STEPS, [int(v) for v in a.seeds.split(",")])
    sizes, qat = [len(c.INPUTS), *(int(v) for v in a.hidden.split(",")), 4], None if a.fp32 else int(c.QAT_START * steps)
    run = c.RUNS / f"{datetime.now():%Y%m%d-%H%M%S}_{a.name}"
    (run / "models").mkdir(parents=True)            # fails if it exists: a run is never overwritten
    code = hashlib.sha256()                         # the commit alone misses uncommitted code
    for p in sorted(c.HERE.glob("*.py")):
        code.update(p.name.encode() + p.read_bytes())
    commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=c.REPO).stdout.strip()
    (run / "config.json").write_text(json.dumps(
        {"name": a.name, "quick": a.quick, "int4": not a.fp32, "simulated_faults": not a.no_sim, "sizes": sizes, "seeds": seeds, "steps": steps,
         "folds": folds, "git_commit": commit, "code_sha256": code.hexdigest(), "rows_sha256": c.rows_sha256(),
         "settings": {k: v for k, v in vars(c).items() if k.isupper() and isinstance(v, (int, float, list, tuple))}}, indent=1) + "\n")

    torch.set_num_threads(1)
    t0, X = time.time(), torch.tensor(F.network_inputs(rows["L"]))
    jobs = [(b, s) for b in [*(f["pad"] for f in folds), None] for s in seeds]        # (held-out bearing, seed) per network
    train = [(rows["ds"] == 0) & (rows["bearing"] != b) for b, s in jobs]
    nets = [I.QMLP(sizes, seed=s) for b, s in jobs]
    for net, m in zip(nets, train):
        net.standardize(X[m])
    idx = np.stack([draw(rows, m, steps, np.random.default_rng([s, j // len(seeds)]), not a.no_sim)
                    for j, ((b, s), m) in enumerate(zip(jobs, train))], axis=1)
    sim, bank = Simulator(rows, [seeds[0], 99]), I.Bank(nets)
    opt = torch.optim.Adam([{"params": [v for k, v in bank.params.items() if k != "log_sa"], "weight_decay": c.WD},
                            {"params": [bank.params["log_sa"]], "weight_decay": 0.0}], lr=c.LR)
    history, total, every = [], np.zeros((2, len(jobs))), max(steps // 10, 1)
    for step in range(steps + 1):
        if step % every == 0:
            with torch.no_grad():
                out = bank(X.expand(len(jobs), -1, -1)).numpy()
            for j, (b, s) in enumerate(jobs):
                history.append({"step": step, "fold": b or "final", "seed": s, "train_status": total[0, j] / every if step else np.nan,
                                "train_health": total[1, j] / every if step else np.nan, **validate(out[j], rows, b)})
            total[:] = 0
            h = pd.DataFrame(history)
            h.to_csv(run / "history.csv", index=False)
            page.write_atomic(run / "live.html", page.html(f"{run.name}: step {step} of {steps}", page.curves(h), refresh=step < steps))
            now = h[h.step == step].mean(numeric_only=True)
            print(f"step {step}/{steps}  status loss: training {now.train_status:.3f}, unseen bearing {now.val_status:.3f}  measurements right "
                  f"{now.val_right:.1f} %  health error {now.val_error:.1f} %", flush=True)
        if step == steps:
            break
        if step == qat:
            bank.quantize([X[m] for m in train])
            opt.param_groups[0]["weight_decay"] = 0.0     # it would shrink the weights and, with them, their INT4 steps
            print(f"step {step}: INT4 on")
        for g in opt.param_groups:
            g["lr"] = 0.5 * c.LR * (1 + np.cos(np.pi * step / steps))
        i = idx[step]                               # (networks, 4, BATCH): two sets for the status, two for the health
        x, y, health = rows["L"][i], rows["y"][i[:, :2]], rows["health"][i[:, 2:]]
        if not a.no_sim:
            dx1, y[:, 1] = sim.status(i[:, 1])
            dx3, health[:, 1] = sim.health(i[:, 3])
            x[:, 1] += dx1
            x[:, 3] += dx3
        out = bank(torch.from_numpy(F.network_inputs(x + sim.jitter(i.shape))).flatten(1, 2)).unflatten(1, (4, c.BATCH))
        ls = cross_entropy(out[:, :2, :, :3].flatten(0, 2), torch.from_numpy(y).flatten(), reduction="none").view(len(jobs), -1).mean(1)
        lh = ((torch.sigmoid(out[:, 2:, :, 3]) - torch.from_numpy(health).float()) ** 2).flatten(1).mean(1)
        opt.zero_grad()
        (ls + c.HEALTH_W * lh).sum().backward()
        opt.step()
        total += np.stack([ls.detach().numpy(), lh.detach().numpy()])
    for (b, s), net in zip(jobs, bank.unstack()):
        torch.save(net.state_dict(), run / "models" / f"{b or 'final'}_seed{s}.pt")
    (run / "results.json").write_text(json.dumps({"elapsed_s": time.time() - t0, **now.filter(like="val_").to_dict()}, indent=1) + "\n")
    print(f"done in {time.time() - t0:.0f} s: {run}")


if __name__ == "__main__":
    main()
