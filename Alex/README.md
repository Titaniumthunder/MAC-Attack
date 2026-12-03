# Alex

Owner of:
- RTL / architecture
- Board bring-up (ZedBoard)
- Chip interface spec
- Board results

Put personal notes, scratch work and results here.

- `vivado_reports.md`: the ZedBoard timing and utilization history (v1 to v13, 15–22 Oct 2026) on one page.
  The full reports of the two milestone builds are kept next to it: v9 (design 1, 250 MHz) and v13 (design 2,
  214 MHz). The other `.rpt` files are in git history.
- `dashboard/`: a live page for the model's output, on this computer. It reads the lines `modelV4/live.py` prints,
  so `modelV4/` is unchanged. From the repo root, in two terminals, then open http://localhost:8050 :

  ```
  python3 -m http.server 8050 --bind 127.0.0.1 --directory Alex/dashboard
  python Alex/dashboard/replay_features.py B08 | tee Alex/dashboard/live.log
  ```

  The second command replays a recorded bearing from its saved features (needs numpy, pandas, matplotlib, torch).
  With the real sensor, run `live.py` in its place (`-u` makes the lines arrive one by one; needs the full setup):

  ```
  python -u modelV4/live.py --model modelV4/v3/export/20261118-230616_A_int4_int4/seed0 --sensor modelV4/sensor.json | tee Alex/dashboard/live.log
  ```

  Check of the line reader: `node Alex/dashboard/test_parse.js`.
