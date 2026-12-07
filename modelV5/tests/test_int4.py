"""INT4 for Tiny-TPU Version 1 (int4.py): the trained network, the integer host flow and the PE agree."""
import numpy as np
import pytest
import torch

import config as c
import int4 as I

SIZES = [len(c.INPUTS), *c.HIDDEN, 4]


def rows(n=500, seed=0):
    """Inputs shaped like network_inputs(): slog values, mostly small, some large (damage)."""
    r = np.random.default_rng(seed)
    x = r.normal(0.5, 1.0, (n, len(c.INPUTS)))
    x[r.random(n) < 0.1] *= 4
    return x.astype(np.float32)


def qnet(seed=0):
    X, net = rows(), I.QMLP(SIZES, seed=seed)
    net.standardize(X)
    net.quantize(X)
    return net.eval(), X


def test_training_sees_what_the_tpu_computes():
    """Fake quantization = the integer flow: the same decisions, outputs equal up to float32 rounding."""
    net, X = qnet()
    with torch.no_grad():
        trained = net(torch.tensor(X)).double().numpy()
    operands, sums, out = I.forward_int(X, I.integer_model(net))
    assert np.abs(trained - out).max() < 1e-4 * max(1.0, np.abs(out).max())
    assert (trained[:, :3].argmax(1) == out[:, :3].argmax(1)).mean() > 0.99
    assert operands[0].min() >= -7 and all(a.min() >= 0 for a in operands[1:]) and max(a.max() for a in operands) <= 7
    assert [s.shape[1] for s in sums] == SIZES[1:] and np.array_equal(out, I.outputs(net, X))


def test_the_tpu_gets_the_weights_the_training_used():
    """Also where a weight is half-way between two INT4 steps, which training often leaves weights near."""
    net, _ = qnet()
    with torch.no_grad():
        for L in net.layers:
            s = L.weight.abs().amax(1, keepdim=True) / I.QMAX
            steps = torch.randint(-6, 6, L.weight.shape) + 0.5
            steps[:, 0] = I.QMAX
            L.weight.copy_(steps * s * (1 + torch.randint(-1, 2, L.weight.shape) * 1e-7))
    for L, made in zip(net.layers, I.integer_model(net)["layers"]):
        W, s = I.int4_weight(L.weight.detach())
        assert np.allclose(made["W"], W.numpy(), atol=1e-5) and np.allclose(made["s_w"], s.numpy().ravel(), rtol=1e-7)


def test_pe_gives_the_same_sums_and_the_rtl_overflow_rule():
    net, X = qnet(1)
    m = I.integer_model(net)
    operands, sums, _ = I.forward_int(X[:20], m)
    for a, s, L in zip(operands, sums, m["layers"]):
        assert np.abs(L["W"]).max() <= 7
        for r in range(20):
            for j, w in enumerate(L["W"]):
                assert I.pe_neuron(a[r], w) == (s[r, j], 0)
    assert I.pe_neuron([7] * 668, [7] * 668) == (32732, 0)            # the RTL test's numbers
    assert I.pe_neuron([7] * 669, [7] * 669)[1] == 1


def test_int4_training_learns_and_moves_the_scales():
    net, X = qnet(2)
    X, before, first = torch.tensor(X), net.log_sa.detach().clone(), None
    y, opt = (X[:, 0] > 0.5).long(), torch.optim.Adam(net.parameters(), lr=3e-3)
    for _ in range(200):
        loss = torch.nn.functional.cross_entropy(net(X)[:, :3], y)
        first = first or loss.item()
        opt.zero_grad()
        loss.backward()
        opt.step()
    assert loss.item() < 0.5 * first and not torch.equal(before, net.log_sa.detach())


@pytest.mark.parametrize("quant", (False, True))
def test_networks_trained_side_by_side_are_the_same_networks(quant):
    """Bank gives every network what it would compute and learn alone."""
    X = torch.tensor(rows())
    nets, alone = ([I.QMLP(SIZES, seed=s) for s in range(3)] for _ in range(2))
    for j, net in enumerate(nets + alone):
        net.standardize(X[j % 3::3])
    bank = I.Bank(nets)
    if quant:
        bank.quantize([X[j::3] for j in range(3)])
        for j, net in enumerate(alone):
            net.quantize(X[j::3])
    batch = torch.stack([X[j * 50:j * 50 + 50] for j in range(3)])
    opt, opts = torch.optim.Adam(list(bank.params.values()), lr=1e-2), [torch.optim.Adam(n.parameters(), lr=1e-2) for n in alone]
    for _ in range(5):
        opt.zero_grad()
        (bank(batch) ** 2).mean((1, 2)).sum().backward()
        opt.step()
        for j, (net, o) in enumerate(zip(alone, opts)):
            o.zero_grad()
            (net(batch[j]) ** 2).mean().backward()
            o.step()
    for a, b in zip(bank.unstack(), alone):
        for (k, v), w in zip(a.state_dict().items(), b.state_dict().values()):
            assert torch.allclose(v, w, atol=1e-5), k


def test_saved_networks_load_again_also_modelV3s(tmp_path):
    net, X = qnet()
    torch.save(net.state_dict(), tmp_path / "n.pt")
    assert np.array_equal(I.outputs(I.load(tmp_path / "n.pt"), X), I.outputs(net, X))
    assert I.load(c.IN_USE / "models" / "B02_seed0.pt").sizes == [13, 32, 16, 4]


def test_too_wide_a_layer_is_refused():
    net = I.QMLP([700, 4])
    net.quant.fill_(1)
    with pytest.raises(AssertionError):
        I.integer_model(net)
