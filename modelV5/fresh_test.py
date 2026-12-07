"""The fair tests: the final networks on recordings that no network was trained on.

  python modelV5/fresh_test.py

  B10   test 1: new to the whole project, downloaded for it.
  B16   test 2: new as well, downloaded after test 1 was not passed and the set-up was repaired.
  B05   test 3: new as well, downloaded because B16 always ran at one speed.
  B01   a weaker test: no network was trained on it, but the project studied it at the very start, and the recording is odd
        (its log says the test ended at 09:13, the data go on until 10:59).

Test 1. The rules, written on 6 December 2026 before B10's vibration was opened:
  1. The networks are the 3 final ones of RUN, the ones exported for the chip. The model in use (its 3 final networks) and
     the simple rule take the same test.
  2. Nothing is adjusted: the set-up, the truth and the scores are those of the other bearings (prep.py, evaluate.py).
  3. It passes if all 3 networks show Failing by the end, and none shows a Warning or Failing while the bearing is healthy.
     That is what they did on the 7 bearings of evaluate.py.
  4. The result is reported whatever it is. After it B10 is no longer new: if the model is changed because of it, the next
     fair test needs another bearing.

What came out (RUN/fair_test_B10): B01 passed, B10 did NOT. All 3 networks caught B10's failure, without a false Failing. But
one gave a false Warning of 24 minutes, and in 14 healthy hours the status changed 105 times per network (the model in use:
8). The fault was in the set-up, not in the networks: the rig was stopped twice during it, and the 2 measurements taken at a
standstill ruined the correction for speed. pipeline.commission() leaves such measurements out now. With the same networks
that gives 5 changes and no false Warning: this is what the script computes today, and it is not a fair test any more.

Test 2. The rules, written on 6 December 2026 before B16's vibration was opened. Known by then, from its log and its speeds: the
machine starts cold, without a warm-up, and always runs at 2700 rpm. The bearing turned out damaged (both rings and the balls),
but it was a program error that ended the test, so the vibration may show no failure. The last measurement was taken after the
machine had stopped: it is left out for all (prep.bearing).
  1. The networks are the same 3, with the set-up as repaired after test 1. Nothing is adjusted for B16. The model in use and the
     simple rule take the same test.
  2. It passes if each of the 3 networks
       a. shows no Warning and no Failing while the bearing is healthy,
       b. changes its status at most once per healthy hour on average (in test 1 it was 7 times),
       c. is right at the end: it shows Failing if the vibration is then 2 times healthy for good, and at least a Warning if it
          is 1.41 times healthy for good. If it is not that loud there is no failure to catch, and passing would only show that
          the networks give no false alarms.
     With fewer than 5 healthy hours it cannot pass, as a and b would say too little.
  3. The result is reported whatever it is. After it B16 is no longer new.

What came out (RUN/fair_test_B16): it PASSED. All 3 networks caught the failure, without a false alarm, and the status never changed
in the 17.6 healthy hours (the model in use: 50 times). But it was easier than test 1: one speed, steady vibration, and then a
sudden loud failure, which the simple rule caught just as well. And it says nothing about the repair made after test 1, as there
was no stop in the set-up and no speed to correct for.

Test 3. The rules, written on 6 December 2026 before B05's vibration was opened. Known by then, from its log, speeds and loads: it
ran at changing speed, but only for 2.2 hours after the set-up. The bearing turned out damaged (the balls), but it was an error
message that ended the test, so the vibration may show no failure. And the rig put it through the same programme of speeds and
loads as B04, which the networks were trained on: the bearing is new, its conditions are not.
  1. Rules 1 and 2 of test 2 hold here too, except that 1 healthy hour is enough to pass. (2b then allows 2 changes of the status
     at most, so a single short Anomaly.)
  2. The result is reported whatever it is. After it B05 is no longer new.

What came out (RUN/fair_test_B05): it PASSED. The vibration did show a failure, in the last 11 minutes. All 3 networks caught it,
without a false alarm, and the status never changed in the 1.9 healthy hours (the model in use: 24 times). Knowing B04's programme
was no help: the networks trained without B04 do about as well (TWIN). What no new bearing has tested yet is the repair itself, as
none was stopped during its set-up.

B10, B16 and B05 are from huggingface.co/datasets/Nounours777/Paderborn-bearing (folder data/, revision 29c8b14099dd), a lossless
copy of the data set the other bearings are from (Zenodo 10.5281/zenodo.10805042, CC BY 4.0). To make a feature table again, put
the bearing's 5 files into modelV5/rawdata/paderborn/<bearing> (1.3, 2.4 and 0.5 GB, not in git) and delete its CSV in data/.

Writes fresh_test.json, fresh_test.png (B10: the model in use, modelV5 as it was tested, and modelV5 now), fresh_test_B16.png and
fresh_test_B05.png into RUN.
"""
import json

import config as c
import evaluate as E
import pipeline as F
import prep
import anomaly_baseline as ab                      # modelV4/base

RUN = c.RUNS / "20261206-144714_int4"
PASSED = {"B10": False, "B16": True, "B05": True, "B01": True}         # what came out when each test was run
HOURS = {"B16": 5, "B05": 1}                        # tests 2 and 3: the healthy hours it takes to pass
TWIN = {"B10": "B11", "B05": "B04"}                 # a training bearing that the rig put through the same speeds


def rules(b, networks, hours, rows):
    """Which of its test's conditions modelV5 keeps. networks: evaluate.score() of each network; rows: prep.paderborn_rows()."""
    loud_at_end = lambda x: F.lasting(rows["U"].max(1), x) is not None
    kept = {"no_false_alarm": all(r["false_warning_rows"] == 0 for r in networks),
            "right_at_the_end": all(r["caught"] if b not in HOURS or loud_at_end(c.FAULT_X) else
                                    r["warning_min_before_end"] is not None or not loud_at_end(c.DEV_X) for r in networks)}
    if b in HOURS:
        kept |= {"at_most_1_change_per_hour": all(r["status_changes"] <= hours for r in networks), "enough_healthy_hours": hours >= HOURS[b]}
    return kept


def worst(levels, scores):
    """The levels of the network that did worst."""
    return levels[max(range(len(scores)), key=lambda i: (scores[i]["false_warning_rows"], scores[i]["status_changes"]))][0]


def short(networks):
    return "; ".join(f"caught {n['caught']}, false Warning {n['false_warning_rows']} measurements, {n['status_changes']} status changes, "
                     f"Failing {n['failing_min_before_end']:.1f} minutes before the end" for n in networks)


def main():
    systems = {"modelV5": E.model_v5(RUN, c.SEEDS), "in use": E.in_use, "simple rule": E.simple_rule}
    res, tables, truths = {}, {}, {}
    for b in ("B10", "B16", "B05", "B01"):
        rows, info = prep.paderborn_rows(b)
        d, t = tables[b], truths[b] = prep.bearing(b)[0], E.truth(rows, info)
        hours, cases = E.healthy_hours(t), {name: E.run_cases(f, {b: d}, {b: t}) for name, f in systems.items()}
        networks = {name: [E.score(*r, t) for r in f(b, d, E.set_up(d))] for name, f in systems.items()}
        kept = rules(b, networks["modelV5"], hours, rows)
        res[b] = {"passed_when_run": PASSED[b], "rules_met_now": kept, "truth": info, "healthy_hours": hours, "systems": cases, "networks": networks}
        when = lambda k: f"{info[k + '_min_before_end']:.0f} minutes before the end" if info[k + "_row"] < info["rows"] else "never"
        print(f"\n{b}: {'PASSED' if PASSED[b] else 'NOT passed'} when it was run. Rules met now: {kept}\n{info['rows']} measurements, {hours:.1f} hours healthy; damage: "
              f"{when('damage')}, faulty: {when('fault')}; loudest before damage {info['loudest_before_damage_x']:.2f}x, at the end "
              f"{info['loudest_at_end_x']:.1f}x")
        for name, r in cases.items():
            E.show(name, r)
            print("   per network:", short(networks[name]))
        if b in TWIN:
            res[b]["networks_without_twin"] = [E.score(*r, t) for r in systems["modelV5"](TWIN[b], d, E.set_up(d))]
            print(f"   modelV5's networks trained without {TWIN[b]}:", short(res[b]["networks_without_twin"]))
    res = json.loads(json.dumps(res), parse_constant=lambda nan: None)                # JSON has no nan
    (RUN / "fresh_test.json").write_text(json.dumps(res, indent=1) + "\n")

    d, as_tested = tables["B10"], ab.prepare(prep.paderborn_table("B10"))        # as_tested: the standstills still in the set-up
    shown = lambda name, d: systems[name]("B10", d, E.set_up(d))[2][0]           # the third network: the one that did worst
    same_rows = as_tested.measurement_id.isin(d.measurement_id)
    levels = {"model in use": shown("in use", as_tested)[same_rows], "modelV5 as tested": shown("modelV5", as_tested)[same_rows],
              "modelV5 now": shown("modelV5", d)}
    E.timelines(RUN / "fresh_test.png", {"B10": truths["B10"]}, {name: {"B10": lv} for name, lv in levels.items()})
    for b in HOURS:
        d = tables[b]
        levels = {label: worst(systems[name](b, d, E.set_up(d)), res[b]["networks"][name])
                  for label, name in (("model in use", "in use"), ("modelV5", "modelV5"))}
        E.timelines(RUN / f"fresh_test_{b}.png", {b: truths[b]}, {name: {b: lv} for name, lv in levels.items()})
    print(f"\nwritten to {RUN.name}: fresh_test.json, fresh_test.png, fresh_test_B16.png, fresh_test_B05.png")


if __name__ == "__main__":
    main()
