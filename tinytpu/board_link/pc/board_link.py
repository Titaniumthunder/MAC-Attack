"""PC side of the board link (../board_link.c): sends one measurement's 13 model inputs, gets the board's result.

  python board_link.py --port COM5 --golden        replay every MV4_X row and compare with Python's expected results
  python board_link.py --port /dev/ttyUSB1         only connect (READY / PING)

From live.py (see ../README.md): board = from_env()  and, per measurement, compare(board, inputs_row, outputs_row).
Needs pyserial. BoardLink never hangs: every wait has a deadline, and a request is retried once.
"""
import argparse, math, os, re, statistics, sys, time
from pathlib import Path

import serial

HEADER = Path(__file__).resolve().parents[2] / "fpga_zed" / "sw" / "modelv3_int4.h"
STATUS = ("healthy", "developing", "faulty")
N_IN, TOL = 13, 1e-9


class BoardError(Exception):
    """No answer, an E reply, or a lost port."""


class BoardLink:
    def __init__(self, port, timeout=2.0, connect_timeout=10.0):
        self.timeout, self.seq, self.buf = timeout, 0, b""
        try:
            self.ser = serial.Serial(port, 115200, timeout=0.05, write_timeout=timeout)    # 8N1 is the default
        except (serial.SerialException, OSError, ValueError) as e:
            raise BoardError(f"cannot open {port}: {e}") from e
        self.pe = self._connect(connect_timeout)

    def close(self):
        self.ser.close()

    def _write(self, text):
        try:
            self.ser.write(text.encode("ascii"))
        except (serial.SerialException, OSError) as e:
            raise BoardError(f"cannot write to the port: {e}") from e

    def _line(self, deadline):
        """The next line, or None at the deadline."""
        while True:
            if b"\n" in self.buf:
                line, self.buf = self.buf.split(b"\n", 1)
                return line.decode("ascii", "replace").strip()
            if time.monotonic() >= deadline:
                return None
            try:
                chunk = self.ser.read(max(1, self.ser.in_waiting))
            except (serial.SerialException, OSError) as e:
                raise BoardError(f"serial port lost: {e}") from e
            self.buf = (self.buf + chunk)[-65536:]

    def _connect(self, limit):
        """Waits for READY, or PONG if the board was already up (opening the port drops what it had sent).
        Returns pe: True / False from READY, None if only PONG was seen."""
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            self._write("PING\n")
            next_ping = min(deadline, time.monotonic() + 0.5)
            while (line := self._line(next_ping)) is not None:
                if line.startswith("READY board_link v1"):
                    return "pe=1" in line
                if line == "PONG":
                    return None
        raise BoardError(f"no board_link answered in {limit:g} s (program running? right port? 115200 8N1?)")

    def run(self, inputs):
        """inputs: the 13 values of one measurement -> {seq, status, health, out, us_arm, us_pe}."""
        x = [float(v) for v in inputs]
        if len(x) != N_IN:
            raise ValueError(f"{len(x)} inputs, the model takes {N_IN}")
        self.seq += 1
        request = f"R {self.seq} " + " ".join(repr(v) for v in x) + "\n"      # repr: the board gets the same double
        try:
            return self._attempts(request)
        except BoardError as e:
            raise BoardError(f"request {self.seq} failed: {e}") from e

    def _attempts(self, request):
        why = ""
        for _ in range(2):                                                    # the request and one retry
            self._write(request)
            deadline = time.monotonic() + self.timeout
            why = f"no answer in {self.timeout:g} s"
            while (line := self._line(deadline)) is not None:
                f = line.split()
                if len(f) >= 2 and f[0] == "S" and f[1] == str(self.seq):     # older sequence numbers are ignored
                    reply = parse(f)
                    if reply:
                        return reply
                    why = f"unreadable reply {line!r}"
                    break
                if len(f) >= 2 and f[0] == "E" and f[1] in (str(self.seq), "-"):
                    why = "board says: " + " ".join(f[2:])
                    break
        raise BoardError(f"also after one retry: {why}")


def parse(f):
    """S <seq> <status> <health> <out0..3> <us_arm> <us_pe> -> dict, or None if it is not that."""
    if len(f) != 10 or f[2] not in STATUS:
        return None
    try:
        v = [float(t) for t in f[3:]]
    except ValueError:
        return None
    return {"seq": int(f[1]), "status": f[2], "health": v[0], "out": v[1:5], "us_arm": v[5], "us_pe": v[6]}


def differences(reply, out):
    """What differs between a board reply and the 4 outputs computed on the PC (status and health as the C does)."""
    out = [float(v) for v in out]
    status = STATUS[max(range(3), key=out.__getitem__)]
    health = 100.0 / (1.0 + math.exp(min(-out[3], 700.0)))
    bad = []
    if reply["status"] != status:
        bad.append(f"status {reply['status']} (PC {status})")
    if max(abs(a - b) for a, b in zip(reply["out"], out)) > TOL:
        bad.append(f"outputs {reply['out']} (PC {out})")
    if abs(reply["health"] - health) > 1e-6:
        bad.append(f"health {reply['health']:.6f} % (PC {health:.6f} %)")
    return bad


# ---------- the hook for live.py ----------

def from_env():
    """A BoardLink on $BOARD_PORT, or None when it is not set (live.py then runs as before)."""
    port = os.environ.get("BOARD_PORT")
    return BoardLink(port) if port else None


def compare(board, inputs, outputs):
    """Runs one measurement on the board and prints whether it agrees with outputs (live.py's INT4 result).
    True / False; None without a board or when it did not answer. Never raises on a board problem: live.py goes on."""
    if board is None:
        return None
    try:
        r = board.run(inputs)
    except BoardError as e:
        print(f"  board: {e}")
        return None
    bad = differences(r, outputs)
    pe = f", PE {r['us_pe']:.0f} us" if r["us_pe"] >= 0 else ", no PE"
    print(f"  board: {'DIFFERS: ' + '; '.join(bad) if bad else 'same result'} (ARM {r['us_arm']:.0f} us{pe})")
    return not bad


# ---------- golden replay ----------

def golden(header=HEADER):
    """(inputs, expected outputs) of every MV4_X row, read from the header the board program is built with."""
    text = Path(header).read_text()

    def table(name, width):
        body = re.search(name + r"\[MV4_ROWS\]\[\w+\] = \{(.*?)\};", text, re.S).group(1)
        v = [float(t) for t in re.findall(r"[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?", body)]
        return [v[i:i + width] for i in range(0, len(v), width)]

    X, out = table("MV4_X", N_IN), table("MV4_OUT", 4)
    rows = int(re.search(r"#define MV4_ROWS\s+(\d+)", text).group(1))
    assert len(X) == len(out) == rows, (len(X), len(out), rows)
    return X, out


def run_golden(board):
    X, expected = golden()
    same, replies = 0, []
    for k, (x, out) in enumerate(zip(X, expected)):
        r = board.run(x)
        replies.append(r)
        bad = differences(r, out)
        same += not bad
        if bad:
            print(f"row {k:2d} DIFFERS: " + "; ".join(bad))
    pe = [r["us_pe"] for r in replies if r["us_pe"] >= 0]
    print(f"golden: {same}/{len(X)} rows identical (status; outputs within {TOL:g}); PE used on {len(pe)} rows")
    print(f"median time per inference on the board: ARM alone {statistics.median(r['us_arm'] for r in replies):.2f} us"
          + (f", with the PE {statistics.median(pe):.2f} us" if pe else ""))
    return same == len(X)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", required=True, help="serial port: COM5, /dev/ttyUSB1, ...")
    ap.add_argument("--golden", action="store_true", help="replay every MV4_X row and compare")
    ap.add_argument("--timeout", type=float, default=2.0, help="seconds to wait for one answer")
    a = ap.parse_args()
    try:
        board = BoardLink(a.port, timeout=a.timeout)
        print(f"connected on {a.port}" + ("" if board.pe is None else f", pe={int(board.pe)}"))
        ok = run_golden(board) if a.golden else True
        board.close()
    except BoardError as e:
        print(f"FAILED: {e}")
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
