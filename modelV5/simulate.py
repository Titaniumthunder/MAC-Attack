"""Simulated faults, for training only. There are 7 run-to-failure recordings and 5 of those bearings went from healthy to
faulty within minutes, so the real rows hardly show a slow rise, or a knock that goes away again. Here both are added to
real healthy rows of the training bearings. Testing is always on real faults of bearings the network never saw."""
import numpy as np

import config as c
import pipeline as F

N_F = len(c.RISE_FEATURES)
SPAN, FEATURE = np.repeat(c.SPANS, N_F), np.tile(np.arange(N_F), len(c.SPANS))       # of each input, in pipeline.louder()'s order


class Simulator:
    """rows: the prepared data (rows.npz). Every method takes the indices of healthy rows and returns the change of their
    L (pipeline.louder) and the label that goes with it."""

    def __init__(self, rows, seed):
        self.U, self.E, self.rng = rows["U"], rows["E"], np.random.default_rng(seed)

    def times(self, lo, hi, shape):
        """A random rise (ln) of lo to hi times."""
        return self.rng.uniform(np.log(lo), np.log(hi), shape)

    def change(self, i, u, knock):
        """Makes the loudest of rms, 1-5 kHz and 5-15 kHz exp(u) times healthy: from some rows ago until now or, where
        knock, for a few rows that are already over (then only the averages still show it)."""
        r, n = self.rng, i.shape
        w = r.random((*n, 3))                                   # how much of the rise each band gets: 10-1k, 1-5k, 5-15k
        w[..., 1:] /= w[..., 1:].max(-1, keepdims=True)         # the louder of the upper two gets all of it
        rms = (self.E[i] * w).sum(-1)                           # the rms gets its bands' rise, by their share of the energy
        loud = np.stack([rms, w[..., 1], w[..., 2]], -1)
        size = ((u[..., None] - self.U[i]) / np.maximum(loud, 1e-3)).min(-1).clip(0)
        gain = size[..., None] * np.concatenate([rms[..., None], w], -1)                  # per feature, RISE_FEATURES order
        ago = lambda most: np.floor(np.exp(r.uniform(0, np.log(most + 1), n)))             # 1 to most rows, short ones often
        over = np.where(knock, ago(c.KNOCK_AGO), 0)
        began = np.where(knock, over + ago(c.KNOCK_ROWS), np.where(r.random(n) < c.SIM_LONG, 1e9, ago(c.SIM_ROWS)))
        share = (np.minimum(began[..., None], SPAN) - np.minimum(over[..., None], SPAN)) / SPAN     # of each average
        return gain[..., FEATURE] * share

    def status(self, i):
        """-> change of L, class. A knock that has passed is healthy."""
        y = self.rng.choice(3, i.shape, p=c.PRIOR)
        knock = (y == 0) & (self.rng.random(i.shape) < c.SIM_KNOCK)
        u = np.where(knock, self.times(*c.KNOCK_X, i.shape), np.choose(y, [self.times(*x, i.shape) for x in c.SIM_X]))
        return self.change(i, u, knock), y

    def health(self, i):
        """-> change of L, health target. A knock that has passed leaves the health as it was."""
        u, own = self.times(1, c.SIM_X[2][1], i.shape), self.U[i].max(-1)
        knock = self.rng.random(i.shape) < c.SIM_KNOCK / 2
        return self.change(i, u, knock), F.health_target(np.where(knock, own, np.maximum(u, own)))

    def jitter(self, shape):
        """A random error on each feature, the same in all its averages."""
        return self.rng.normal(0, c.JITTER, (*shape, N_F))[..., FEATURE]
