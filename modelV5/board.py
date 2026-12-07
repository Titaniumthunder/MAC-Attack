"""modelV5 on a board: the PC's end of the serial link to tinytpu/modelv5_link/modelv5_link.c. The line itself is modelV3's link
(tinytpu/board_link/pc/board_link.py, used as it is); this adds modelV5's requests."""
import json, sys, time, zlib
from pathlib import Path

import numpy as np

import config as c

sys.path.insert(0, str(c.REPO / "tinytpu" / "board_link" / "pc"))
import board_link as link                           # needs pyserial

link.N_IN = len(c.INPUTS)                           # run() was made for modelV3's 13 inputs
BoardError = link.BoardError


def network_crc(folder):
    """The CRC-32 of an export's numbers (quant4.json), as modelv5_link.c computes it of its own."""
    q = json.loads((Path(folder) / "quant4.json").read_text())
    per_neuron = lambda k: [v for L in q["layers"] for v in L[k]]
    return zlib.crc32(np.array(q["s_a"] + per_neuron("s_w") + per_neuron("b") + q["mu"] + q["sd"], "<f8").tobytes(),
                      zlib.crc32(b"".join(np.array(L["W"], np.int8).tobytes() for L in q["layers"])))


class Board(link.BoardLink):
    """A board that runs modelv5_link. run(inputs): only the network, on its TPU (board_link.py)."""

    def _ask(self, request, answer):
        """Sends a request. answer: the words its answer starts with. Returns the rest of them."""
        self._write(request + "\n")
        deadline = time.monotonic() + self.timeout
        while (line := self._line(deadline)) is not None:
            f = line.split()
            if f[:len(answer)] == answer:
                return f[len(answer):]
            if f[:1] == ["E"] and f[1:2] in (["-"], answer[1:]):
                raise BoardError("it says: " + " ".join(f[2:]))
        raise BoardError(f"no answer in {self.timeout:g} s")

    def check(self, folder):
        """Refuses a board that does not run this export's network."""
        try:
            crc, inputs, tpu, sensor = self._ask("I", ["I"])
        except BoardError as e:
            raise BoardError(f"the board does not run modelV5's program, modelv5_link ({e})") from e
        if crc != f"{network_crc(folder):08x}":
            raise BoardError(f"the board's program has another network than {folder}: copy its header (hardware_int4.py --to-zed) and build it again")
        self.folder, self.tpu, self.sensor = folder, tpu == "1", sensor == "1"

    def reopen(self):
        """The cable was out, or the board was off: the same port again."""
        try:
            self.ser.close()
            self.ser.open()
        except (link.serial.SerialException, OSError) as e:
            raise BoardError(f"cannot open {self.ser.port}: {e}") from e
        self.buf = b""
        self._connect(self.timeout)
        self.check(self.folder)

    def new_machine(self):
        """It forgets everything it learned."""
        self.seq += 1
        self._ask(f"N {self.seq}", ["N", str(self.seq)])

    def measure(self, features, rpm):
        """One measurement: the board decides. features: pipeline.window_features() (or any dict with config.FEATURES' columns).
        Returns {"state": "learning" or "learned" (set-up)}, or {"state": "status", "level", "health", "counts", "out" (the
        network's), "us" (the board's time for all of it), "us_tpu" (its TPU's part, -1 without one)}."""
        self.seq += 1
        values = " ".join(repr(float(v)) for v in [rpm, *(features[f"accA_{n}"] for n, _ in c.FEATURES)])
        f = self._ask(f"M {self.seq} {values}", ["M", str(self.seq)])       # never asked twice: it would count twice
        try:
            if f[0] in ("learning", "learned"):
                return {"state": f[0]}
            level, counts, (health, *out, us, us_tpu) = int(f[0]), f[2] == "1", [float(v) for v in f[1:2] + f[3:]]
            return {"state": "status", "level": level, "health": health, "counts": counts, "out": out, "us": us, "us_tpu": us_tpu}
        except (ValueError, IndexError) as e:
            raise BoardError(f"unreadable answer {' '.join(f)!r}") from e


link.BoardLink = Board                              # what open_link() makes


def connect(port, folder):
    """The board on this port, if it runs this export's network. One link per port: a sensor on the same board (modelV4/sensor.py,
    "board") shares it."""
    b = link.open_link(port)
    try:
        b.check(folder)
    except BoardError:
        disconnect(port)
        raise
    return b


def disconnect(port):
    """Lets go of the port."""
    b = link._links.pop(port, None)
    if b is not None:
        b.close()
