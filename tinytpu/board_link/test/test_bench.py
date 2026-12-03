"""The B command on the PC build, over a virtual serial pair: it must match the Python values stored in bench_window.h,
and print its table row. usage: test_bench.py <folder with board_nope and board_pe>"""
import os, subprocess, sys, tty
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pc"))
import board_link as bl                                                  # noqa: E402

BUILD = Path(sys.argv[1])
fails = 0


def check(ok, what):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {what}", flush=True)
    fails += not ok


for program, name in (("board_nope", "PC, C (this computer, no PE)"), ("board_pe", None)):
    master, slave = os.openpty()
    tty.setraw(slave)
    proc = subprocess.Popen([str(BUILD / program)], stdin=master, stdout=master)
    os.close(master)
    try:
        link = bl.BoardLink(os.ttyname(slave), baud=115200)
        r = link.bench(int(os.environ.get("BENCH_RUNS", "20")))
        check(r["in_ok"] and r["out_ok"] and r["diff"] < 1e-9 and r["us_features"] > 0 and r["us_total"] >= r["us_features"]
              and ((r["us_pe"] >= 0) == (program == "board_pe")),
              f"B on {program}: features within {r['diff']:.1e} of Python, INT4 inputs and outputs the same")
        if name:
            print(bl.BENCH_HEADER + "\n" + bl.bench_row(name, r) + f"\n      (medians of {r['n']} runs)")
            for bad in ("B 5", "B 5 0", "B 5 1001", "B 5 3x"):
                link._write(bad + "\n")
                import time
                got = link._line(time.monotonic() + 5)
                check(got == "E 5 B takes a sequence number and a run count of 1 to 1000", f"'{bad}' is refused ({got})")
        link.close()
    finally:
        proc.kill()
        proc.wait()
        os.close(slave)
print(f"\n{'ALL BENCH TESTS PASSED' if not fails else f'FAILED: {fails} check(s)'}")
sys.exit(fails != 0)
