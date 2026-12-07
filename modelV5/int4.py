"""The network in INT4 for Tiny-TPU Version 1: one INT4 x INT4 processing element (CLEAR / MAC / READ, signed 16-bit sum);
the host does everything else. The professor's Version 1 host flow, extended from 2 layers to any number:

  inputs   x = pipeline.network_inputs(...)          the 12 inputs of config.INPUTS
           u = (x - MU) / SD                         per input, MU / SD from the training rows
           a = q4(u / S_A[0])
  layer l  acc[j] = sum_i a[i] * W[l][j][i]          on the PE, exact: |acc| <= 49 * K <= 32767 for K <= 668
           z[j]   = acc[j] * S_A[l] * S_W[l][j] + B[l][j]      host, double precision, in this order
           hidden layer: a = q4(max(z, 0) / S_A[l + 1])        so 0..7
           last layer:   z = the 4 outputs (status logits healthy / developing / faulty, health logit)
  q4(v) = clip(rint(v), -7, 7), rint rounding halves to even (numpy rint, C rint, torch.round).

W: signed INT4 in [-7, 7], one scale per output neuron, S_W[l][j] = max_i |w[l][j][i]| / 7 (the host multiplies per
neuron anyway, so this costs nothing). S_A: one activation scale per layer, learned during training (LSQ).

QMLP trains with this flow as fake quantization (straight-through rounding), so the network learns the INT4 grid;
forward_int() is the integer flow itself and is the reference every board program is checked against.
"""
import numpy as np
import torch
from torch import nn

import config as c

QMAX = 7                                            # symmetric INT4, as the Version 1 contract (-8 is never sent)
ACC_MIN, ACC_MAX = -(1 << 15), (1 << 15) - 1        # the PE's signed 16-bit accumulator


def q4(v):
    return np.clip(np.rint(v), -QMAX, QMAX)


# ---------- training ----------

def _round(x):
    """round() forward (halves to even, as rint), identity backward."""
    return x + (torch.round(x) - x).detach()


def int4_weight(w):
    """Symmetric INT4 weights and their scale, one per output neuron. The scale follows the weights (no gradient through it)."""
    s = (w.detach().abs().amax(1, keepdim=True) / QMAX).clamp_min(1e-12)
    return torch.clamp(_round(w / s), -QMAX, QMAX), s


def fq_act(x, log_s, lo):
    """INT4 fake quantization to lo..7 steps with a learned scale (LSQ, gradient scaled by 1 / sqrt(features * 7))."""
    g = 1.0 / np.sqrt(x.shape[-1] * QMAX)
    s = torch.exp(log_s)
    s = (s - s * g).detach() + s * g
    return torch.clamp(_round(x / s), lo, QMAX) * s


class QMLP(nn.Module):
    """The network (Linear + ReLU chain, both heads in the last layer) with the INT4 flow built in.
    quant = 0: plain FP32 (the first part of training); quant = 1: INT4 fake quantization."""

    def __init__(self, sizes, seed=0):
        super().__init__()
        torch.manual_seed(seed)
        self.layers = nn.ModuleList(nn.Linear(a, b) for a, b in zip(sizes, sizes[1:]))
        self.log_sa = nn.Parameter(torch.zeros(len(self.layers)))
        self.register_buffer("mu", torch.zeros(sizes[0]))
        self.register_buffer("sd", torch.ones(sizes[0]))
        self.register_buffer("quant", torch.tensor(0))

    @property
    def sizes(self):
        return [self.layers[0].in_features] + [L.out_features for L in self.layers]

    @torch.no_grad()
    def standardize(self, X):
        """MU / SD of the inputs, from training rows only."""
        X = torch.as_tensor(X)
        self.mu.copy_(X.mean(0))
        self.sd.copy_(X.std(0).clamp_min(1e-3))

    def forward(self, x):
        a = (x - self.mu) / self.sd
        for l, L in enumerate(self.layers):
            a = torch.relu(a) if l else a
            if self.quant:
                W, s = int4_weight(L.weight)
                a = fq_act(a, self.log_sa[l], 0 if l else -QMAX) @ (W * s).T + L.bias
            else:
                a = L(a)
        return a

    @torch.no_grad()
    def quantize(self, X):
        """INT4 on. Each layer's activation scale starts where the CALIB_PCT percentile of its non-zero |input| on the
        training rows X maps to 7; training then moves the scales (they are parameters)."""
        a = (torch.as_tensor(X) - self.mu) / self.sd
        for l, L in enumerate(self.layers):
            a = torch.relu(a) if l else a
            v = a.abs()[a != 0].numpy()
            self.log_sa[l] = float(np.log(max(np.percentile(v, c.CALIB_PCT) if len(v) else 1.0, 1e-6) / QMAX))
            a = L(a)
        self.quant.fill_(1)


class Bank:
    """Networks of one shape trained side by side: QMLP's own maths with one more axis (torch.vmap), so 24 networks take
    about as long as one. x: (networks, rows, inputs) -> (networks, rows, 4)."""

    def __init__(self, nets):
        self.nets = nets
        self.params, self.buffers = torch.func.stack_module_state(nets)
        del self.buffers["quant"]                   # the same for all: nets[0]'s own decides
        self.run = torch.vmap(lambda p, b, x: torch.func.functional_call(nets[0], (p, b), (x,)))

    def __call__(self, x):
        return self.run(self.params, self.buffers, x)

    @torch.no_grad()
    def unstack(self):
        """The networks, with what they have learned so far."""
        for j, net in enumerate(self.nets):
            for k, v in net.named_parameters():
                v.copy_(self.params[k][j])
        return self.nets

    @torch.no_grad()
    def quantize(self, Xs):
        """INT4 on, each network's scales from its own training rows."""
        for j, (net, X) in enumerate(zip(self.unstack(), Xs)):
            net.quantize(X)
            self.params["log_sa"][j] = net.log_sa


def load(path):
    """A saved network (of this model or an older one: its sizes are in the file)."""
    state = torch.load(path, weights_only=True)
    w = [state[f"layers.{l}.weight"] for l in range(len(state["log_sa"]))]
    net = QMLP([w[0].shape[1], *map(len, w)])
    net.load_state_dict(state)
    return net.eval()


# ---------- the integer flow ----------

def integer_model(net):
    """The integer model the host and the PE run, from a QMLP (quant on): float64 scales, INT4 weights."""
    assert int(net.quant) == 1, "this network was trained in FP32 (--fp32)"
    layers = []
    for L in net.layers:
        W, s = int4_weight(L.weight.detach())       # rounded as in training (float32): in float64 a weight half-way between
        W = q4(W.numpy()).astype(np.int64)          # two steps could go the other way
        assert QMAX * QMAX * W.shape[1] <= ACC_MAX, "a layer this wide could overflow the 16-bit sum"
        layers.append({"W": W, "s_w": s.double().numpy().ravel(), "b": L.bias.detach().double().numpy()})
    return {"sizes": net.sizes, "mu": net.mu.double().numpy(), "sd": net.sd.double().numpy(),
            "s_a": np.exp(net.log_sa.detach().double().numpy()), "layers": layers}


def forward_int(X, m):
    """The integer flow (module docstring) on rows X: ([INT4 operands per layer], [PE sums per layer], outputs). float64
    throughout, each operation in the order the C and MicroPython hosts use, so their results match to the last bit."""
    a = q4(((np.asarray(X, dtype=np.float64) - m["mu"]) / m["sd"]) / m["s_a"][0]).astype(np.int64)
    operands, sums = [], []
    for l, L in enumerate(m["layers"]):
        operands.append(a)
        sums.append(a @ L["W"].T)
        assert sums[-1].min() >= ACC_MIN and sums[-1].max() <= ACC_MAX and a.min() >= -QMAX and a.max() <= QMAX
        z = sums[-1] * m["s_a"][l] * L["s_w"] + L["b"]
        if l + 1 < len(m["layers"]):
            a = q4(np.maximum(z, 0.0) / m["s_a"][l + 1]).astype(np.int64)
    return operands, sums, z


def pe_neuron(a, w):
    """tiny_tpu_pe.v, command by command: CLEAR, one MAC per input, READ -> (16-bit signed sum, sticky overflow)."""
    acc, ovf = 0, 0
    for x, y in zip(a, w):
        assert -8 <= x <= 7 and -8 <= y <= 7
        s = acc + int(x) * int(y)                   # the RTL's 17-bit sum
        ovf |= not (ACC_MIN <= s <= ACC_MAX)
        acc = (s + (1 << 15)) % (1 << 16) - (1 << 15)     # it keeps the low 16 bits
    return acc, ovf


def outputs(net, X):
    """What the machine computes for rows X: the integer flow (plain FP32 for a network trained with --fp32)."""
    if net.quant:
        return forward_int(X, integer_model(net))[2]
    with torch.no_grad():
        return net(torch.as_tensor(X, dtype=torch.float32)).double().numpy()
