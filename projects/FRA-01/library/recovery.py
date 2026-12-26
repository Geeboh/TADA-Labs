"""Offline experiments for the three recovery questions in fra01.recovery."""


def entries(data):
    record = data["recovery"]
    # These controls reproduce the v1 fixture geometry and its three-record profile.
    affine, agg, aliases = (record[k] for k in ("affine", "aggregates", "aliases"))
    if (affine["blocks"] != 256 * 128 or affine["cyclic_pairs_recovered"] != 256**2 * 128
            or affine["candidates_per_even_observation"] != 2
            or agg["side"] != 64 or agg["raw_bytes"] != 4096
            or len(set(aliases["identity_ids"])) != 16 or aliases["identity_ids"][0] != 0
            or aliases["stripes"] != 256 or aliases["single_record_erasures_repaired"] != 3 * 256
            or aliases["wrong_after_normalization_if_profile_assumed"] != 3 * 255):
        raise ValueError("Recovery evidence no longer matches these examples")
    return [_observations(record["affine"]), _equations(record["aliases"]),
            _index(record["aggregates"])]


def _observations(affine):
    return dict(
        slug="two-observations",
        question="When do two bytes beat 128?",
        answer="Start anywhere on a ring of 256 numbers. Take the same odd step each time. "
               "Two neighbours tell us the whole sequence. Every other sample leaves a choice.",
        result="Positive",
        finding=f"All {affine['cyclic_pairs_recovered']:,} adjacent pairs with known positions identified "
                f"their sequence among {affine['blocks']:,}, while every set of "
                f"{affine['even_samples_per_block']} even positions fit "
                f"{affine['candidates_per_even_observation']} sequences.",
        why="A second observation can settle a question that 128 others leave open. "
            "Here the positions matter as much as the values.",
        boundary=f"The receiver needs the rule and the positions. Every {affine['parameter_bits']}-bit "
                 "description is valid, so a changed bit can silently select a different sequence.",
        maths="x[i] = (start + i × step) mod 256. Subtract neighbours to find the step, "
              "then subtract i steps to find the start. Adding 128 to the step changes "
              "every odd position and leaves every even position alone.",
        transfer="SISYPHUS · Test which combinations of surviving fragments remove ambiguity.",
        related=["repair-index", "repair-equations"], evidence=["recovery"],
        play="""
<div class="controls">
  <div><label for="stride">Odd step</label> <output id="step" for="stride"></output>
    <input id="stride" type="range" min="1" max="255" step="2" value="13"></div>
  <div><label for="position">First position</label> <output id="pos" for="position"></output>
    <input id="position" type="range" min="0" max="255" value="4"></div>
</div>
<p class="hint">The sequence starts at 37. Try position 255 to cross the end of the ring.</p>
<button type="button" id="sample">Keep only even positions</button>
<div aria-live="polite">
  <p id="received"></p>
  <div class="metrics">
    <div><strong id="bytes"></strong><small>Bytes received</small></div>
    <div><strong id="matches"></strong><small>Possible sequences</small></div>
    <div><strong id="steps"></strong><small>Possible steps</small></div>
  </div>
  <p id="difference"></p>
</div>""",
        script="""
let even = false;
function render() {
  const step = +$('stride').value, i = +$('position').value, j = (i + 1) & 255;
  const at = k => (37 + k * step) & 255;
  $('step').textContent = step;
  $('pos').textContent = even ? '· all even' : i;
  $('position').disabled = even;
  $('sample').textContent = even ? 'Restore two neighbours' : 'Keep only even positions';
  const positions = even ? Array.from({length:128}, (_,k) => 2*k) : [i, j];
  // Infer both parameters from observations alone. The start is unknown to the receiver.
  const candidates = [];
  for (let d = 1; d < 256; d += 2) {
    const first = positions[0], a = (at(first) - first*d) & 255;
    if (positions.every(k => ((a + k*d) & 255) === at(k))) candidates.push({a, d});
  }
  $('received').textContent = even
    ? 'At 0, 2, 4, …, 254 we see ' + [0,2,4].map(at).join(', ') + ', …, ' + at(254) + '.'
    : 'Position ' + i + ' holds ' + at(i) + '. Position ' + j + ' holds ' + at(j) + '.';
  $('bytes').textContent = positions.length;
  $('matches').textContent = candidates.length;
  $('steps').textContent = candidates.map(c => c.d).join(' or ');
  $('difference').textContent = even
    ? 'Both fit every received byte. At position 1 they predict ' +
      candidates.map(c => (c.a + c.d) & 255).join(' and ') + '. Which did we lose?'
    : 'Recovered start ' + candidates[0].a + '. One step size fits, even across the wrap.';
}
$('sample').onclick = () => { even = !even; render(); };
$('position').oninput = $('stride').oninput = render;
render();
""",
    )


def _equations(aliases):
    ids = aliases["identity_ids"]
    records = 3 * aliases["stripes"]
    return dict(
        slug="repair-equations",
        question="Can an equation repair its neighbour?",
        answer="Sixteen ways to say “leave this byte alone” all decode alike. "
               "Choosing which one to write can carry a clue about a missing record.",
        result="Mixed",
        finding=f"A trusted rule repaired {aliases['single_record_erasures_repaired']} of {records} known erasures in "
                f"{aliases['alias_bytes']}-byte packets, but assuming it survived simplification "
                f"gave {aliases['wrong_after_normalization_if_profile_assumed']} wrong repairs.",
        why="Simplifying a formula can preserve every decoded byte while destroying "
            "the extra information in the choice of formula.",
        boundary=f"Only three constant 64-byte records, intact survivors and an agreed rule. "
                 f"A one-byte marker brings the packet to {aliases['alias_plus_one_byte_profile_marker_bytes']} "
                 "bytes, the same cost as adding explicit parity instead. Reject uncertain provenance.",
        maths="XOR the three seeds to get a check byte. Split it into four-bit halves H and L. "
              "The three formula choices encode H, L and H XOR L. Any two recover the third. "
              "XOR the check byte with the surviving seeds to restore the missing one.",
        transfer="PHOENIX · Test whether repacking preserves the recovery rule before trusting a repair.",
        related=["repair-index", "two-observations"], evidence=["recovery"],
        play="""
<p>Each record repeats one seed 64 times. Compare an erasure before and after
rewriting all three formulas as the same identity.</p>
<div class="controls">
  <div><label for="trial">Check byte</label> <output id="parity" for="trial"></output>
    <input type="range" min="0" max="255" id="trial" value="93"></div>
  <div><label for="lost">Erased record</label>
    <select id="lost"><option value="0">A</option><option value="1" selected>B</option>
      <option value="2">C</option></select></div>
</div>
<button type="button" id="simplify">Simplify the formulas</button>
<div aria-live="polite">
  <div class="metrics">
    <div><strong id="rec0"></strong><small>Record A</small></div>
    <div><strong id="rec1"></strong><small>Record B</small></div>
    <div><strong id="rec2"></strong><small>Record C</small></div>
  </div>
  <p id="identity"></p><p id="repair"></p>
</div>
<p class="hint">The slider selects one of 256 tested triples. Try zero after simplifying.
This models the seed arithmetic only.</p>""",
        script=f"const ids = {ids};\n" + """
let simplified = false;
function render() {
  const p = +$('trial').value, missing = +$('lost').value;
  const a = (19*p + 57) & 255, b = (29*p + 157) & 255;
  const seeds = [a, b, p ^ a ^ b];
  const high = p >> 4, low = p & 15, ranks = [high, low, high ^ low];
  $('parity').textContent = p;
  $('simplify').textContent = simplified ? 'Restore the formula choices' : 'Simplify the formulas';
  const wire = ranks.map((rank,i) => {
    $('rec'+i).textContent = i === missing ? 'Lost' : seeds[i];
    return i === missing ? null : ids[simplified ? 0 : rank];
  });
  $('identity').textContent = 'Surviving formula IDs in order · ' +
    wire.map(id => id === null ? 'lost' : id).join(' / ');
  const symbols = wire.map(id => id === null ? 0 : ids.indexOf(id));
  symbols[missing] = symbols[0] ^ symbols[1] ^ symbols[2];
  const check = (symbols[0] << 4) | symbols[1];
  const guess = seeds.reduce((x, s, i) => i === missing ? x : x ^ s, check);
  const outcome = simplified
    ? (guess === seeds[missing] ? 'Correct by chance. ' : 'Wrong repair. ') +
      'Without the rule, refuse this guess.'
    : 'Exact repair under the agreed rule.';
  $('repair').textContent = 'Inferred check byte ' + check + '. Rebuilt seed ' + guess +
    '. Original seed ' + seeds[missing] + '. ' + outcome;
}
$('simplify').onclick = () => { simplified = !simplified; render(); };
$('trial').oninput = $('lost').onchange = render;
render();
""",
    )


def _index(aggregates):
    single, lines = aggregates["single_sum"], aggregates["line_sums"]
    return dict(
        slug="repair-index",
        question="Can an index repair its own data?",
        answer="A sum kept for computing a mean can also restore one missing number. "
               "On a 64 × 64 tile, a sum for each column can restore a whole missing row.",
        result="Mixed",
        finding=f"On one generated tile, {lines['packed_bits'] // 8} packed bytes of row and "
                f"column sums repaired all {lines['whole_row_erasures_repaired']} single-row losses "
                f"and {lines['substitutions_repaired']:,} single-byte inversions tested separately.",
        why=f"A {single['packed_bits']}-bit total gives the exact mean and one known missing byte. "
            "Repair alone needs only the low eight bits of that total.",
        boundary="Keep the sums intact. Four missing corners can leave multiple answers, "
                 "even with every row and column total. The arrangement of losses matters.",
        maths="Missing value = stored sum − sum of survivors. A missing row leaves one gap "
              "per column. At four corners, adding one on one diagonal and subtracting one on "
              "the other leaves every line sum unchanged.",
        transfer="ARGUS · Test whether existing diagnostic summaries can repair an erased region.",
        related=["two-observations", "repair-equations"], evidence=["recovery"],
        play="""
<div class="controls">
  <div><label for="damage">Erase from the test tile</label>
    <select id="damage"><option value="one">One byte</option>
      <option value="row">One row</option><option value="corners">Four corners</option></select></div>
  <div id="location"><label for="row">Row</label> <output id="rowNum" for="row"></output>
    <input type="range" min="0" max="63" id="row" value="19"></div>
</div>
<p id="columnControl"><label for="column">Column</label> <output id="colNum" for="column"></output>
  <input type="range" min="0" max="63" id="column" value="7"></p>
<div id="witness" hidden>
  <p>Try two possible fillings. The dots stand for intact cells.</p>
  <div id="corners" style="font:600 1.2rem/1.6 monospace;white-space:pre"></div>
  <button type="button" id="swap">Swap the diagonals</button>
</div>
<div aria-live="polite">
  <p id="calculation"></p><p id="resolution"></p>
</div>""",
        script=f"const corners = {lines['corner_witnesses']};\n" + """
const tile = Array.from({length:4096}, (_,i) => {
  const r = i >> 6, c = i & 63;
  return (73*r + 11*c + 3*r*c + 19) & 255;
});
const positions = [0, 63, 4032, 4095];
positions.forEach((k,i) => tile[k] = corners[0][i]);
function totals(samples) {
  const rows = Array(64).fill(0), cols = Array(64).fill(0);
  let total = 0;
  samples.forEach((v,k) => {
    rows[k >> 6] += v;
    cols[k & 63] += v;
    total += v;
  });
  return {rows, cols, total};
}
const stored = totals(tile);
let alternative = 0;
function render() {
  const mode = $('damage').value, r = +$('row').value, c = +$('column').value;
  $('rowNum').textContent = r;
  $('colNum').textContent = c;
  $('location').hidden = mode === 'corners';
  $('columnControl').hidden = mode !== 'one';
  $('witness').hidden = mode !== 'corners';
  const trial = tile.slice();
  if (mode === 'corners') {
    const values = corners[alternative];
    positions.forEach((k,i) => trial[k] = values[i]);
    const current = totals(trial);
    const changes = ['rows','cols'].reduce((sum,axis) => sum +
      current[axis].filter((v,i) => v !== stored[axis][i]).length, 0);
    $('corners').textContent = values[0]+' ··· '+values[1]+'\\n⋮     ⋮\\n'+values[2]+' ··· '+values[3];
    $('calculation').textContent = changes + ' of 128 line sums changed. Total ' + current.total + '.';
    $('resolution').textContent = (alternative ? 'Different tile. ' : 'Original tile. ') +
      'Both fit. The receiver must report uncertainty.';
    return;
  }
  if (mode === 'row') trial.fill(0, 64*r, 64*r + 64);
  else trial[64*r + c] = 0;
  const left = totals(trial);
  if (mode === 'row') {
    const recovered = stored.cols.map((s,k) => s - left.cols[k]);
    const count = recovered.filter((v,k) => v === tile[64*r+k]).length;
    $('calculation').textContent = 'Column 0 gives ' + stored.cols[0] + ' − ' + left.cols[0] +
      ' = ' + recovered[0] + '. Repeat once per column.';
    $('resolution').textContent = count + ' of 64 bytes in row ' + r + ' match the original.';
  } else {
    const recovered = stored.total - left.total;
    $('calculation').textContent = 'Total ' + stored.total + ' − survivors ' + left.total + ' = ' + recovered + '.';
    $('resolution').textContent = 'Original byte ' + tile[64*r+c] + '. Exact mean ' + stored.total / 4096 + '.';
  }
}
$('swap').onclick = () => { alternative = 1 - alternative; render(); };
$('row').oninput = $('column').oninput = $('damage').onchange = render;
render();
""",
    )
