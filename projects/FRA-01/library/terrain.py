"""Interactive notes on answering questions without every sample."""
from hashlib import sha256
import json
from random import Random


def entries(data):
    return [_pairs(data["terrain"]["pairs"]), _mountain(data["terrain"]["terrain"]),
            _offset(data["recovery"]["offset"])]


def _pairs(pairs):
    order = ("raw", "interleaved", "ranked")
    counts = [[row["gt0_definite"] for row in pairs["layouts"][key]["prefixes"]]
              for key in order]
    if (pairs["ordered_pairs"] != 65536 or any(len(row) != 17 for row in counts)
            or counts[2][8] != 65280 or counts[2][9] != 65536):
        raise ValueError("Unexpected pair census")
    raw, _, ranked = [row[8] for row in counts]
    peak = [pairs["layouts"][key]["one_bit"]["signed_difference_abs_error_max"]
            for key in order]
    return dict(
        slug="pair-order", question="Can nine bits compare two bytes?",
        answer="Sort pairs by the gap between them. Nine bits then tell you whether "
               "B exceeds A for every pair, even if you cannot reconstruct either byte.",
        result="Mixed",
        finding=f"With eight bits the sorted layout settled {ranked:,} of "
                f"{pairs['ordered_pairs']:,} comparisons, versus {raw:,} with A sent first.",
        why="All positive gaps come first. Only the group straddling the boundary "
            "between positive gaps and ties can leave the receiver guessing.",
        boundary=f"Every code is valid. A silent bit flip can distort the gap by up to "
                 f"{peak[2]} in the sorted layout versus {peak[0]} in the raw layout. "
                 "Exact reconstruction still takes 16 bits in the worst case.",
        maths="Use signed B − A without wrapping. Sort largest gap first, then smallest A. "
              "The first k bits select a group of 2^(16 − k) consecutive pairs. "
              "Answer yes if its smallest gap is positive and no if its largest is zero or less.",
        transfer="LAB-001 · Compare this ordering with a separate slope-direction index "
                 "and charge both for the bytes physically read.",
        related=["offset", "mountain"], evidence=["terrain"],
        play="""
<div class="controls">
<label for="a">A · <output id="av" for="a"></output>
<input id="a" type="range" min="0" max="255" value="52"></label>
<label for="b">B · <output id="bv" for="b"></output>
<input id="b" type="range" min="0" max="255" value="105"></label>
<label for="bits">Bits received · <output id="bvBits" for="bits"></output>
<input id="bits" type="range" min="0" max="16" value="8"></label>
</div>
<p>Does B exceed A? Each dot hides one bit of the sorted address.</p>
<div id="address" style="font:600 clamp(15px,4vw,21px) monospace;letter-spacing:.09em"></div>
<p aria-live="polite"><strong id="verdict"></strong> <span id="interval"></span></p>
<button id="tie" type="button">Find an ambiguous pair</button>
<button id="next" type="button">Reveal bit nine</button>
<p class="hint">Certain answers across all 65,536 pairs at the selected length</p>
<div class="metrics">
<div><strong id="raw"></strong><small>A first</small></div>
<div><strong id="interleaved"></strong><small>Alternate bits</small></div>
<div><strong id="ranked"></strong><small>Sort by gap</small></div>
</div>""",
        script="""
const expected = %s;
const words = Array.from({length:65536}, (_,i)=>i);
const gap = w => (w & 255) - (w >> 8);
const ranked = words.slice().sort((x,y)=>gap(y)-gap(x) || x-y);
const rank = new Uint16Array(words.length);
ranked.forEach((word,i)=>rank[word]=i);
const spread = words.slice(0,256).map(x=>{
  let v=0;
  for(let k=0;k<8;k++) v |= ((x>>k)&1) << (2*k);
  return v;
});
const woven = new Uint16Array(words.length);
for(const w of words) woven[2*spread[w>>8]+spread[w&255]]=w;
// Independently scan the groups in all three layouts at every length.
const counts = [words,woven,ranked].map((layout,j)=>expected[j].map((pin,k)=>{
  const size=65536>>k;
  let certain=0;
  for(let start=0;start<65536;start+=size){
    const yes=gap(layout[start])>0;
    let i=start+1;
    while(i<start+size && (gap(layout[i])>0)===yes) i++;
    if(i===start+size) certain+=size;
  }
  if(certain!==pin) throw Error('Pair census disagrees with the recorded result');
  return certain;
}));
function draw(){
  const a=+$('a').value, b=+$('b').value, k=+$('bits').value;
  $('av').textContent=a;
  $('bv').textContent=b;
  $('bvBits').textContent=k;
  const code=rank[256*a+b], size=65536>>k, start=code-code%%size;
  const lo=gap(ranked[start+size-1]), hi=gap(ranked[start]);
  $('address').textContent=code.toString(2).padStart(16,'0').slice(0,k)+'·'.repeat(16-k);
  $('verdict').textContent=lo>0 ? 'Yes.' : hi<=0 ? 'No.' : 'Unknown.';
  $('interval').textContent='Possible gap '+(lo===hi ? lo : lo+' to '+hi)+'.';
  ['raw','interleaved','ranked'].forEach((id,j)=>$(id).textContent=counts[j][k].toLocaleString('en-AU'));
}
$('tie').onclick=()=>{ $('a').value=128; $('b').value=129; $('bits').value=8; draw(); };
$('next').onclick=()=>{ $('bits').value=9; draw(); };
root.addEventListener('input',draw);
draw();""" % json.dumps(counts))


def _mountain(report):
    # Recreate the seeded fixture. Verify it before embedding any cell.
    rng = Random(report["seed"])
    heights = [4 + abs(i // 24 - 12) // 4 + rng.randrange(4) for i in range(576)]
    for y in range(24):
        heights[24*y+11:24*y+13] = [180 + rng.randrange(60) for _ in range(2)]
    heights[24*18+11:24*18+13] = [17, 17]
    heights[24*4+4] = 255
    trial = report["trials"]["intact"]
    digest = sha256(bytes(x for h in heights for x in (1, h))).hexdigest()
    if digest != trial["grid_validity_value_sha256"]:
        raise ValueError("Unexpected terrain fixture")
    costs = trial["estimated_bytes"]
    return dict(
        slug="mountain", question="Can we send the passes first?",
        answer="Two places connect as soon as the lowest pass between them opens. "
               "A small tree can remember that level for each pair of selected places.",
        result="Mixed",
        finding=f"On the intact 24 × 24 grid, a {trial['retained_nodes']}-node tree "
                f"matched flood fill on all {trial['pair_level_checks']:,} checks across "
                f"{len(report['terminals'])} selected places, including self-pairs.",
        why=f"The tree costs an estimated {costs['whole_forest']} bytes against "
            f"{costs['raw_grid']} for the grid. Keeping two local trees with their "
            f"joining edges costs {costs['local_forests_plus_seam']} bytes before reduction.",
        boundary=f"An unknown column left {report['missing_column_unknown_pair_levels']:,} "
                 "checks undecidable. An outside path can also defeat a closed boundary. "
                 "This result covers static connectivity only. It cannot recover a raster "
                 "or predict flooding.",
        maths="For each path take its highest cell, then minimise across paths. "
              "When heights are missing, repeat with 0 and 255 in those cells. "
              "If the answers disagree, both outcomes are possible.",
        transfer="LAB-003 · Compare the cost of sending these passes before the raster "
                 "with a direct table of first connection levels.",
        related=["pair-order", "offset"], evidence=["terrain"],
        play="""
<div class="controls">
<label for="level">Open cells up to level <output id="height" for="level"></output>
<input type="range" min="0" max="255" value="17" id="level"></label>
<label for="column">Column through the pass
<select id="column"><option value="intact">Heights known</option>
<option value="unknown">Heights missing</option>
<option value="barrier">Excluded from the grid</option></select></label>
</div>
<div style="display:flex;align-items:center;gap:1em;flex-wrap:wrap">
<div id="ridge" class="grid" style="display:grid;grid-template-columns:repeat(24,1fr);gap:1px;width:min(100%,312px);aspect-ratio:1" aria-hidden="true"></div>
<div style="flex:1;min-width:min(100%,190px)">
<p aria-live="polite"><strong id="connection"></strong></p>
<p id="pass"></p>
<p class="hint">Two gold points mark the places. Mint cells are reachable from the left point. Move up, down or sideways. A striped column has unknown heights.</p>
<button id="below" type="button">Just below the pass</button>
<button id="restore" type="button">Open the pass</button>
</div></div>""",
        script="""
const heights=%s, [start,end]=%s, levels=%s;
const cells=heights.map(()=> $('ridge').appendChild(document.createElement('span')));
function walk(level,fill){
  const open=i=>(i%%24===11 && fill!==null ? fill : heights[i])<=level;
  const seen=new Set(open(start) ? [start] : []);
  for(const i of seen){
    for(const j of [i-24,i+24,i-1,i+1]){
      if(j>=0 && j<576 && Math.abs(i%%24-j%%24)<=1 && open(j)) seen.add(j);
    }
  }
  return seen;
}
for(const [name,fill] of [['intact',null],['lower',0],['upper',255],['barrier',256]]){
  const h=levels[name];
  if(h===null ? walk(255,fill).has(end) : !walk(h,fill).has(end) || walk(h-1,fill).has(end))
    throw Error('Terrain connection disagrees with the recorded level');
}
function draw(){
  const h=+$('level').value, mode=$('column').value, unknown=mode==='unknown';
  const fill=mode==='intact' ? null : unknown ? 255 : 256;
  const certain=walk(h,fill), possible=unknown ? walk(h,0) : certain;
  $('height').textContent=h;
  $('connection').textContent=certain.has(end) ? 'Connected' : possible.has(end) ? 'Unknown' : 'Separate';
  $('pass').textContent=unknown ? 'First connection could be anywhere from level '+levels.lower+' to '+levels.upper+'.'
    : mode==='barrier' ? 'No crossing can use an excluded column.' : 'The tree predicts connection from level '+levels.intact+'.';
  cells.forEach((cell,i)=>{
    cell.style.background=i===start || i===end ? '#ffd183' :
      unknown && i%%24===11 ? 'repeating-linear-gradient(45deg,#915b21 0 3px,#ffdc9e 3px 6px)' :
      mode==='barrier' && i%%24===11 ? '#000' : certain.has(i) ? '#8be2be' :
      heights[i]<=h ? '#6b999d' : '#365257';
  });
}
$('below').onclick=()=>{ $('column').value='intact'; $('level').value=levels.intact-1; draw(); };
$('restore').onclick=()=>{ $('column').value='intact'; $('level').value=levels.intact; draw(); };
root.addEventListener('input',draw);
draw();""" % (json.dumps(heights), json.dumps(report["example_pair"]),
              json.dumps(report["example_levels"])))


def _offset(report):
    low, high = report["seam_difference_range_with_independent_left_tile_fixed"]
    if (report["admissible_offsets"] != 228 or report["distinct_gradient_fields"] != 1
            or report["distinct_means"] != 228 or (low, high) != (-7, 220)):
        raise ValueError("Unexpected common-offset census")
    return dict(
        slug="offset", question="What survives a missing height offset?",
        answer="Raise an entire tile by one amount and all its internal steps stay "
               "the same. The average height and the number of cells above a threshold can change.",
        result="Mixed",
        finding=f"The {report['admissible_offsets']} possible shifts gave "
                f"{report['distinct_means']} different means but just "
                "one pattern of "
                f"{report['first_differences_per_field']} neighbour differences.",
        why="Subtract adjacent heights and the shared shift cancels. One known absolute "
            "sample pins the missing shift and recovers every height.",
        boundary=f"Hold the tile on the left fixed and the step across the top seam "
                 f"ranges from {low} to {high}. Clipping, wrapping or rounding can "
                 "also change differences inside the tile.",
        maths="At row r and column c, height = 3r + c + s. Both indices run from 0 to 7. "
              "The largest unshifted height is 28, so an unsigned byte permits integer "
              "shifts s from 0 through 227. The mean is 14 + s.",
        transfer="LAB-001 · Test queries on shifted terrain with independent neighbouring "
                 "tiles and masked cells before skipping any reads.",
        related=["mountain", "pair-order"], evidence=["recovery"],
        play="""
<div class="controls">
<label for="shift">Raise the tile by <output id="amount" for="shift"></output>
<input type="range" id="shift" min="0" max="227" value="114"></label>
<label for="neighbour">Left neighbour
<select id="neighbour"><option value="shared">Raise it too</option>
<option value="fixed">Leave it where it was</option></select></label>
</div>
<div style="display:flex;align-items:center;gap:1em;flex-wrap:wrap">
<div id="tile" class="grid" aria-hidden="true" style="width:min(100%,320px);display:grid;grid-template-columns:repeat(8,1fr);gap:2px;text-align:center;font:600 clamp(10px,3vw,14px)/2 monospace"></div>
<div style="flex:1;min-width:min(100%,180px)">
<p>Mint cells have reached 128. Each step right adds 1. Each step down adds 3.</p>
<p class="hint" id="comparison"></p>
<button id="split" type="button">Break the seam</button>
<button id="rejoin" type="button">Share the shift</button></div></div>
<div class="metrics" aria-live="polite">
<div><strong id="mean"></strong><small>Mean height</small></div>
<div><strong id="count"></strong><small>At least 128</small></div>
<div><strong id="seam"></strong><small>Step across seam</small></div>
</div>""",
        script="""
const cells=Array.from({length:64},()=> $('tile').appendChild(document.createElement('span')));
function draw(){
  const shift=+$('shift').value, shared=$('neighbour').value==='shared';
  const values=cells.map((cell,i)=>{
    const value=3*Math.floor(i/8)+i%8+shift;
    cell.textContent=value;
    cell.style.background=value>=128 ? '#8be2be' : '#365257';
    cell.style.color=value>=128 ? '#112f33' : '#fff';
    return value;
  });
  const left=7+(shared ? shift : 0);
  $('amount').textContent=shift;
  $('mean').textContent=values.reduce((a,b)=>a+b)/64;
  $('count').textContent=values.filter(v=>v>=128).length+' / 64';
  $('seam').textContent=values[0]-left;
  $('comparison').textContent='Top row, left to right across the seam. The neighbouring tile ends at '
    +left+' and this tile begins at '+values[0]+'.';
}
$('split').onclick=()=>{ $('neighbour').value='fixed'; $('shift').value=227; draw(); };
$('rejoin').onclick=()=>{ $('neighbour').value='shared'; draw(); };
root.addEventListener('input',draw);
draw();""")
