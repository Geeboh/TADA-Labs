"""Offline cost experiments. Embed aggregate observations, never the input bytes."""
import json
from html import escape


def _js(value):
    return json.dumps(value, separators=(",", ":"), allow_nan=False).replace("<", r"\u003c")


def _options(names):
    return "".join(f'<option value="{i}">{escape(name)}</option>' for i, name in enumerate(names))


def _integer(report):
    q, extremes, broad = cases = [report["cases"][k] for k in ("quarter_steps", "extremes", "strata")]
    for case in cases:
        n, m = case["words"], case["raw_escapes"]
        cost = 5 + (n + 7) // 8 + (n - m) * case["signed_bytes"] + 4 * m
        if not case["exact_words"] or cost != case["frame_bytes"] or 4 * n != case["raw_bytes"]:
            raise ValueError("inconsistent dyadic frame")
    if (q["words"], q["scale_exponent"], q["signed_bytes"], q["raw_escapes"]) != (256, -2, 1, 0):
        raise ValueError("quarter-step experiment requires the original fixture")
    return dict(
        slug="integer-cost", question="Can one tiny value make a block bigger?",
        answer="Yes. Give every number the same ruler and the smallest mark can make every measurement longer.",
        result="Mixed",
        finding=f'Exact integer storage took {q["frame_bytes"]} B for {q["raw_bytes"]:,} B of quarter steps, '
                f'{extremes["frame_bytes"]} B for {extremes["raw_bytes"]} B of extremes and '
                f'{broad["frame_bytes"]:,} B for {broad["raw_bytes"]:,} B across the exponent range.',
        why="A block of heights on quarter steps needs only small signed integers. One finer reading can widen every slot.",
        boundary="Keep raw words when they win. Preserve negative zero, infinities and NaN bit patterns separately. "
                 "Exact storage alone says nothing about rounding during arithmetic or speed on a processor.",
        maths="Store each finite value as an integer × 2ᵉ. In the quarter-step block the lowest value is −32, "
              "so e ≤ −2 needs 6 − e signed bits per slot. Round up to whole bytes. Add a 5 B header, "
              "one bitmap bit per word rounded up to a byte, and 4 B per raw escape in place of its slot.",
        transfer="LAB-001 · Compare exact scales per terrain block, with raw fallback and an independent validity mask.",
        related=["purpose"], evidence=["integer"],
        play="""
<div class="controls">
<label>Recorded block<select id="block">
<option value="0">256 quarter steps</option><option value="1">Nine extremes</option>
<option value="2">2,048 exponent samples</option></select></label>
<label id="fine" for="exp">Replace +¼ with <span id="unit"></span>
<input type="range" min="-149" max="-2" value="-2" id="exp"></label>
</div>
<div class="metrics" aria-live="polite">
<div><strong id="raw"></strong><small>Original words</small></div>
<div><strong id="packed"></strong><small>Integer frame</small></div>
<div><strong id="saving"></strong><small id="direction"></small></div>
</div>
<p id="width"></p><p class="hint" id="detail"></p>
<button type="button" id="tiny">Try the tiniest step</button>
<button type="button" id="restore">Restore quarter steps</button>""",
        script=f"const cases={_js(cases)};\n"+"""
const bytes = n => n.toLocaleString('en-AU') + ' B';
function draw() {
  const i = Number($('block').value), c = cases[i], n = c.words, m = c.raw_escapes;
  $('fine').hidden = i !== 0;
  const e = i ? c.scale_exponent : Number($('exp').value);
  $('unit').textContent = '2^' + e;
  const width = i ? c.signed_bytes : Math.ceil((6-e)/8);
  const total = 5 + Math.ceil(n/8) + width*(n-m) + 4*m, delta = total-c.raw_bytes;
  $('raw').textContent = bytes(c.raw_bytes);
  $('packed').textContent = bytes(total);
  $('saving').textContent = bytes(Math.abs(delta));
  $('direction').textContent = delta > 0 ? 'Extra' : 'Saved';
  $('width').textContent = (n-m) + ' signed slots × ' + bytes(width) + ' + ' + bytes(m*4)
      + ' in raw escapes + ' + bytes(5 + Math.ceil(n/8)) + ' for the header and bitmap.';
  $('detail').textContent = i || e === -2 ? 'Recorded block · Every original 32-bit word survived.'
      : 'Calculated example · Only one value changed. The common step is now 2^' + e + '.';
}
$('block').onchange = () => { $('exp').value = -2; draw(); };
$('exp').oninput = draw;
function setStep(e) { $('block').value = 0; $('exp').value = e; draw(); }
$('tiny').onclick = () => setStep(-149);
$('restore').onclick = () => setStep(-2);
draw();""")


def _stride(suites):
    names, trials, summary = [], [], []
    for suite, report in suites.items():
        wins = eligible = 0
        for name, row in sorted(report["cases"].items()):
            probe = row["stride"]
            if probe["status"] == "short":
                continue
            scores = probe["compared"]
            step = probe["chosen_stride"]
            if min(scores, key=lambda pair: (-pair[0], pair[1]))[1] != step:
                raise ValueError("stride winner disagrees with first window")
            hits, base = probe["next_window_hits"], probe["next_window_lag1_hits"]
            eligible += 1
            wins += hits > base
            names.append(f"{suite.title()} · {name}")
            trials.append([scores, step, hits, base, probe["compared_pairs_per_window"]])
        summary.append(f"{wins} of {eligible} {suite.title()}")
    deltas = [hits-base for _, _, hits, base, _ in trials]
    best, worst = deltas.index(max(deltas)), deltas.index(min(deltas))
    return dict(
        slug="stride", question="Will the rhythm repeat?",
        answer="A byte can resemble its distant neighbour more often than the one beside it. The next stretch can reverse the pattern.",
        result="Mixed",
        finding=f'The chosen spacing beat adjacent bytes on the next window in {summary[0]} and {summary[1]} files, '
                f'but lost {abs(min(deltas))} matches on {names[worst]}.',
        why="A short probe can suggest how far back a predictor should look. Moving the test window reveals whether that clue travels.",
        boundary="Only files with two 4 KiB windows qualify. Both suites include the same fax. "
                 "Repeated values alone establish neither file structure nor a saving in compressed bytes.",
        maths="For each of 13 distances d, count positions i from 256 to 4,095 where byte[i] = byte[i − d]. "
              "Pick the smallest distance with the most matches. Freeze it and compare against d = 1 in the next 4 KiB.",
        transfer="LAB-003 · Test candidate band spacings against shuffled and deliberately interleaved controls.",
        related=["purpose"], evidence=["purpose-"+s for s in suites],
        play=f"""
<div class="controls">
<label>Eligible file<select id="file">{_options(names)}</select></label>
<label>First window · inspect a spacing<select id="lag"></select></label>
</div>
<div class="metrics" aria-live="polite">
<div><strong id="first"></strong><small>First window</small></div>
<div><strong id="next"></strong><small>Next window</small></div>
<div><strong id="change"></strong><small>Next gain in matches</small></div>
</div>
<p id="choice"></p><p class="hint" id="compared"></p>
<button type="button" id="loss">Find the reversal</button>
<button type="button" id="gain">Find the biggest gain</button>""",
        script=f"const trials={_js(trials)}, best={best}, worst={worst};\n"+"""
function draw() {
  const [scores, step, hits, base, size] = trials[$('file').value];
  const [first, d] = scores[$('lag').value];
  const check = d === step ? hits : d === 1 ? base : null;
  const delta = check === null ? null : check - base;
  $('first').textContent = first;
  $('next').textContent = check === null ? 'Untested' : check;
  $('change').textContent = delta === null ? '—' : (delta > 0 ? '+' : '') + delta;
  $('choice').textContent = 'The first window chose a gap of ' + step + (step === 1 ? ' byte.' : ' bytes.')
       + (check === null ? ' Only that gap and adjacent bytes were tested on the next window.' : '');
  $('compared').textContent = 'Adjacent bytes matched ' + scores[0][0] + ' times, then ' + base
      + ' times. Each window compares ' + size.toLocaleString('en-AU') + ' pairs.';
}
function loadTrial(i) {
  $('file').value = i;
  const [scores, step] = trials[i], picker = $('lag');
  picker.replaceChildren();
  scores.forEach(([,d], index) => picker.add(new Option(d + (d === 1 ? ' byte' : ' bytes')
      + (d === step ? ' · chosen' : ''), index, false, d === step)));
  draw();
}
$('file').onchange = () => loadTrial($('file').value);
$('lag').onchange = draw;
$('gain').onclick = () => loadTrial(best);
$('loss').onclick = () => loadTrial(worst);
loadTrial(best);""")


def _purpose(suites):
    def aggregate(rows):
        histograms = {}
        for name in ("crossing", "count", "both"):
            counts = [row["queries"][name]["first_exact"] for row in rows]
            histograms[name] = list(map(sum, zip(*counts, strict=True)))
            if len(histograms[name]) != 9 or sum(histograms[name]) != sum(r["raw_bytes"] for r in rows):
                raise ValueError("incomplete prefix census")
        return [sum(r["original_fra1"] for r in rows), sum(r["remapped_fra1"] for r in rows), histograms]

    totals = [aggregate(list(report["cases"].values())) for report in suites.values()]
    if len({report["table_sha256"] for report in suites.values()}) != 1:
        raise ValueError("cannot charge a shared inverse across different layouts")
    table = suites["synthetic"]["inverse_table_bytes"]
    example = aggregate([suites["synthetic"]["cases"]["discovery_alternating"]])
    costs = [f"{after-before:,}" for before, after, _ in totals]
    return dict(
        slug="purpose", question="Do earlier answers mean smaller files?",
        answer="A clever numbering can settle a question before the last bit arrives. The same numbering made every tested suite larger overall.",
        result="Negative",
        finding=f'Remapping before FRA1 added {costs[0]} B on synthetic data, {costs[1]} B on Canterbury and '
                f'{costs[2]} B on Calgary, before paying for a table.',
        why="An open bit is one cell in a two-row, four-column map. The numbering groups maps by a left-to-right path "
            "and how many cells are open. Such neighbours can be awkward for a byte predictor.",
        boundary="Only uncompressed codes support these prefix answers. File bytes stand in for maps. The two suites "
                 "share a fax. Count signalling, physical reads and table costs before choosing a layout.",
        maths="A prefix settles the selected question if all compatible maps agree. Sum first-exact counts through the chosen bit. "
              "Separately subtract original FRA1 bytes from remapped FRA1 bytes, then charge the inverse once if sent.",
        transfer="LAB-002 · Compare a separate crossing index with a reversible layout on real validity masks.",
        related=["stride", "integer-cost"], evidence=["purpose-"+s for s in suites],
        play=f"""
<div class="controls">
<label>Input<select id="suite">{_options([s.title() for s in suites] + ["Alternating bytes · one synthetic file"])}</select></label>
<label>Question<select id="query"><option value="crossing">Path across?</option>
<option value="count">How many open cells?</option><option value="both">Both answers</option></select></label>
<label for="bits">Uncompressed bits received · <span id="ktext"></span>
<input type="range" id="bits" min="0" max="8" value="4"></label>
<label>Inverse table<select id="table"><option value="0">Already shared</option>
<option value="{table}">Send once · {table} B</option></select></label>
</div>
<div class="metrics" aria-live="polite">
<div><strong id="settled"></strong><small>Answers known</small></div>
<div><strong id="unknown"></strong><small>Still uncertain</small></div>
<div><strong id="cost"></strong><small id="effect"></small></div>
</div>
<p id="bill"></p><p class="hint">Move the slider. The answer count changes while the compressed packets stay the same.</p>
<button type="button" id="win">Try one winning file</button>
<button type="button" id="charge">Charge for its table</button>
<button type="button" id="reset-suite">Restore suite</button>""",
        script=f"const suites={_js(totals+[example])};\n"+"""
const fmt = n => n.toLocaleString('en-AU');
function draw() {
  const [before, after, counts] = suites[$('suite').value], bins = counts[$('query').value];
  const k = +$('bits').value, table = +$('table').value, delta = after + table - before;
  const sum = a => a.reduce((x,y) => x+y, 0);
  $('ktext').textContent = k + ' / 8';
  $('settled').textContent = fmt(sum(bins.slice(0,k+1)));
  $('unknown').textContent = fmt(sum(bins.slice(k+1)));
  $('cost').textContent = fmt(Math.abs(delta)) + ' B';
  $('effect').textContent = delta < 0 ? 'Stored bytes saved' : 'Extra stored bytes';
  $('bill').textContent = 'FRA1 · ' + fmt(before) + ' B originally. After remapping, '
      + fmt(after) + ' B in packets + ' + table + ' B for the table.';
}
for (const id of ['suite','query','table']) $(id).onchange = draw;
$('bits').oninput = draw;
$('win').onclick = () => { $('suite').value = suites.length-1; $('table').selectedIndex = 0; draw(); };
$('charge').onclick = () => { $('table').selectedIndex = 1; draw(); };
$('reset-suite').onclick = () => {
  for (const id of ['suite','query','table']) $(id).selectedIndex = 0;
  $('bits').value = 4; draw();
};
draw();""")


def entries(data):
    suites = {s: data["purpose-"+s] for s in ("canterbury", "calgary")}
    return [_integer(data["integer"]), _stride(suites), _purpose({"synthetic": data["purpose-synthetic"], **suites})]
