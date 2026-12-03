"""PC side of the board link (../board_link.c): sends one measurement's 13 model inputs and gets the board's result;
from a sensor build it also gets windows of the ADC.

  python board_link.py --port COM5 --golden        replay every MV4_X row and compare with Python's expected results
  python board_link.py --port COM5 --window        capture one window, check its CRC, print what it took
  python board_link.py --port COM5 --bench 20 --name "ZCU104 (A53)"      the speed bench: one Markdown table row
  python board_link.py --port /dev/ttyUSB1         only connect (READY / PING)

From live.py (see ../README.md): board = from_env()  and, per measurement, compare(board, inputs_row, outputs_row).
Needs pyserial. BoardLink never hangs: every wait has a deadline, and a request is retried once.
"""
import argparse, array, math, os, re, statistics, sys, time, zlib
from pathlib import Path

try:
    import serial                                   # pyserial; only a BoardLink needs it, so live.py imports this without
except ImportError:
    serial = None

HEADER = Path(__file__).resolve().parents[2] / "fpga_zed" / "sw" / "modelv3_int4.h"
STATUS = ("healthy", "developing", "faulty")
N_IN, TOL = 13, 1e-9
BAUDS = (115200, 921600, 230400)                    # the PE-only build, the ZCU104 sensor build, the ZedBoard sensor build
N_WINDOW, FS_WINDOW = 153600, 96000


class BoardError(Exception):
    """No answer, an E reply, or a lost port."""


class BoardLink:
    """baud: None tries BAUDS in turn (the programs are built for different ones)."""

    def __init__(self, port, timeout=2.0, connect_timeout=10.0, baud=None):
        if serial is None:
            raise BoardError("pyserial is not installed in this Python")
        self.timeout, self.seq, self.buf = timeout, 0, b""
        bauds = (int(baud),) if baud else BAUDS
        try:
            self.ser = serial.Serial(port, bauds[0], timeout=0.05, write_timeout=timeout)    # 8N1 is the default
        except (serial.SerialException, OSError, ValueError) as e:
            raise BoardError(f"cannot open {port}: {e}") from e
        deadline = time.monotonic() + connect_timeout
        while True:
            for rate in bauds:
                try:
                    if self.ser.baudrate != rate:
                        self.ser.baudrate = rate
                        self.ser.reset_input_buffer()
                    left = deadline - time.monotonic()
                    self.pe = self._connect(left if len(bauds) == 1 else min(1.2, left))
                    self.baud = rate
                    return
                except BoardError:
                    pass
                except (serial.SerialException, OSError, ValueError):
                    pass                            # this port cannot run at this rate
                if time.monotonic() >= deadline:
                    self.ser.close()
                    raise BoardError(f"no board_link answered in {connect_timeout:g} s at {', '.join(map(str, bauds))} baud "
                                     "(program running? right port?)")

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
        raise BoardError(f"no board_link answered in {limit:g} s")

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

    def _bytes(self, n, deadline):
        """Exactly n bytes, or a BoardError at the deadline."""
        parts, have = [self.buf[:n]], len(self.buf[:n])
        self.buf = self.buf[n:]
        while have < n:
            if time.monotonic() >= deadline:
                raise BoardError(f"only {have} of {n} bytes arrived")
            try:
                chunk = self.ser.read(max(1, min(n - have, self.ser.in_waiting)))
            except (serial.SerialException, OSError) as e:
                raise BoardError(f"serial port lost: {e}") from e
            parts.append(chunk)
            have += len(chunk)
        return b"".join(parts)

    def _drain(self, limit):
        """Discards what the board is still sending (a failed window), until the line is quiet."""
        self.buf, end, quiet = b"", time.monotonic() + limit, time.monotonic() + 0.3
        while time.monotonic() < min(end, quiet):
            try:
                if self.ser.read(max(1, self.ser.in_waiting)):
                    quiet = time.monotonic() + 0.3
            except (serial.SerialException, OSError) as e:
                raise BoardError(f"serial port lost: {e}") from e

    def window(self):
        """One 1.6 s window from a sensor build -> {seq, fs, rpm, codes (array of uint16), seconds, transfer_s}."""
        send_s = (2 * N_WINDOW + 4) * 10 / self.baud            # 8N1: 10 bits per byte
        why = ""
        for _ in range(2):
            self.seq += 1
            start = time.monotonic()
            self._write(f"W {self.seq}\n")
            deadline = start + 5.0 + self.timeout               # the capture itself takes 1.6 s
            why = "no answer"
            while (line := self._line(deadline)) is not None:
                f = line.split()
                if len(f) >= 2 and f[0] == "E" and f[1] in (str(self.seq), "-"):
                    raise BoardError(f"window {self.seq}: board says: " + " ".join(f[2:]))   # a retry would not help
                if len(f) == 5 and f[0] == "W" and f[1] == str(self.seq) and all(t.isdigit() for t in f[2:]):
                    n, fs, rpm = int(f[2]), int(f[3]), int(f[4])
                    if n != N_WINDOW:
                        why = f"the board announces {n} samples"
                        break
                    t0 = time.monotonic()
                    try:
                        data = self._bytes(2 * n + 4, t0 + 2.0 + 1.5 * send_s)
                    except BoardError as e:
                        why = str(e)
                        break
                    if zlib.crc32(data[:-4], zlib.crc32(line.encode("ascii"))) != int.from_bytes(data[-4:], "little"):
                        why = "CRC mismatch"
                        break
                    codes = array.array("H", data[:-4])
                    if sys.byteorder == "big":
                        codes.byteswap()
                    return {"seq": self.seq, "fs": fs, "rpm": rpm, "codes": codes,
                            "seconds": time.monotonic() - start, "transfer_s": time.monotonic() - t0}
            self._drain(2.0 + send_s)
        raise BoardError(f"window {self.seq} failed, also after one retry: {why}")

    def bench(self, n):
        """The board's speed bench on its built-in window -> {n, us_features, us_arm, us_pe, us_total, diff, in_ok, out_ok}."""
        self.seq += 1
        self._write(f"B {self.seq} {n}\n")
        deadline = time.monotonic() + 15.0 + 2.0 * n
        while (line := self._line(deadline)) is not None:
            f = line.split()
            if len(f) >= 2 and f[0] == "E" and f[1] in (str(self.seq), "-"):
                raise BoardError("bench: board says: " + " ".join(f[2:]))
            if len(f) == 10 and f[0] == "B" and f[1] == str(self.seq):
                v = [float(t) for t in f[3:8]]
                return {"n": int(f[2]), "us_features": v[0], "us_arm": v[1], "us_pe": v[2], "us_total": v[3], "diff": v[4],
                        "in_ok": f[8] == "1", "out_ok": f[9] == "1"}
        raise BoardError(f"bench {self.seq}: no answer")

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

_links = {}                                         # a serial port has one owner: the sensor backend and the hook share it


def open_link(port=None, baud=None):
    """The one BoardLink on this port (default $BOARD_PORT, $BOARD_BAUD)."""
    port = port or os.environ.get("BOARD_PORT")
    if not port:
        raise BoardError("no port: set BOARD_PORT, or board.port in the sensor configuration")
    if port not in _links:
        _links[port] = BoardLink(port, baud=baud or os.environ.get("BOARD_BAUD"))
    return _links[port]


def from_env():
    """The BoardLink on $BOARD_PORT, or None when it is not set (live.py then runs as before)."""
    return open_link() if os.environ.get("BOARD_PORT") else None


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


# ---------- the speed bench ----------

BENCH_HEADER = ("| Platform | Features (codes -> 7) | Model, ARM alone | Model with the PE | Total: features + inputs + "
                "model (no PE) | Against Python's values |\n|---|---|---|---|---|---|")


def duration(us):
    return "-" if us < 0 else f"{us / 1000:.2f} ms" if us >= 1000 else f"{us:.2f} us"


def bench_row(name, r):
    match = ("(the reference)" if r.get("reference") else
             f"features within {r['diff']:.1e}; INT4 inputs {'same' if r['in_ok'] else 'DIFFER'}; "
             f"outputs {'same' if r['out_ok'] else 'DIFFER'}")
    return (f"| {name} | {duration(r['us_features'])} | {duration(r['us_arm'])} | {duration(r['us_pe'])} | "
            f"{duration(r['us_total'])} | {match} |")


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
    ap.add_argument("--window", action="store_true", help="capture one window (sensor builds)")
    ap.add_argument("--save", type=Path, help="with --window: write the codes here (uint16 little-endian)")
    ap.add_argument("--bench", type=int, metavar="N", help="run the board's speed bench N times (1 to 1000)")
    ap.add_argument("--name", default="board", help="with --bench: the platform's name in the table row")
    ap.add_argument("--baud", type=int, help="only this rate (default: try " + ", ".join(map(str, BAUDS)) + ")")
    ap.add_argument("--timeout", type=float, default=2.0, help="seconds to wait for one answer")
    a = ap.parse_args()
    try:
        board = BoardLink(a.port, timeout=a.timeout, baud=a.baud)
        print(f"connected on {a.port} at {board.baud} baud" + ("" if board.pe is None else f", pe={int(board.pe)}"))
        ok = run_golden(board) if a.golden else True
        if a.window:
            w = board.window()
            c = w["codes"]
            print(f"window: {len(c)} samples at {w['fs']} S/s, rpm {w['rpm']}, CRC ok; codes {min(c)}..{max(c)}, "
                  f"mean {sum(c) / len(c):.0f}; {w['seconds']:.2f} s in all, {w['transfer_s']:.2f} s of it the transfer "
                  f"({2 * len(c) / max(w['transfer_s'], 1e-9) / 1000:.0f} kB/s)")
            if a.save:
                a.save.write_bytes(c.tobytes())
        if a.bench:
            r = board.bench(a.bench)
            print(f"{BENCH_HEADER}\n{bench_row(a.name, r)}\n(medians of {r['n']} runs, timed by the board's own counter)")
            ok = ok and r["in_ok"] and r["out_ok"] and r["diff"] < 1e-9
        board.close()
    except BoardError as e:
        print(f"FAILED: {e}")
        return 1
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
