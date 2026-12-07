# modelV5: the network decides the status

**Not in use yet.** The live programs and both boards still run modelV3's INT4 network with modelV4's rules. modelV5 has its
own live program, screen and board program, tested on recordings and in the chip simulator, but not yet on a board.

100 healthy measurements set a machine up. After that the network alone, in INT4 on the Tiny-TPU, decides the status
(Normal, Anomaly, Warning, Failing) and the health %. The detector that decides most of it in the model in use is gone.

| | model in use | modelV5 |
|---|---|---|
| Failures caught | 21 of 21 | 21 of 21 |
| Status changes while the machine was healthy (flicker) | 316 | **8** |
| False Warnings in 17 hours of healthy running | 3, lasting 107 minutes in all | **none** |
| Warning: accuracy / F1 | 93.7 % / 94.8 % | **99.1 % / 99.2 %** |
| Failing: accuracy / F1 | 98.2 % / 98.4 % | **99.2 % / 99.3 %** |
| Work for the TPU per measurement | 1,096 commands | **408 commands** |

These are the 7 bearings it was developed on, so the scores are a little too good, and a simple rule without a network does
about as well on them.

**On bearings nobody had looked at, it caught all three failures and passed 2 of 3 fair tests.**

- **B10, not passed.** The status flickered (105 changes in 14 healthy hours) and one of the 3 networks gave a false Warning. The
  cause was a bug in the set-up, not the networks, and is fixed.
- **B16 and B05, passed**, by the same networks with the fixed set-up: no false alarm and no status change in 19.5 healthy hours
  (the model in use: 74 changes).

How it works, all the results and the limits: `docs/Model/21_modelV5_network_only_status.md` (and `.pdf`).

## Watch a machine

Double-click one of these in `dashboard/`, then choose a recording or the live sensors:

| | Windows | Mac |
|---|---|---|
| Uses the recordings on this computer (`rawdata/` in modelV4 and modelV5) | `Start Machine Guardian V5.bat` | `Start Machine Guardian V5 (Mac).command` |
| Needs no recordings: plays the saved measurements in `data/` | `Start Machine Guardian V5 (no data needed).bat` | `Start Machine Guardian V5 (Mac no data needed).command` |

Both give the same results. The second has no picture of the vibration.
 Without the screen:

```
python modelV5/live.py --replay B05                      a recording; with --board COM5, also on the board
```

Loading the board: `tinytpu/modelv5_link/README.md`.

## Run it

```
python modelV5/prep.py                                   recordings -> data/
python modelV5/train.py                                  a new folder in runs/, about a minute
python modelV5/evaluate.py                               tests the newest run against the model in use
python modelV5/fresh_test.py                             the fair tests on B10, B16 and B05
python modelV5/hardware_int4.py --run modelV5/runs/<run> export for the boards, with checks
cd modelV5 && python -m pytest tests
```

## What is where

| | |
|---|---|
| `config.py` | every setting, with the reason for it |
| `prep.py` | recordings to network inputs and labels |
| `pipeline.py` | healthy level, network inputs, status shown. `monitor()` is the part the live program uses |
| `live.py`, `board.py`, `dashboard/` | the live program, its link to a board, the live screen |
| `simulate.py` | simulated faults for training |
| `int4.py` | the network, and the INT4 calculation the TPU does |
| `train.py`, `page.py` | training, and its page of curves (`live.html` in the run's folder) |
| `evaluate.py` | the tests, and the chart `timelines.png` |
| `fresh_test.py` | the fair tests: their rules, their results, and where the recordings are from |
| `hardware_int4.py` | export for the boards |
| `runs/20261206-144714_int4/` | **the final run.** Beside it: the same with three other seeds, without INT4, and without simulated faults |
| `export/20261206-144714_int4/` | its networks for the boards |
| `runs/first_version/`, `export/first_version/` | the first modelV5, kept for the record |

modelV5 reads `modelV4/` (recordings, and the code in `modelV4/base`) and never changes it: `config.writable()` refuses, and
a test checks.

## Not done

- **Board:** the program is built (`tinytpu/modelv5_link/`), but nothing has run on a board or a real machine.
- **The final test.** The locked bearings (Paderborn B06, B07, B13, B17; Ottawa 4, 7, 15, 19) have not been touched. Besides them
  only Paderborn B14 and B15 are still new; they run at one speed.
