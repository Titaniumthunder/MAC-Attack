// node Alex/dashboard/test_parse.js
const assert = require("assert");
const { parseLog, runState } = require("./parse.js");

const log = `replay: saved features of recorded bearing B08
model modelV3 20261118-230616_A_int4 seed 0 INT4; source B08
2022-02-04 15:00:34  commissioning: 1 measurements
2022-02-04 15:59:38  Anomaly  health  98.1 %  score/threshold   1.06
2026-12-02 11:00:00.123456: warning: speed 400 rpm is outside the training range 748-3001
some numpy warning
2022-02-05 01:20:58  Failing  health  13.9 %  score/threshold   8.23  TEMPERATURE RISING FAST
2022-02-05 01:21:20  Normal   health 100.0 %  score/thr`;

let p = parseLog(log);
assert.strictEqual(p.source, "B08");
assert.strictEqual(p.note, "saved features of recorded bearing B08");
assert.strictEqual(p.commissioning, 1);
assert.deepStrictEqual(p.rows.map(r => [r.level, r.health, r.score, r.hot]),
  [["Anomaly", 98.1, 1.06, false], ["Failing", 13.9, 8.23, true]]);    // the half-written last line is left out
assert.strictEqual(p.rows[1].t, "2022-02-05 01:20:58");
assert.strictEqual(p.warnings.length, 1);
assert.strictEqual(runState(p, 1), "running");
assert.strictEqual(runState(p, 200), "stalled");
p = parseLog(log + "\nend: 2 measurements after the baseline start; last Failing, health 13.9 %\n");
assert.strictEqual(runState(p, 200), "finished");
assert.strictEqual(runState(parseLog(""), 0), "waiting");
assert.strictEqual(runState(parseLog("2022-02-04 15:00:34  commissioning: 7 measurements\n"), 0), "commissioning");
console.log("parse.js: all checks passed");
