"""All board_link tests on this laptop. Run through ../run_tests.sh, which builds the programs first.
usage: test_board_link.py <folder with board_pe and board_nope>"""
import os, signal, subprocess, sys, threading, time, tty
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pc"))
import board_link as bl                                                  # noqa: E402

BUILD = Path(sys.argv[1])
CLIENT = str(HERE.parent / "pc" / "board_link.py")
X, OUT = bl.golden()
fails = 0


def check(ok, what):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {what}", flush=True)
    fails += not ok


def request(seq, values):
    return f"R {seq} " + " ".join(repr(float(v)) for v in values)


def pipe(program, text):
    """Feed bytes to the program's stdin, return its lines."""
    p = subprocess.run([str(BUILD / program)], input=text, capture_output=True, timeout=30)
    assert p.returncode == 0, p.returncode
    return p.stdout.decode().splitlines()


# ---------- 1. golden rows through the program, ARM alone and with the PE ----------
for program, pe in (("board_nope", 0), ("board_pe", 1)):
    lines = pipe(program, "".join(request(k, x) + "\n" for k, x in enumerate(X)).encode())
    replies = [bl.parse(t.split()) for t in lines if t.startswith("S ")]
    bad = [(r["seq"], d) for r, o in zip(replies, OUT) if (d := bl.differences(r, o))]
    used = all((r["us_pe"] >= 0) if pe else (r["us_pe"] == -1) for r in replies)
    check(lines[0] == f"READY board_link v1 pe={pe}" and len(replies) == len(X) == 64 and not bad and used
          and [r["seq"] for r in replies] == list(range(64)),
          f"golden, {'with the PE' if pe else 'ARM alone (no PE)'}: {len(replies)}/64 replies, status identical, outputs within {bl.TOL:g}"
          + (f"; first difference {bad[0]}" if bad else ""))


# ---------- 2. a virtual serial pair: the program on one end, board_link.py --golden on the other ----------
class PtyBoard:
    """The PC build behind a pseudo-terminal; .port is what a real serial port name would be."""

    def __init__(self, program="board_pe"):
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)                       # no echo: the board must not read its own output back
        self.port = os.ttyname(self.slave)
        self.proc = subprocess.Popen([str(BUILD / program)], stdin=self.master, stdout=self.master)
        os.close(self.master)                        # so that killing the program hangs up the line

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        os.close(self.slave)


b = PtyBoard()
try:
    p = subprocess.run([sys.executable, CLIENT, "--port", b.port, "--golden"], capture_output=True, text=True, timeout=60)
    print("      " + p.stdout.strip().replace("\n", "\n      "))
    check(p.returncode == 0 and "golden: 64/64 rows identical" in p.stdout and "PE used on 64 rows" in p.stdout,
          "pty serial pair: board_link.py --golden, 64/64 rows with the PE")
finally:
    b.close()

# ---------- 3. bad input: the board answers E and keeps going ----------
good = X[0]
cases = [
    (b"hello", "E - unknown command"),
    (b"R", "E - bad sequence number"),
    (b"R x 1 2", "E - bad sequence number"),
    (b"R 99999999999 1", "E - bad sequence number"),
    (request(7, good[:3]).encode(), "E 7 expected 13 inputs, got 3"),
    (request(8, list(good) + [0.0]).encode(), "E 8 expected 13 inputs, got 14"),
    (request(9, good[:12]).encode() + b" abc", "E 9 input 12 is not a number"),
    (request(10, good[:12]).encode() + b" 1.5x", "E 10 input 12 is not a number"),
    (request(11, good[:12]).encode() + b" nan", "E 11 input 12 out of range"),
    (request(12, good[:12]).encode() + b" -inf", "E 12 input 12 out of range"),
    (request(13, [100.0] + list(good[1:])).encode(), "E 13 input 0 out of range"),
    (request(14, [-9.3] + list(good[1:])).encode(), "E 14 input 0 out of range"),
    (b"R 15 " + b"1 " * 1000, "E 15 line too long"),
    (b"x" * 5000, "E - line too long"),
    (b"\x00\xff\xfe garbage", "E - NUL byte in line"),
    (b"R 16 1\x002", "E 16 NUL byte in line"),
]
tail = b"PING\r\n" + request(17, good).encode() + b"\r\n" + request(18, [9.2104406] + list(good[1:])).encode() + b"\n"
lines = pipe("board_pe", b"".join(c + b"\n" for c, _ in cases) + b"\n" + tail)[1:]
wrong = [(c[:30], want, got) for (c, want), got in zip(cases, lines) if got != want]
check(not wrong and len(lines) == len(cases) + 3, f"bad input: {len(cases)} bad lines each answered E with the right reason"
      + (f"; {wrong[:2]} ({len(lines)} lines)" if wrong or len(lines) != len(cases) + 3 else ""))
after = lines[len(cases):]
check(len(after) == 3 and after[0] == "PONG" and not bl.differences(bl.parse(after[1].split()), OUT[0]) and after[2].startswith("S 18 "),
      "after all of it the board still answers: PONG, a correct result (\\r\\n endings), the largest legal input")

# ---------- 4. the PC side never hangs ----------


def timed(fn):
    t = time.monotonic()
    try:
        fn()
        return None, time.monotonic() - t
    except bl.BoardError as e:
        return str(e), time.monotonic() - t


master, slave = os.openpty()
tty.setraw(slave)
err, dt = timed(lambda: bl.BoardLink(os.ttyname(slave), connect_timeout=1.5))
check(err is not None and "answered" in err and dt < 4, f"nothing on the port: connecting gives up after {dt:.1f} s")
os.close(master), os.close(slave)
err, dt = timed(lambda: bl.BoardLink("/dev/does-not-exist"))
check(err is not None and "cannot open" in err, "a port that does not exist is reported")

b = PtyBoard()
link = bl.BoardLink(b.port, timeout=1.0)
check(not bl.differences(link.run(X[1]), OUT[1]), "a request over the pty returns the expected result")
err, dt = timed(lambda: link.run([100.0] + list(X[1][1:])))
check(err is not None and "out of range" in err and dt < 1, "an out-of-range input comes back as the board's E, not a hang")
check(not bl.differences(link.run(X[2]), OUT[2]), "and the next request works")
b.proc.send_signal(signal.SIGSTOP)                   # the board hangs
err, dt = timed(lambda: link.run(X[3]))
# "no answer", or "Write timeout" once the pty's small buffer is full because nothing reads it
check(err is not None and ("no answer" in err or "Write timeout" in err) and 1.9 < dt < 4, f"frozen board: gives up after the request and one retry ({dt:.1f} s)")
b.proc.send_signal(signal.SIGCONT)                   # it wakes up and answers the old requests late
time.sleep(0.3)
r = link.run(X[4])
check(r["seq"] == link.seq and not bl.differences(r, OUT[4]), "late answers to older requests are ignored (sequence check)")
check(bl.compare(link, X[5], OUT[5]) is True, "compare(): agrees with the expected outputs")
check(bl.compare(link, X[5], [OUT[5][0] + 1e-6, *OUT[5][1:]]) is False, "compare(): reports a difference")
b.proc.kill()                                        # the board dies mid-stream
b.proc.wait()
err, dt = timed(lambda: link.run(X[6]))
check(err is not None and dt < 4, f"board killed mid-stream: reported after {dt:.1f} s ({err[:60] if err else None})")
check(bl.compare(link, X[6], OUT[6]) is None, "compare() with a dead board returns None and does not raise")
check(bl.compare(None, X[0], OUT[0]) is None and bl.from_env() is None, "without BOARD_PORT the hook does nothing")
link.close()
b.close()

def fake_board(script):
    """A scripted board on a pty: script(request_number, seq) -> the line to answer, or None to stay silent."""
    master, slave = os.openpty()
    tty.setraw(slave)

    def serve():
        buf, n = b"", 0
        try:
            while chunk := os.read(master, 4096):
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    if line.startswith(b"PING"):
                        os.write(master, b"debug noise\r\nPONG\r\n")
                    elif line.startswith(b"R "):
                        n += 1
                        reply = script(n, int(line.split()[1]))
                        if reply == "HANG UP":
                            os.close(master)
                            return
                        if reply:
                            os.write(master, reply.encode() + b"\r\n")
        except OSError:
            pass

    threading.Thread(target=serve, daemon=True).start()
    return os.ttyname(slave)


def s_line(seq):
    return f"S {seq} healthy 50.0 3 2 1 0 1.0 -1"




def true_line(seq):
    """What a correct board answers to golden row seq - 1."""
    o = OUT[seq - 1]
    status = bl.STATUS[max(range(3), key=o.__getitem__)]
    return f"S {seq} {status} {100.0 / (1.0 + bl.math.exp(-o[3]))!r} {o[0]!r} {o[1]!r} {o[2]!r} {o[3]!r} 1.0 -1"


for how, sixth in (("dies", "HANG UP"), ("goes silent", None)):         # after five good rows of --golden
    port = fake_board(lambda n, seq: true_line(seq) if seq <= 5 else sixth)
    t = time.monotonic()
    p = subprocess.run([sys.executable, CLIENT, "--port", port, "--golden", "--timeout", "1"], capture_output=True, text=True, timeout=60)
    dt = time.monotonic() - t
    check(p.returncode == 1 and "FAILED" in p.stdout and "request 6" in p.stdout and dt < 10,
          f"the board {how} in the middle of --golden: the client reports request 6 and exits 1 ({dt:.1f} s)")

link = bl.BoardLink(fake_board(lambda n, seq: None if n == 1 else s_line(seq)), timeout=0.5)
check(link.pe is None and link.run(X[0])["status"] == "healthy", "a lost request is retried once and then succeeds; PONG alone connects")
link = bl.BoardLink(fake_board(lambda n, seq: f"boot text\r\n{s_line(seq + 5)}\r\nS {seq} broken"), timeout=0.5)
err, dt = timed(lambda: link.run(X[0]))
check(err is not None and "unreadable" in err and dt < 3, "debug text and wrong sequence numbers are ignored; an unreadable reply is reported")

print(f"\n{'ALL BOARD LINK TESTS PASSED' if not fails else f'FAILED: {fails} check(s)'}")
sys.exit(fails != 0)
