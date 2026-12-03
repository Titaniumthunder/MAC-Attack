"""The W command and the PC side of it, on a virtual serial pair with the PC build of the sensor program (the capture
block and Hall timer are fpga_zcu104/test/pc_sensor_model.c). usage: test_window.py <folder with board_sensor, board_pe>"""
import array, os, sys, threading, time, tty, zlib, subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pc"))
import board_link as bl                                                  # noqa: E402

BUILD = Path(sys.argv[1])
VEC = HERE.parents[2] / "modelV4" / "chainsim" / "spec" / "testvectors"
FILES = [VEC / "healthy_0.adc.bin", VEC / "late_0.adc.bin"]
X, OUT = bl.golden()
fails = 0


def check(ok, what):
    global fails
    print(f"{'PASS' if ok else 'FAIL'}  {what}", flush=True)
    fails += not ok


def codes(path):
    return array.array("H", path.read_bytes())


class PtyBoard:
    def __init__(self, program, **env):
        self.master, self.slave = os.openpty()
        tty.setraw(self.slave)
        self.port = os.ttyname(self.slave)
        self.proc = subprocess.Popen([str(BUILD / program)], stdin=self.master, stdout=self.master,
                                     env={**os.environ, **env})
        os.close(self.master)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        os.close(self.slave)


b = PtyBoard("board_sensor", FAKE_WINDOW=":".join(map(str, FILES)), FAKE_RPM="1800", FAKE_CAPTURE_MS="1600")
try:
    link = bl.BoardLink(b.port, baud=115200)
    w = link.window()
    check(w["codes"] == codes(FILES[0]) and w["fs"] == 96000 and w["rpm"] == 1800,
          f"window 1: all 153,600 codes, 96000 S/s, 1800 rpm, CRC ok ({w['seconds']:.2f} s: 1.6 s capture + the pty)")
    r = link.run(X[0])
    check(not bl.differences(r, OUT[0]), "the R command still works on the same link, in between")
    check(link.window()["codes"] == codes(FILES[1]), "window 2: the next capture, byte for byte")
    err = None
    try:
        link._write("W 99 extra\n")
        err = link._line(time.monotonic() + 3)
    except bl.BoardError as e:
        err = str(e)
    check(err == "E 99 W takes a sequence number only", f"a malformed W is refused ({err})")
    p = subprocess.run([sys.executable, str(HERE.parent / "pc" / "board_link.py"), "--port", b.port, "--baud", "115200",
                        "--window"], capture_output=True, text=True, timeout=60) if link.close() is None else None
    check(p.returncode == 0 and "CRC ok" in p.stdout, "board_link.py --window: " + p.stdout.strip().split("\n")[-1][:90])
finally:
    b.close()

b = PtyBoard("board_pe")
try:
    link = bl.BoardLink(b.port, baud=115200)
    try:
        link.window()
        err = ""
    except bl.BoardError as e:
        err = str(e)
    check("no capture block" in err, "a build without the capture block says so")
    check(not bl.differences(link.run(X[1]), OUT[1]), "and keeps running")
    link.close()
finally:
    b.close()


def fake_board(reply):
    """A scripted board: reply(n, seq) -> bytes to send for the n-th W."""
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
                        os.write(master, b"PONG\r\n")
                    elif line.startswith(b"W "):
                        n += 1
                        data = memoryview(reply(n, int(line.split()[1])))
                        while data:
                            data = data[os.write(master, data):]
        except OSError:
            pass

    threading.Thread(target=serve, daemon=True).start()
    return os.ttyname(slave)


def frame(seq, payload, damage=False):
    head = f"W {seq} 153600 96000 1500"
    crc = zlib.crc32(payload, zlib.crc32(head.encode()))
    if damage:
        payload = payload[:1000] + bytes([payload[1000] ^ 1]) + payload[1001:]
    return head.encode() + b"\r\n" + payload + crc.to_bytes(4, "little")


good = FILES[0].read_bytes()
link = bl.BoardLink(fake_board(lambda n, s: frame(s, good, damage=(n == 1))), baud=115200, timeout=0.5)
w = link.window()
check(w["seq"] == 2 and w["codes"] == codes(FILES[0]), "a damaged window fails the CRC and the retry gets a good one")
link = bl.BoardLink(fake_board(lambda n, s: frame(s, good, damage=True)), baud=115200, timeout=0.5)
try:
    link.window()
    err = ""
except bl.BoardError as e:
    err = str(e)
check("CRC mismatch" in err, "damaged twice: reported, not returned")
link = bl.BoardLink(fake_board(lambda n, s: frame(s, good)[:50_000]), baud=115200, timeout=0.5)
link.baud = 3_000_000                                # only the deadlines use it here: no need to wait 40 s
t = time.monotonic()
try:
    link.window()
    err = ""
except bl.BoardError as e:
    err = str(e)
check("bytes arrived" in err and time.monotonic() - t < 90, f"a window cut off in the middle is given up on ({time.monotonic() - t:.0f} s)")

os.environ.pop("BOARD_PORT", None)
check(bl.from_env() is None, "without BOARD_PORT there is no board")
b = PtyBoard("board_sensor", FAKE_WINDOW=str(FILES[0]), FAKE_CAPTURE_MS="50")
try:
    os.environ["BOARD_PORT"] = b.port
    check(bl.from_env() is bl.open_link(b.port) is bl.open_link(), "one port, one BoardLink: the hook and the sensor share it")
finally:
    b.close()

print(f"\n{'ALL WINDOW TESTS PASSED' if not fails else f'FAILED: {fails} check(s)'}")
sys.exit(fails != 0)
