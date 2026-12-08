# modelV5: the network decides the status

> **IN USE:** the live programs and both boards still run **modelV3's INT4 network with modelV4's rules**. modelV5 now has its own live program, live screen and board program, tested on recordings and in the chip simulator. It has not run on a board or a real machine yet.

## 1. In short

In the model in use, a detector on the processor decides Normal, Anomaly and Warning. The network only adds Failing and the health %. In modelV5 the detector is gone. 100 healthy measurements set the machine up, and after that **the network alone decides the status and the health**.

This is the second version of modelV5. The first one still had the detector's score among its inputs and mostly copied it (section 9).

| | model in use | modelV5 |
|---|---|---|
| Failures caught | 21 of 21 | 21 of 21 |
| Status changes while the machine was healthy (flicker) | 316 | **8** |
| False Warnings in 17 hours of healthy running | 3, lasting 107 minutes in all | **none** |
| Warning: accuracy / F1 | 93.7 % / 94.8 % | **99.1 % / 99.2 %** |
| Failing: accuracy / F1 | 98.2 % / 98.4 % | **99.2 % / 99.3 %** |
| Health shown when bearing B12 failed | 83 % | **23 %** |
| Work for the TPU per measurement | 1,096 commands | **408 commands** |

There were 7 bearings, each tested with 3 networks (trained from different random starts), so 21 tests. Counts are per network.

What it costs: when a bearing fails suddenly, Warning and Failing come up to 2 minutes later. On B09, Failing comes 6 to 13 minutes later, with more than 10 hours still to go.

> **Caution:** these scores are a little too good, because modelV5 was developed on the same 7 bearings, and a simple rule without a network does about as well (section 6.5). On **new bearings** it caught all three failures and passed **2 of 3 fair tests** (section 7). In the first it flickered and gave a false Warning, because of a bug in the set-up that is now fixed. In the other two it did neither.

## 2. What you can claim

Safe to say, for example on a resume:

- Trained a 380-parameter INT4 neural network that decides a machine's status from its vibration, and verified it bit-exact on our Tiny-TPU chip's Verilog in simulation.
- In blind tests on three bearings it had never seen, it caught all three failures. In the last two it ran 19 healthy hours without a false alarm or any flicker.
- On the bearings it was developed on, it cut status flicker from 316 changes to 8, and false warnings from 107 minutes to none, over 17 hours of healthy recordings compared with our previous model.

Not safe to say:

- That it beats ordinary methods. A simple rule does as well here.
- That modelV5 runs on the board. modelV3 does, modelV5 so far only in the simulator.
- "99 % accurate" without adding that it was measured on the 7 bearings used to develop it.
- That it passed every blind test (it was 2 of 3), or that it works on other machines. All bearings are from one rig.

## 3. What it looks like

Each bearing's whole test, with the model in use on top and modelV5 below it. Taller and redder is worse. The thin yellow lines in the green are the flicker. Every bearing was judged by a network that never saw it in training.

![Status over each bearing's life, model in use and modelV5](../../modelV5/runs/20261206-144714_int4/timelines.png)

## 4. How it works

### 4.1 Set-up, once per machine

The machine runs normally for 100 measurements. A measurement is 1.6 seconds of vibration. They give the machine's own healthy level: how loud it is overall and in three frequency bands, at its speed. Measurements in which the machine stands still are left out. For the next 200 measurements that level may still drop, because a new bearing gets quieter as it runs in. Then it stays fixed.

### 4.2 Every measurement after that

1. The processor works out how loud the vibration is: overall, and in the bands 10 to 1,000 Hz, 1 to 5 kHz and 5 to 15 kHz.
2. It compares each with the healthy level. 1 means healthy, 2 means twice as loud.
3. The network gets these four numbers for now, averaged over the last 4 measurements, and averaged over the last 32. That makes 12 inputs.
4. The network, on the TPU, calls the measurement healthy, developing or faulty, and gives a health value.
5. The screen shows:

| Status | When |
|---|---|
| Normal | The network called this measurement healthy |
| Anomaly | The network did not call it healthy |
| Warning | 6 of the last 8 were not called healthy. Goes off after 60 healthy ones in a row |
| Failing | 3 in a row were called faulty. Stays on |
| No reading | The vibration or the speed is under a third of the set-up's: the machine is stopped, or a sensor is loose or dead. If Failing was on, it stays shown |

The health % is the middle one of the network's last 9 health values and never goes back up. It is trained to be 100 % up to 1.4 times the healthy loudness, 50 % at 2 times and 0 % at 8 times.

### 4.3 The network

12 inputs, two hidden layers of 16 and 8, and 4 outputs: 380 parameters. The weights are INT4, whole numbers from -7 to 7, because that is what the TPU multiplies. The TPU does every multiplication and sum, and the processor rescales the results between the layers.

The model in use has 1,044 parameters. modelV5 is smaller because a bigger network was hardly better. During development, eight sizes were tried on the 7 bearings. All of them caught every failure, without a false Warning or Failing. This is the old size next to the chosen one, 10 networks of each:

| Hidden layers | 32 and 16 (old size) | 16 and 8 (chosen) |
|---|---|---|
| Parameters | 1,012 | **380** |
| TPU commands per measurement | 1,064 | **408** |
| Failures caught | all | all |
| False Warnings and false Failings | none | none |
| Harder tests (a short set-up, or a sensor that reads wrong): measurements with a false Warning | **97** | 112 |

The last row is the average per network. Training the small one twice as long, as for the final networks, brought it down to 74. The bigger one was not trained that long. These trials are not kept.

### 4.4 How it learned

- **Data.** 7 Paderborn bearings that ran until they failed. Each test network learned from 6 of them and was tested on the seventh.
- **The right answers** were judged with hindsight, from the whole recording. Damage starts when the vibration has risen to 1.25 times healthy and stays up. It is "developing" from 1.41 times and "faulty" from 2 times. The detector plays no part.
- **Simulated faults.** 5 of the 7 bearings went from healthy to faulty in about a minute, so there are few examples of slow damage. Training adds made-up slow rises and passing knocks to real healthy measurements. All testing is on real failures.

### 4.5 The live screen

It opens in the browser with a double-click, on Windows and on a Mac. There are two versions of each: one plays the recordings on the computer, the other needs no recordings and plays the saved measurements. Both give the same results, and both can use live sensors.

The picture "Inside the network" shows each measurement going through the network. It is not only decoration: the numbers are the ones the network computed, and an automatic test checks that on every measurement of B05. The picture runs far slower than the network does.

## 5. What was improved

| Problem | Cause | Fix | Before and after |
|---|---|---|---|
| Flicker | The detector's limit was so tight that normal ups and downs crossed it | The network sees averages too, and it takes 6 of 8 measurements to switch Warning on and 60 to switch it off | 316 status changes, now 8 |
| The network copied the detector | Its inputs and its right answers came from the detector | Neither does now | The network decides alone |
| Too sensitive to the set-up | Small differences from the set-up looked huge | Inputs say "how many times louder". Simulated faults teach what is small | Sensor reading 22 % high: false Failing on 5 of 7 bearings, now none |
| A short knock switched Failing on for good | The network's averages made 2 bad measurements look like more | Trained on knocks that pass | Knock of 2 measurements, 10 times louder: 13 of 18, now 0 of 18 |
| B12 was noticed late | B12 got quieter after its set-up, so its healthy level was too high | The level may drop while running in | Warning 41 minutes before the end, now 63 |
| Stopping the machine (new in modelV5, found in the last check) | The healthy level followed the silence, so normal running looked faulty | Readings under a third of healthy do not count, and the level is fixed after running in | Failing stuck on after a stop: 18 of 18, now 0 of 18 |
| Flicker on a new bearing (found by the first fair test) | Two measurements at a standstill spoiled the set-up's correction for speed | The set-up leaves them out | B10: 105 status changes, now 5 |
| Stopping the machine, if the speed then reads almost 0 (found by the first fair test) | The correction for speed made silence look loud | A measurement counts only if the speed is at least a third of the set-up's | Failing stuck on after the stop: 15 of 18, now 0 of 18 |
| Slow training | Networks were trained one by one | All 24 side by side | 5 minutes, now 1 |

## 6. Results

### 6.1 How it was tested

Every bearing was judged only by networks that never saw it. The model in use took exactly the same tests. Healthy running means everything from the end of the set-up until 20 measurements before the damage starts. That is 17 hours, or 3,267 measurements about 18 seconds apart. Any Warning or Failing in it is false.

### 6.2 Accuracy, precision, recall and F1

| Warning: is there damage? | Accuracy | Precision | Recall | Specificity | F1 |
|---|---|---|---|---|---|
| model in use | 93.67 % | 93.51 % | 96.06 % | 90.11 % | 94.77 % |
| **modelV5** | **99.11 %** | **100.00 %** | **98.51 %** | **100.00 %** | **99.25 %** |
| modelV5, trained again from 3 other random starts | 99.19 % | 100.00 % | 98.65 % | 100.00 % | 99.32 % |
| simple rule, no network | 99.01 % | 100.00 % | 98.35 % | 100.00 % | 99.17 % |

| Failing: is it faulty? | Accuracy | Precision | Recall | Specificity | F1 |
|---|---|---|---|---|---|
| model in use | 98.18 % | 99.87 % | 96.94 % | 99.83 % | 98.38 % |
| **modelV5** | **99.17 %** | **100.00 %** | **98.55 %** | **100.00 %** | **99.27 %** |
| modelV5, trained again from 3 other random starts | 99.07 % | 100.00 % | 98.37 % | 100.00 % | 99.18 % |
| simple rule, no network | 99.26 % | 100.00 % | 98.70 % | 100.00 % | 99.35 % |

Higher is better in every column. **Precision:** of the alarms given, how many were real. **Recall:** of the damaged measurements, how many had the alarm on. **Specificity:** of the healthy ones, how many had no alarm. **F1:** precision and recall in one number.

The same as counts, for all 3 networks together:

| | Right alarms | False alarms | Missed | Rightly quiet |
|---|---|---|---|---|
| Warning, model in use | 13,971 | 969 | 573 | 8,832 |
| Warning, modelV5 | 14,327 | 0 | 217 | 9,801 |
| Failing, model in use | 13,660 | 18 | 431 | 10,620 |
| Failing, modelV5 | 13,886 | 0 | 205 | 10,638 |

### 6.3 Bearing by bearing

In minutes before the end of the test, so higher is earlier. Where the 3 networks differ, all values are given.

| Bearing | Damage starts | Faulty | Warning, in use | Warning, modelV5 | Failing, in use | Failing, modelV5 |
|---|---|---|---|---|---|---|
| B02 | 78 | 77 | 114 (false) | 76, 75, 76 | 76 | 76, 75, 76 |
| B03 | 21 | 20 | 20 | 19 | 20 | 18 |
| B04 | 211 | 210 | 210 | 209 | 210 | 209 |
| B08 | 215 | 215 | 215 | 214 | 214 | 214 |
| B09 | 674 | 646 | 653, 646, 646 | 653, 662, 662 | 653, 646, 646 | 640 |
| B11 | 340 | 339 | 340 | 339 | 339 | 339 |
| B12 | 65 | 51 | 41 | **63** | 33, 33, 3 | **43, 48, 41** |

On B02 the model in use warned 36 minutes before anything was wrong. With hindsight the vibration was normal then, so modelV5 rightly does not.

### 6.4 Harder tests

| Test | model in use | modelV5 |
|---|---|---|
| Set-up with only 30 measurements | 1,345 measurements with a false Warning | **90** |
| Sensor reads 18 % low after the set-up | 18 of 21 failures caught, 3,190 false | **21 of 21, 0 false** |
| Sensor reads 10 % low | 20 of 21 caught, 1,611 false | **21 of 21, 0 false** |
| Sensor reads 11 % high | False Failing on 1 of 7 bearings, 1,792 false | **No false Failing, 86 false** |
| Sensor reads 22 % high | False Failing on 5 of 7 bearings, 2,989 false | **No false Failing, 819 false** |
| A knock of 2 measurements, 2 to 10 times louder | Failing stuck on in 2 to 13 of 18 tests (more the louder it is) | **0 of 18** |
| A knock of 3 measurements, 2 to 10 times louder | Failing stuck on in 15 to 18 of 18 | 12 to 18 of 18 |
| A rise of 1.2 times that stays: is Failing on? | In 83 % of tests | **0 %** |
| A rise of 2 times that stays: is Failing on? | 100 % | 100 % |
| Machine stopped for 120 measurements, speed reads 1 rpm | Failing stuck on in 18 of 18 | **"No reading" during it, 0 of 18 later** |
| The same, but the speed reading stays as it was | Warning during the stop. 3 of 18 warn 90 measurements later | **"No reading" during it, 0 of 18 later** |
| Half as loud for 120 measurements, while running in | 3 of 18 warn 90 measurements later | 15 of 18 |
| Half as loud for 120 measurements, after running in | 3 of 12 | **0 of 12** |

"False" counts are measurements with a false Warning, out of 3,267. The tests of 18 use the 6 bearings with enough healthy running, and the tests of 12 use 4.

### 6.5 What each part is worth

| | Warning F1 | Failing F1 | False Warnings, sensor 11 % high | False Warnings, sensor 22 % high |
|---|---|---|---|---|
| **modelV5** | 99.25 % | 99.27 % | 86 | 819 |
| without INT4 | 99.09 % | 99.49 % | 41 | 793 |
| without simulated faults | 99.02 % | 99.54 % | 1,229 | 3,111 |
| simple rule, no network | 99.17 % | 99.35 % | 0 | 96 |

- **INT4 costs nothing that can be measured.**
- **The simulated faults** are what makes the network put up with a sensor that reads high.
- **The simple rule does about as well as the network.** It gives Warning when the last 32 measurements average 1.41 times healthy, and Failing when the last 4 are all twice as loud. So the gain over the model in use comes from better inputs, better training answers and better status rules, not from the network being clever. On these bearings, loudness says nearly everything.

### 6.6 On the chip

- The integer version gives the same status as the trained network in all 26,829 measurements.
- On the real chip design (its Verilog) in Vivado's simulator, run by the ZedBoard's own test program, all 3 networks gave exactly the right numbers for all 64 test measurements.
- The network takes 14 microseconds there, against 37 for the model in use. In practice this hardly matters: working out the loudness takes 163 ms on the ZedBoard and 79 ms on the ZCU104.

## 7. The fair tests

A fair test needs a bearing that nobody has looked at. There have been three, all from the same rig. Each time the rules were written down before the bearing's vibration data was opened, and nothing was adjusted for it. The 3 final networks took the tests, the ones meant for the chip. They were trained on the 7 other bearings.

| | First test: B10 | Second test: B16 | Third test: B05 |
|---|---|---|---|
| **Passed?** | **No** | **Yes** | **Yes** |
| Speed | changing | constant | changing |
| Failure caught | by all 3 networks | by all 3 networks | by all 3 networks |
| False Failing while healthy | none | none | none |
| False Warning while healthy | 1 of 3 networks, 24 minutes | none | none |
| Status changes while healthy | 105 in 14 hours | **0 in 17.6 hours** | **0 in 1.9 hours** |
| The same for the model in use | 8 | 50 | 24 |

### 7.1 First test, B10: not passed

B10 ran for 19 hours, until the rig's vibration limit ended the test. To pass, all 3 networks had to show Failing by the end, and none was allowed to show a Warning or Failing while the bearing was healthy.

All 3 networks caught the failure, but one of them gave a false Warning. All 3 also flickered more than the model in use. The simple rule without a network passed.

![Status over B10's life: the model in use, modelV5 as tested, and modelV5 now](../../modelV5/runs/20261206-144714_int4/fresh_test.png)

| | model in use | modelV5 as tested | modelV5 now |
|---|---|---|---|
| Failure caught | 3 of 3 | 3 of 3 | 3 of 3 |
| Failing comes on, minutes before the end | 187 | 188 | 188 |
| False Failing in 14 healthy hours | none | none | none |
| False Warning in 14 healthy hours | none | **1 of 3 networks, for 24 minutes** | none |
| Status changes while healthy, per network | 8 | **105** | 5 |
| Health shown at the end | 27 to 36 % | 4 % | 4 % |

| | Accuracy | Precision | Recall | Specificity | F1 |
|---|---|---|---|---|---|
| Warning, model in use | 99.84 % | 100.00 % | 99.10 % | 100.00 % | 99.55 % |
| Warning, modelV5 as tested | 99.17 % | 96.10 % | 99.46 % | 99.11 % | 97.75 % |
| Warning, modelV5 now | 99.87 % | 100.00 % | 99.28 % | 100.00 % | 99.64 % |
| Failing, model in use | 99.90 % | 100.00 % | 99.46 % | 100.00 % | 99.73 % |
| Failing, modelV5 as tested | 99.97 % | 100.00 % | 99.82 % | 100.00 % | 99.91 % |
| Failing, modelV5 now | 99.97 % | 99.82 % | 100.00 % | 99.96 % | 99.91 % |

### 7.2 Why, and what was fixed

The network was not the problem. The set-up was. B10's rig was stopped twice during it, so 2 of the 100 measurements were taken at a standstill. They gave the set-up a wrong idea of how loudness grows with speed, and from then on normal fast running looked too loud.

The set-up now leaves out measurements at a standstill. The networks are the same, and nothing changes for the 7 other bearings, as none stood still in its set-up. With this fix the model in use changes status 14 times on B10.

Looking into this turned up a second bug. When the machine stopped after its set-up and the speed read almost 0, Failing came on and stayed on. That is fixed too. The model in use has the same weakness, but the live program already skips measurements at 0 rpm.

"modelV5 now" is not a fair test, because the fix was made after seeing B10. A new one took another new bearing.

### 7.3 Second test, B16: passed

B16 ran for 20 hours, always at 2,700 rpm. Its last measurement is left out: the machine had stopped by then. The same 3 networks took the test, with the set-up as fixed. Because of B10, flicker now counted too. To pass, each network had to

- show no Warning and no Failing while the bearing was healthy,
- change its status at most once per healthy hour, on average,
- show Failing at the end, if the vibration was at least twice healthy by then.

**It passed.** All 3 networks showed Normal for 17.6 hours without a break. When the vibration doubled, they showed Failing within a minute and a half.

![Status over B16's life: the model in use and modelV5](../../modelV5/runs/20261206-144714_int4/fresh_test_B16.png)

| | model in use | modelV5 | simple rule |
|---|---|---|---|
| Failure caught | 3 of 3 | 3 of 3 | yes |
| Warning comes on, minutes before the end | 102 | 100 | 99 |
| Failing comes on, minutes before the end | 100 | 99 | 99 |
| False Warning or Failing in 17.6 healthy hours | none | none | none |
| Status changes while healthy | 50 | **0** | 0 |
| Health shown at the end | 8 to 9 % | 4 to 5 % | 0 % |

| | Accuracy | Precision | Recall | Specificity | F1 |
|---|---|---|---|---|---|
| Warning, model in use | 99.88 % | 100.00 % | 98.63 % | 100.00 % | 99.31 % |
| Warning, modelV5 | 99.75 % | 100.00 % | 97.13 % | 100.00 % | 98.54 % |
| Warning, simple rule | 99.69 % | 100.00 % | 96.48 % | 100.00 % | 98.21 % |
| Failing, model in use | 99.98 % | 100.00 % | 99.80 % | 100.00 % | 99.90 % |
| Failing, modelV5 | 99.90 % | 100.00 % | 98.79 % | 100.00 % | 99.39 % |
| Failing, simple rule | 99.95 % | 100.00 % | 99.40 % | 100.00 % | 99.70 % |

The model in use has slightly better scores here, because it warns up to 2 minutes sooner. modelV5 is the steadier one.

### 7.4 Third test, B05: passed

B16 always ran at one speed, so this test took B05, the last unused bearing at changing speed apart from the locked ones. It is short. The rules were the same as for B16.

**It passed.** All 3 networks showed Normal for the 1.9 healthy hours without a break. Then, about 11 minutes before the end, the vibration suddenly doubled, and they showed Failing within 2.5 minutes.

![Status over B05's life: the model in use and modelV5](../../modelV5/runs/20261206-144714_int4/fresh_test_B05.png)

| | model in use | modelV5 | simple rule |
|---|---|---|---|
| Failure caught | 3 of 3 | 3 of 3 | yes |
| Warning comes on, minutes before the end | 15 | 10, 9, 10 | 8 |
| Failing comes on, minutes before the end | 10 | 10, 8, 10 | 8 |
| False Warning or Failing in 1.9 healthy hours | none | none | none |
| Status changes while healthy | 24 | **0** | 0 |
| Health shown at the end | 12 to 14 % | 7 to 12 % | 14 % |

| | Accuracy | Precision | Recall | Specificity | F1 |
|---|---|---|---|---|---|
| Warning, model in use | 100.00 % | 100.00 % | 100.00 % | 100.00 % | 100.00 % |
| Warning, modelV5 | 99.01 % | 100.00 % | 88.89 % | 100.00 % | 94.12 % |
| Warning, simple rule | 97.52 % | 100.00 % | 72.22 % | 100.00 % | 83.87 % |
| Failing, model in use | 99.76 % | 96.97 % | 100.00 % | 99.74 % | 98.46 % |
| Failing, modelV5 | 99.45 % | 97.85 % | 94.79 % | 99.83 % | 96.30 % |
| Failing, simple rule | 98.58 % | 100.00 % | 81.25 % | 100.00 % | 89.66 % |

Recall looks low because only 36 measurements were damaged, so each measurement of delay costs 3 %. The model in use warned 4 minutes before the vibration rose, while it was still normal. One case cannot tell whether it noticed something or was lucky.

### 7.5 What the tests show, and what they do not

They show:

- **It catches failures on new bearings.** All 3 networks caught all three, without a false Failing.
- **It is steady.** In the last two tests the status never changed in 19.5 healthy hours. With the model in use it changed 74 times.
- **It copes with a bad set-up.** Take only 30 measurements of set-up, or a sensor that reads 18 % low to 22 % high after it (5 tests per bearing, as in section 6.4). On B16 and B05 modelV5 still gave no false alarm. The model in use gave false Warnings in 9 of these 10 tests, and in 2 a false Failing.

They do not show:

- **That the network beats a simple rule.** The simple rule passed all three tests. On B05 it was up to 2 minutes slower.
- **That the fix made after B10 works on another bearing.** It is about stops during the set-up, and neither B16 nor B05 had one.
- **How early it warns.** Errors cut B16's and B05's tests short, so nobody knows how much longer they would have run.
- **That it works on other machines,** or at speeds it does not know (section 10).

B01 was tested too, and all 3 networks caught its failure without a false alarm. It counts for less: the project studied it at the very start, and only 11 minutes of it are healthy running.

## 8. What Hugging Face added

- **Accelerate** is the one Hugging Face tool that was available. It spreads training over several graphics cards. This network trains in a minute on one processor core, so there was nothing to gain.
- **The Hub** had a useful find: the dataset `Nounours777/Paderborn-bearing` (licence CC BY 4.0), a copy of all 17 recordings from the Paderborn rig. Its recordings of B10, B16 and B05 made the fair tests possible. Someone else uploaded it, and it has not been compared with Paderborn's own files.

## 9. Corrections to earlier versions of this report

| It said | In fact |
|---|---|
| The network decides every level | It did, but from the detector's score. A two-step rule on that score gave the same answer for 97 % of the measurements |
| Earlier warnings on B02, B08 and B12 | Mostly false: the vibration was quieter than usual or had short bursts |
| Warning F1 of 0.996, against 0.991 | Not a fair comparison. The right answers came from the detector itself |
| B09's early Warning counts as false | It was right: B09's damage starts just after its set-up |
| Better overall than the model in use | Worse: 516 measurements with a false Warning against 323, and 7 Warnings taken back against 2 |
| Stopping the machine does no harm | Only if the speed reading stayed as it was. Where it read almost 0, Failing stuck on in 15 of 18 tests. Now fixed |

## 10. Limits

- **Few fair tests.** 3 bearings, 2 of them passed (section 7).
- **The right answers are about loudness.** Nobody opened the bearings during the tests, so "damage" means a lasting rise in vibration. The one independent fact is that all 7 bearings did fail.
- **One test rig, which replays its programme.** Some bearings ran at the very same speeds: B02 and B03, B04 and B05, B10 and B11. So being tested on one of a pair shows a new bearing, but not new running conditions. The networks trained without B04 and B11 did about as well on B05 and B10. The other rig's recordings (Ottawa) were only used as a check. Both models got all of them right.
- **A disturbance of 3 measurements or more** counts as a fault and leaves Failing on.
- **Redo the set-up** if the sensor was moved, or if the machine mostly ran idle during the first 300 measurements. Otherwise a false Warning can come on and stay.
- **Two changes since the fair tests.** Failing now stays shown when the machine stops, and an error with newer versions of pandas, a Python library, was fixed. The tests in sections 6.2 to 6.4 and 7 were run again on 7 December with the same results, but `pipeline.py` no longer matches the fingerprint recorded with the fair tests.
- **Mac.** The first use on a Mac, on 7 December, found two bugs: the files to double-click were not allowed to run, and the program stopped at the end of the set-up with a newer pandas. Both are fixed, but a whole run on a Mac has not been confirmed yet.
- **Speed.** The healthy level only adjusts for speed if the speed varied during the set-up. Much slower than in the set-up, damage can be missed.
- **Not done:** a run on a board and on a real machine. modelV4's separate temperature rule is not part of modelV5.
- The locked test bearings (Paderborn B06, B07, B13, B17 and Ottawa 4, 7, 15, 19) have not been touched.

## 11. Files and commands

| File in modelV5/ | What it does |
|---|---|
| `config.py` | Every setting, with the reason for it |
| `prep.py` | Recordings to inputs and right answers (`data/`) |
| `pipeline.py` | Healthy level, network inputs, status shown. `monitor()` is the part the live program uses |
| `live.py`, `board.py` | The live program, and its link to a board |
| `dashboard/` | The live screen (section 4.5). Double-click a `.bat` file on Windows or a `.command` file on a Mac. Those with "no data needed" in the name need no recordings |
| `simulate.py` | Simulated faults for training |
| `int4.py` | The network, and the INT4 calculation the TPU does |
| `train.py` | Training. Makes a new folder in `runs/` |
| `evaluate.py` | All the tests in section 6, and the chart |
| `fresh_test.py` | The fair tests (section 7), with their rules |
| `hardware_int4.py` | Export for the boards (`export/`), with checks |
| `tests/` | 80 automatic tests |
| `runs/20261206-144714_int4/` | The final run: networks, results, chart, chip simulation |
| `runs/first_version/` | The first modelV5, kept for the record |

```
python modelV5/prep.py
python modelV5/train.py
python modelV5/evaluate.py --run modelV5/runs/20261206-144714_int4
python modelV5/fresh_test.py
python modelV5/hardware_int4.py --run modelV5/runs/<a new run>
cd modelV5
python -m pytest tests
```
