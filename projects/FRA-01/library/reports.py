"""Recalculate costs from the two historical reports. No private runner required."""
import json
import re


def _numbers(pattern, report):
    matches = re.findall(pattern, report)
    if len(matches) != 1:
        raise ValueError("expected one matching historical record")
    return tuple(int(n.replace(",", "").replace("−", "-")) for n in matches[0])


def _residual(report):
    cells = [line.strip("|").split(" | ") for line in report.splitlines() if line.startswith("| ")]
    rows = [[c.strip() for c in row] for row in cells]
    common, extra = _numbers(r"measured ([\d,]+) common bytes .*?FRX adds ([\d,]+) bytes", report)
    fax = None
    totals = {}
    for suite, shared in (("Canterbury", "ptt5"), ("Calgary", "pic")):
        files = {}
        for row in rows:
            if len(row) == 6 and row[0] == suite and row[1].startswith("`"):
                name = row[1].strip("`")
                a, b, delta = (int(v.replace(",", "").replace("−", "-")) for v in row[2:5])
                if name in files or b - a != delta:
                    raise ValueError("inconsistent FRX member")
                files[name] = (a, b)
        count, = [int(row[1]) for row in rows if row[0] == suite and len(row) == 4]
        pair = tuple(map(sum, zip(*files.values(), strict=True)))
        a, b, delta = _numbers(r"\| " + suite + r" \| [\d,]+ \| ([\d,]+) \| ([\d,]+) \| ([+\d,]+) \|", report)
        if len(files) != count or pair != (a, b) or delta != b-a or (fax and files[shared] != fax):
            raise ValueError("inconsistent FRX suite")
        fax = files[shared]
        totals[suite] = [a, b, count]
    if "Canterbury `ptt5` and Calgary `pic` are the same" not in report:
        raise ValueError("missing duplicate identity")
    both = list(map(sum, zip(*totals.values(), strict=True)))
    unique = [both[0]-fax[0], both[1]-fax[1], both[2]-1]
    totals["Deduplicated suites"] = unique
    for label, (a, b, _) in totals.items():
        installed = _numbers(r"\| " + label + r" \| Initial \| ([\d,]+) \| ([\d,]+) \| ([+\d,]+) \|", report)
        if installed != (a+common, b+common+extra, b-a+extra):
            raise ValueError("inconsistent FRX source charge")
    unique_delta = unique[1] - unique[0]
    if _numbers(r"FRA1 ([\d,]+); FRX ([\d,]+); delta \+([\d,]+)", report) != (*unique[:2], unique_delta):
        raise ValueError("inconsistent FRX deduplicated totals")
    choices = [unique, totals["Canterbury"], totals["Calgary"], both]
    return dict(
        slug="residual", question="Can one fax flip the verdict?",
        answer="Yes. One fax made a new compressor lose on Canterbury. The same fax appears under a different name in Calgary.",
        result="Negative",
        finding=f'The v1 report shows {fax[1]-fax[0]:,} B of expansion on the fax and {unique_delta:,} B across all '
                f'{unique[2]} distinct files, rising to {unique_delta+extra:,} B with the extra code.',
        why="FRX changes how the predictor’s errors are stored. A single difficult file can outweigh all the gains elsewhere.",
        boundary="Removing the fax is a sensitivity test. Keep it once in the combined result. Only one generated family "
                 "gained and neither final control improved. FRX stayed separate from FRA1.",
        maths=f"Sum each file’s complete packet size, counting ptt5 and pic as one object for distinct content. "
              f"One initial-bank installation adds {common:,} B to both totals and another {extra:,} B to FRX. "
              "Both banks gave identical packet sizes on these suites.",
        transfer="LAB-003 · Check for shared content and charge the decoder before accepting a residual code.",
        related=["purpose", "old-reader"], evidence=["residual"],
        play="""
<div class="controls">
<label>Files to compare<select id="scope">
<option value="0">Both · unique files</option><option value="1">Canterbury</option>
<option value="2">Calgary</option><option value="3">Both · count repeats</option></select></label>
<label>Shared fax<select id="fax"><option value="1">Keep</option><option value="0">Remove all copies</option></select></label>
<label>Dependencies<select id="source"><option value="0">Packets only</option>
<option value="1">One installation</option></select></label>
</div>
<div class="metrics" aria-live="polite">
<div><strong id="original"></strong><small>FRA1</small></div>
<div><strong id="candidate"></strong><small>FRX</small></div>
<div><strong id="difference"></strong><small id="verdict"></small></div>
</div>
<p id="invoice"></p><p class="hint">Recalculated from recorded file sizes. Try removing the fax from Canterbury, then add the source.</p>
<button id="flip" type="button">Show the apparent win</button>
<button id="install" type="button">Add the source</button>
<button id="unique" type="button">Restore unique files</button>""",
        script=f"const [sets,fax,common,extra]={json.dumps([choices, fax, common, extra])};\n"+"""
const bytes = n => n.toLocaleString('en-AU') + ' B';
function draw() {
  const i = +$('scope').value, copies = i === 3 ? 2 : 1;
  const removed = $('fax').value === '0' ? copies : 0, install = +$('source').value;
  const [a,b,count] = sets[i], first = a - removed*fax[0] + install*common;
  const second = b - removed*fax[1] + install*(common+extra), diff = second-first;
  $('original').textContent = bytes(first);
  $('candidate').textContent = bytes(second);
  $('difference').textContent = bytes(Math.abs(diff));
  $('verdict').textContent = diff < 0 ? 'FRX saves' : 'FRX adds';
  $('invoice').textContent = (count-removed) + ' files · ' + (copies-removed)
      + (copies-removed === 1 ? ' copy' : ' copies') + ' of the fax · '
      + bytes(install*extra) + ' of extra source.';
}
for (const id of ['scope','fax','source']) $(id).onchange = draw;
function select(i, keep) { $('scope').value=i; $('fax').value=keep; $('source').value=0; draw(); }
$('flip').onclick = () => select(1,0);
$('install').onclick = () => { $('source').value=1; draw(); };
$('unique').onclick = () => select(0,1);
draw();""")


def _reader(report):
    line, = [s.split("|")[2] for s in report.splitlines() if s.startswith("| F07 · precomposed evaluator |")]
    packets, maps, inputs, size, container, peak, fallback = _numbers(
        r"(\d+) packets; all (\d+)×(\d+) map entries match. Table: ([\d,]+) logical bytes, "
        r"([\d,]+) Python-container bytes, ([\d,]+)-byte peak; .*fallback verified for all (\d+)", line)
    (times,) = re.findall(r"startup median (\d+\.\d+) ms wall\. Decode median wall: "
                          r"reference (\d+\.\d+) µs, alternate (\d+\.\d+) µs", line)
    setup, reference, alternate = map(float, times)
    if packets != fallback or size != maps * inputs or alternate <= reference or "Defer integration" not in line:
        raise ValueError("F07 report no longer supports this projection")
    return dict(
        slug="old-reader", question="Can a new reader speed up old files?",
        answer="The trial reader replaced calculations with a lookup table. It read the same packets correctly, but took longer even after setup.",
        result="Negative",
        finding=f'F07 recorded a {setup} ms median startup and {alternate} µs median decode against {reference} µs '
                f'for the reference, with fallback verified on all {packets} packets.',
        why=f"All {maps} × {inputs} answers matched. The {size:,} B table occupied {container:,} B in Python, "
            f"with a {peak:,} B peak. Reusing a table can spread the cost of building it.",
        boundary="The reported decode itself was slower. More reads cannot repay setup at these rates. "
                 "Integration was deferred pending a real storage test. Cold reads and energy were unmeasured.",
        maths="Projected time = setup + reads × median decode. With a faster reader, savings start once reads × "
              "(reference − alternate) exceeds setup. This projection uses historical medians. Actual batch timing may differ.",
        transfer="PRISM · Test compatible readers on old packets with cold reads and verified fallback.",
        related=["residual"], evidence=["campaign"],
        play=f"""
<div class="controls">
<label for="reads">Reads · <span id="number"></span>
<input type="range" min="1" max="2000" value="{packets}" id="reads"></label>
<label>Table setup<select id="startup"><option value="1">Build once</option>
<option value="0">Already built</option></select></label>
<label>Alternate decode<select id="speed"><option value="1">Recorded median</option>
<option value="2">What if twice as fast?</option></select></label>
</div>
<div class="metrics" aria-live="polite">
<div><strong id="base"></strong><small>Reference estimate</small></div>
<div><strong id="alt"></strong><small>Table estimate</small></div>
<div><strong id="gap"></strong><small id="direction"></small></div>
</div>
<p id="threshold"></p><p class="hint">Projection from historical medians. The faster reader is hypothetical.</p>
<button type="button" id="whatif">Try 1,000 reads at twice the speed</button>
<button type="button" id="revert">Restore recorded rates</button>""",
        script=f"const [ms,ref,alt,n]={json.dumps([setup, reference, alternate, packets])};\n"+"""
const time = us => (Math.round(us)/1000).toFixed(3) + ' ms';
function draw() {
  const reads = +$('reads').value, setup = ms*1000*Number($('startup').value);
  const rate = alt / Number($('speed').value), a = reads*ref, b = setup + reads*rate;
  $('number').textContent = reads.toLocaleString('en-AU');
  $('base').textContent = time(a);
  $('alt').textContent = time(b);
  $('gap').textContent = time(Math.abs(a-b));
  $('direction').textContent = a > b ? 'Time saved' : 'Time added';
  $('threshold').textContent = rate >= ref ? 'No crossover. The table takes longer on every read.'
      : 'At this hypothetical speed, the table first wins at ' + (Math.floor(setup/(ref-rate))+1)
      + (setup ? ' reads.' : ' read.');
}
$('reads').oninput = draw;
$('speed').onchange = $('startup').onchange = draw;
function scenario(count, speed) { $('reads').value=count; $('speed').value=speed; $('startup').value=1; draw(); }
$('whatif').onclick = () => scenario(1000,2);
$('revert').onclick = () => scenario(n,1);
draw();""")


def entries(data):
    return [_residual(data["residual"]), _reader(data["campaign"])]
