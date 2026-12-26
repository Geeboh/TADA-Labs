"""Original note, step-through optimiser and exhaustive operation explorer."""
from .render import js, trials


def entries(data):
    return [_original(data["halfbyte"], data["demo"]), _swaps(data["halfbyte"]),
            _invariance(data["invariants"], data["atlas"]), _aliases(data["invariants"])]


def _original(h, demo):
    names = ["raw", "crossing_first", "joint", "optimised"]
    expected = [h["layouts"][k]["decode_hex"] for k in names]
    prefix = h["layouts"]["optimised"]["prefix"]
    if [prefix[k]["certain"][4] for k in ("crossing", "count", "both")] != [240, 192, 176]:
        raise ValueError("demo disagrees with ledger")
    # Leave the owner's original untouched. Check the computed layouts in the library copy.
    hook = "let mask=layouts[3][209];"
    if demo.count(hook) != 1:
        raise ValueError("unknown demonstration revision")
    check = "check(layouts.every((p,i)=>p.map(x=>x.toString(16).padStart(2,'0')).join('')==="+js(expected)+"[i]));"
    return dict(slug="half-byte", question="What survives half a byte?",
                answer="Draw an eight-cell map. Can someone tell if a path crosses it after receiving just four bits?",
                result="Positive", finding="Four bits settle crossing on 240 of the 256 maps.",
                why="Maps that agree on a crossing share the beginning of an address.",
                boundary="The remaining 16 maps need more bits. A correct crossing answer cannot reconstruct a map.",
                maths="A prefix of four bits covers 16 maps. Only 15 whole groups can give a certain answer.",
                transfer="LAB-002 · Test the cost of sending just a validity mask against an early answer.",
                related=["swaps", "pair-order", "purpose"], evidence=["halfbyte", "demo"],
                original=demo.replace(hook, check+"\n"+hook))


def _swaps(h):
    opt = h["optimizer"]
    old, new = (h["layouts"][x] for x in ("joint", "optimised"))
    trace = opt["trace"]
    loss = next(r for r in h["rewrites"] if r["from"] == "joint" and r["to"] == "optimised")
    counts = [r["prefix"]["top_left"]["certain"][4] for r in (old, new)]
    return dict(
        slug="swaps", question="Who loses when a code improves?",
        answer="Move through the search one swap at a time. Each step reduced the total damage from a flipped bit. Watch what happens to an unrelated question.",
        result="Mixed", finding=f"Over {opt['swaps']} swaps the number of changed cells fell from "
        f"{opt['history'][0]:,} to {opt['history'][-1]:,}. Damage rose on {loss['single_flip_cells_by_mask']['worse']} individual maps.",
        why="Each exchange keeps the crossing and cell count at both addresses. It can still change which maps a one-bit error reaches.",
        boundary=f"With four bits, certainty about the top-left cell fell from {counts[0]} maps to {counts[1]}. The search never rewarded that question.",
        maths="For each of 256 addresses, flip each of 8 bits in turn and count the cells that change in the decoded map. Add all 2,048 counts. For the last column, inspect every group of 16 consecutive addresses.",
        transfer="LAB-F01 · Track the observations that get worse alongside each improvement.",
        related=["half-byte", "invariance", "residual"], evidence=["halfbyte"],
        play=f"""
<label>Accepted swaps · <output id="step"></output><input id="swap" type="range" min="0" max="{len(trace)}" value="{len(trace)}"></label>
<div class="metrics" aria-live="polite">
<div><strong id="total"></strong><small>Cells changed</small></div>
<div><strong id="worse"></strong><small>Maps worse than at the start</small></div>
<div><strong id="certain"></strong><small>Top-left answers at four bits</small></div></div>
<p id="exchange"></p><button id="begin">Start over</button><button id="first">Find a local loss</button><button id="end">Last swap</button>""",
        script="const swaps="+js([t[1:3] for t in trace])+", initial="+js(list(bytes.fromhex(old["decode_hex"])))+r""";
const pop=x=>x.toString(2).replaceAll('0','').length;
function damage(p){
 const d=Array(256).fill(0);
 for(let i=0;i<256;i++) for(let b=1;b<256;b*=2)d[p[i]]+=pop(p[i]^p[i^b]);
 return d;
}
const baseline=damage(initial);
function frame(n){
 let p=initial.slice(),certain=0;
 for(const [a,b] of swaps.slice(0,n)) [p[a],p[b]]=[p[b],p[a]];
 for(let i=0;i<256;i+=16)if(p.slice(i,i+16).every(v=>(v>>7)===(p[i]>>7)))certain+=16;
 const d=damage(p);
 return [d.reduce((a,b)=>a+b,0),d.filter((v,i)=>v>baseline[i]).length,certain];
}
function show(n){
 $('swap').value=n;$('step').textContent=n+' of '+swaps.length;
 const [sum,worse,certain]=frame(n);
 $('total').textContent=sum.toLocaleString('en-US');$('worse').textContent=worse;$('certain').textContent=certain;
 $('exchange').textContent=n?'Last exchange · addresses '+swaps[n-1].join(' and '):'Original numbering for both questions.';
}
$('swap').oninput=()=>show(+$('swap').value);
$('begin').onclick=()=>show(0);$('end').onclick=()=>show(swaps.length);
$('first').onclick=()=>show(1+swaps.findIndex((_,i)=>frame(i+1)[1]>0));
show(swaps.length);""")


def _invariance(inv, atlas):
    ids = [p["id"] for p in atlas["programs"] if p["first"] == p["id"]]
    if len(ids) != inv["changes"] or len(inv["by_program"]) != inv["program_count"]:
        raise ValueError("atlas domain mismatch")
    return dict(
        slug="invariance", question="What can an operation ignore?",
        answer="Change a byte before a program sees it. Can we guarantee the same answer for every possible input? Choose what counts as an answer.",
        finding=f"The sweep checked {inv['observation_comparisons']:,} combinations of program, change and question. Each comparison covered all 256 bytes.",
        result="Mixed", why="Two outputs can differ and still share a property. Ask about the entire byte and every non-identity change is visible for these reversible programs.",
        boundary="A changed answer on even one input rules out the shortcut. New domain sizes, compositions or numeric rules need another check.",
        maths="For every x from 0 to 255 compare Q(P(T(x))) with Q(P(x)). P is the selected program, T is the change and Q is the question. Here parity means even or odd.",
        transfer="LAB-F01 · Cross each new operation with input changes. Retain sensitive controls and counterexamples.",
        related=["hidden-cell", "aliases", "offset"], evidence=["invariants","atlas"],
        play=f"""<div class="controls"><label>Program ID · <output id="pid"></output>
<input id="program" type="range" min="0" max="{inv['program_count']-1}" value="0"></label>
<label>Question<select id="ask"><option value="msb">Is the high bit set?</option><option value="parity">Is it odd?</option>
<option value="popcount">How many bits are set?</option><option value="value">What is the whole byte?</option></select></label></div>
<p aria-live="polite" id="survive"></p>
<p class="hint">One square per distinct input change, in atlas order. Pale squares leave the answer unchanged for every byte.</p>
<div class="grid" id="strip" aria-hidden="true" style="grid-template-columns:repeat(25,1fr);margin:14px 0"></div>
<button id="strict">Require the whole byte</button><button id="loose">Ask about the high bit</button>
<details style="margin-top:14px"><summary style="color:#bde9d8">Which changes worked?</summary><p id="ids"></p></details>""",
        script="const matrix="+js([x["preserved_by"] for x in inv["by_program"]])+",ids="+js(ids)+r""";
function show(){
 const n=+$("program").value, yes=matrix[n][$("ask").value];
 $("pid").textContent=n;$("survive").textContent=yes.length+' of '+ids.length+' changes preserve this answer for every input.';
 $("ids").textContent='Atlas IDs · '+yes.join(', ');
 $("strip").replaceChildren(...ids.map(i=>{
  const el=document.createElement('span');el.style.cssText='height:12px;border-radius:2px;background:'+(yes.includes(i)?'#9cead0':'#396162');
  el.title='Transform '+i;return el;
 }));
}
$("program").oninput=$("ask").onchange=show;
$("strict").onclick=()=>{$("ask").value="value";show()};
$("loose").onclick=()=>{$("ask").value="msb";show()};
show();""")


def _aliases(inv):
    aliases = inv["aliases"]
    cases = []
    for r in aliases["rows"]:
        op = "Decoded payload" if r["operation"] == "payload" else "Packet bytes"
        change = "Simplify IDs" if r["change"] == "canonicalise" else "Turn on tracing"
        cases.append(dict(label=f"{change} · {op}", before=f"{aliases['inputs']} originals",
                          after=f"{r['different']} changed", interpretation=f"{op} matched in {r['equal']} cases."))
    changed, = [r["different"] for r in aliases["rows"]
                if r["operation"] == "wire" and r["change"] == "canonicalise"]
    return trials(dict(
        slug="aliases", question="Can simplification erase information?",
        answer="Two programs can give the same answer and leave different records. Switch between the decoded bytes and the packet carrying them.",
        result="Mixed", finding=f"Simplifying IDs changed {changed} of {aliases['inputs']} packets. All decoded payloads survived.",
        why="A packet can preserve which equivalent program the sender chose. Normalising the program ID erases that distinction.",
        boundary="The probe used fifteen copies of byte 3. It cannot establish that every file changes its packet, or that an unmarked repair profile survives.",
        maths="Map each program to the first ID with the same table on all 256 inputs. Compare the packets before and after. Repeat with tracing as a control.",
        transfer="SISYPHUS · Check which recovery information relies on a particular encoding before simplifying records.",
        related=["repair-equations", "old-reader", "invariance"], evidence=["invariants"]), cases)
