"""The live screen (dashboard/server.py): it shows exactly what live.py says, and refuses what does not come from its own page."""
import csv, io, json, sys, threading, time, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import config as c
import live
from test_live import recording, rows, stopped

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import server

PC = live.load_model()[1]


@pytest.fixture
def site():
    """The server on a free port. ask(path) -> (code, text)."""
    dash = server.Dashboard()
    http = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(dash))
    threading.Thread(target=http.serve_forever, daemon=True).start()

    def ask(path, post=False, header="1"):
        request = urllib.request.Request(f"http://127.0.0.1:{http.server_port}{path}", method="POST" if post else "GET", headers={"X-Machine-Guardian": header} if header else {})
        try:
            with urllib.request.urlopen(request, timeout=30) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
    ask.dash = dash
    yield ask
    dash.stop()
    http.shutdown()
    http.server_close()


def played(d, diary=None):
    """A run that has seen all of a machine's measurements."""
    run = server.Run("test", ((f, rpm, t, None) for f, rpm, t in rows(d)), PC, diary=diary)
    run.go()
    assert run.error is None
    return run


@pytest.mark.parametrize("make", (recording, stopped))
def test_it_shows_what_the_live_program_says(make):
    d, machine = make(), live.Machine(PC)
    run, want = played(d), [machine.add(*m) for m in rows(d)]
    assert len(run.rows) == len(want)
    for row, res in zip(run.rows, want):
        if "set_up" in res or res["set_up_done"]:
            assert row["level"] is None and row["health"] is None
        else:
            assert row["level"] == res["level"] and row["health"] == pytest.approx(res["health"], rel=1e-4)
            assert (row["loud"] is None) == (res["times"] is None)
    json.dumps(run.state(0), allow_nan=False)           # broken sensors included: a browser cannot read NaN


def test_it_remembers_a_machine(monkeypatch, tmp_path):
    monkeypatch.setattr(live, "MACHINES", tmp_path)
    d = stopped()
    whole = played(d, live.Diary("a"))
    played(d.iloc[:250], live.Diary("b"))
    again = played(d.iloc[250:], live.Diary("b"))
    key = lambda run: [(r["time"], r["level"], r["health"]) for r in run.rows[-280:]]      # all after the set-up, whose standing-still rows it forgets
    assert len(key(again)) == 280 and key(again) == key(whole)


def test_a_recording_from_start_to_end(site):
    assert site("/")[0] == 200 and "run" in json.loads(site("/api/state")[1])
    assert "B05" in json.loads(site("/api/choices")[1])["recordings"]["new"]
    code, text = site("/api/start?kind=recording&bearing=B05&speed=100", post=True)
    assert code == 200, text
    deadline = time.monotonic() + 20
    while len(site.dash.run.rows) < 5 and time.monotonic() < deadline:
        time.sleep(0.1)
    site("/api/stop", post=True)
    site.dash.run.thread.join(20)
    state = json.loads(site("/api/state?run=1&since=2")[1])
    table = list(csv.DictReader(io.StringIO(site("/measurements.csv")[1])))
    assert not state["running"] and state["error"] is None and len(table) == len(site.dash.run.rows) == len(state["rows"]) + 2 >= 5
    assert {r["status"] for r in table} == {"set-up"}


def test_it_refuses(site):
    assert site("/api/start?kind=recording&bearing=B05", post=True, header=None)[0] == 403      # another web site
    for q in ("kind=recording&bearing=B99", "kind=recording&bearing=../x", "kind=audio&machine=../x", "kind=file&file=../x.json", "kind=recording"):
        assert site(f"/api/start?{q}", post=True)[0] == 400
    assert site("/../server.py")[0] == 404 and site("/api/start?kind=recording&bearing=B05")[0] == 404 and site.dash.run is None


def test_results_are_the_tests_own():
    t = server.results()
    e = json.loads((server.RUN / "evaluation.json").read_text())["systems"]["modelV5"]["cases"]["normal"]
    rows_ = {r[0]: r[1:] for r in t["rows"]}
    assert rows_["Warning: F1"][0] == f"{100 * e['warning']['f1']:.2f} %" and rows_["Passed"] == ["–", "no", "yes", "yes"]
    assert all(len(r) == len(t["columns"]) + 1 for r in t["rows"])
