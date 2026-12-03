"""The live demo without a board: modelV4/live.py --sensor with the "board" backend, talking over a virtual serial pair
to the PC build of the sensor program, which serves chainsim windows (healthy ones, then late ones of the same bearing)
as the ADC. live.py also checks every result on that same board (BOARD_PORT). Its status page and printed lines go to a
temporary folder; the lines are read back with the dashboard's parser (Alex/dashboard/parse.js).
usage: test_live_board.py <folder with board_sensor>"""
import json, os, subprocess, sys, tempfile, time, tty
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
BUILD = Path(sys.argv[1])
VEC = REPO / "modelV4" / "chainsim" / "spec" / "testvectors"
HEALTHY = [VEC / f"healthy_{i}.adc.bin" for i in range(4)]
LATE = [VEC / f"late_{i}.adc.bin" for i in range(4)]
WINDOWS = HEALTHY * 30 + LATE * 3                                       # 120 healthy (100 commission), 12 late
fails = 0


def check(ok, what):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {what}", flush=True)
    fails += not ok


with tempfile.TemporaryDirectory() as tmp:
    tmp = Path(tmp)
    cfg = json.loads((REPO / "modelV4" / "sensor_board_example.json").read_text())
    cfg["interval_s"] = 0.0
    (tmp / "sensor.json").write_text(json.dumps(cfg))
    master, slave = os.openpty()
    tty.setraw(slave)
    port = os.ttyname(slave)
    board = subprocess.Popen([str(BUILD / "board_sensor")], stdin=master, stdout=master,
                             env={**os.environ, "FAKE_WINDOW": ":".join(map(str, WINDOWS)), "FAKE_RPM": "2700",
                                  "FAKE_CAPTURE_MS": "100"})     # long enough for two Hall pulses
    os.close(master)
    # live.py unchanged; only its status page is put in the temporary folder instead of modelV4/
    run = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv.pop(1)); import config as c; "
           "tmp = Path(sys.argv.pop(1)); import live; c.HERE = tmp; live.main()")
    log = (tmp / "live.log").open("w")
    live = subprocess.Popen([sys.executable, "-u", "-c", run, str(REPO / "modelV4"), str(tmp), "--model",
                             str(REPO / "modelV4/v3/export/20261118-230616_A_int4_int4/seed0"), "--sensor",
                             str(tmp / "sensor.json")], stdout=log, stderr=subprocess.STDOUT,
                            env={**os.environ, "BOARD_PORT": port, "PYTHONDONTWRITEBYTECODE": "1"})
    try:
        end, lines = time.monotonic() + 240, []
        while time.monotonic() < end and live.poll() is None:
            lines = (tmp / "live.log").read_text().split("\n")[:-1]
            if sum("  board: " in t for t in lines) >= len(WINDOWS) - 99:
                break
            time.sleep(0.5)
    finally:
        live.kill(); live.wait(); board.kill(); board.wait(); os.close(slave)
    text = "\n".join(lines) + "\n"
    (tmp / "live.log").write_text(text)
    parsed = json.loads(subprocess.run(
        ["node", "-e", "const {parseLog}=require(process.argv[1]); process.stdout.write(JSON.stringify("
                       "parseLog(require('fs').readFileSync(process.argv[2],'utf8'))))",
         str(REPO / "Alex/dashboard/parse.js"), str(tmp / "live.log")], capture_output=True, text=True, check=True).stdout)
    rows = parsed["rows"]
    same = sum("  board: same result" in t for t in lines)
    differs = [t for t in lines if "DIFFERS" in t or "  board: " in t and "same result" not in t]
    check(parsed["commissioning"] == 99, f"commissioning: {parsed['commissioning']} measurements shown before the baseline")
    n_healthy = 120 - 99
    check(len(rows) >= n_healthy + 12 and all(r["level"] == "Normal" for r in rows[:n_healthy]),
          f"dashboard parser: {len(rows)} rows; the {n_healthy} healthy ones are Normal")
    after = [r["level"] for r in rows[n_healthy:n_healthy + 12]]
    check("Failing" in after or "Warning" in after, f"the late windows raise the status: {after}")
    check(same >= len(rows) >= 33 and not differs,
          f"live.py's board check on the same link: {same} 'same result', {len(differs)} other" + (f": {differs[:2]}" if differs else ""))
    page = tmp / "live_status.html"
    check(page.exists() and "health" in page.read_text(), "live.py wrote its status page (live_status.html)")
    warnings = [t for t in lines if "warning:" in t or "skipped" in t]
    print("      last line: " + next((t for t in reversed(lines) if "score/threshold" in t), "?"))
    if fails:
        print("\n".join(lines[-15:]))

print(f"\n{'LIVE END-TO-END TEST PASSED' if not fails else f'FAILED: {fails} check(s)'}")
sys.exit(fails != 0)
