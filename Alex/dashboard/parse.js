// Reads what modelV4/live.py prints. Used by index.html and test_parse.js.
const ROW = /^(\d{4}-\d\d-\d\d .+?)  (Normal|Anomaly|Warning|Failing)\s+health\s+([\d.]+|nan) %\s+score\/threshold\s+([\d.]+|nan|inf)(  TEMPERATURE RISING FAST)?\s*$/;
const COMMISSIONING = /^(\d{4}-\d\d-\d\d .+?)  commissioning: (\d+) measurements$/;

function parseLog(text) {
  const out = { source: null, note: null, rows: [], commissioning: 0, warnings: [], end: null };
  const lines = text.split("\n");
  lines.pop();                                  // empty, or a line still being written
  for (const line of lines) {
    let m;
    if ((m = ROW.exec(line))) {
      out.rows.push({ t: m[1], level: m[2], health: Number(m[3]), score: Number(m[4]), hot: !!m[5] });
    } else if ((m = COMMISSIONING.exec(line))) {
      out.commissioning = Number(m[2]);
    } else if ((m = /^model .+; source (.+)$/.exec(line))) {
      out.source = m[1];
    } else if ((m = /^replay: (.+)$/.exec(line))) {
      out.note = m[1];
    } else if (/^(end: |source ended during commissioning)/.test(line)) {
      out.end = line;
    } else if (/: (warning: |capture skipped)|^note: /.test(line)) {
      out.warnings.push(line);
    }
  }
  return out;
}

// ageSeconds: since the log last changed. A real sensor prints about every 18 s.
function runState(p, ageSeconds) {
  if (p.end) return "finished";
  if (!p.source && !p.rows.length && !p.commissioning) return "waiting";
  if (ageSeconds > 90) return "stalled";
  return p.rows.length ? "running" : "commissioning";
}

if (typeof module !== "undefined") module.exports = { parseLog, runState };
