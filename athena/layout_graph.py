"""Two measured costs per layout. Never interpolate an untested frame size."""
from html import escape
from itertools import combinations
import json

from . import fieldwork, science

LABELS = {"ACCESS": "Read one row", "STORAGE": "Storage", "REWRITE": "Update one byte",
          "DELIVERY": "Send with one retry"}
FIXTURES = {"LAB-001": "Terrain", "FRA-01": "Rotating bytes", "LAB-003": "Two bands"}


def example(lab, rows):
    """Use the same within-input reversal in the headline and the initial pins."""
    a, b = fieldwork.PAIRS[lab]
    pairs = ((x, y) for x, y in combinations(rows, 2) if x["fixture"] == y["fixture"])
    selected = min(pairs, key=lambda p: (p[0][a]-p[1][a]) * (p[0][b]-p[1][b]))
    return sorted(selected, key=lambda row: row[a])


def panel(record):
    lab, rows = record["lab"], record["result"]["measurements"]
    y, x = fieldwork.PAIRS[lab]
    points, table, filters = [], [], []
    for i, fixture in enumerate(science.LABS):
        filters.append(f'<button class="series s{i}" data-series="{i}" aria-pressed="true">'
                       f'<i></i>{fixture} <span>{FIXTURES[fixture]}</span></button>')
    for row in rows:
        i = science.LABS.index(row["fixture"])
        n, u, v = row["rows"], row[x], row[y]
        if any(type(value) is not int or value <= 0 for value in (n, u, v)):
            raise ValueError("expected measured rows and byte counts")
        label = f'{row["fixture"]} · {n} row' + ("s" if n != 1 else "")
        points.append(dict(s=i, n=n, x=u, y=v, label=label))
        table.append(f'<tr><td><button class="pick s{i}" data-index="{len(points)-1}">'
                     f'<i></i>{label}</button></td><td>{u:,} B</td><td>{v:,} B</td></tr>')
    data = dict(points=points, pins=[rows.index(r) for r in example(lab, rows)],
                x=LABELS[x], y=LABELS[y])
    return f"""<section class="play layout" aria-label="Compare frame layouts"
data-graph="{escape(json.dumps(data, separators=(',', ':')))}">
<div class="row"><h2>Which layout costs less?</h2><button class="lg-restore">Reset</button></div>
<p>Each point shows the number of rows per frame. Lower left costs less on both measures.</p>
<div class="series-bar">{''.join(filters)}<label><input class="lg-connect" type="checkbox" checked> Link layouts</label></div>
<div class="chart" role="group" aria-label="Measured layouts in bytes">
<div class="y-title">{LABELS[y]} (bytes) ↑</div>
<div class="lg-plot"><svg aria-hidden="true"></svg><div class="lg-dots"></div></div>
<div class="x-title">{LABELS[x]} (bytes) →</div>
<div class="lg-tip" hidden></div></div>
<div class="hint">Hover or tap for values. Select two points to compare. Solid lines join layouts for one input. Dotted lines point to crowded measurements.</div>
<div class="lg-comparison" aria-live="polite"></div>
<details><summary>All measured values</summary><table>
<thead><tr><th>Rows per frame</th><th>{LABELS[x]}</th><th>{LABELS[y]}</th></tr></thead>
<tbody>{''.join(table)}</tbody></table></details></section>"""


CSS = """
.layout{--mint:#8ff0ca;--yellow:#ffd48a;--blue:#b4ccff}
.layout h2{margin:0;font-size:clamp(23px,3vw,32px)}
.layout p{margin:6px 0 14px;font-size:15px}
.layout button{margin:0}
.layout .s0{--tone:var(--mint)}
.layout .s1{--tone:var(--yellow)}
.layout .s2{--tone:var(--blue)}
.layout .series-bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.layout .series-bar label{display:flex;gap:6px;align-items:center;cursor:pointer;padding:7px 0;margin-left:auto}
.layout input{width:17px;height:17px;margin:0}
.layout i{display:inline-block;width:12px;height:12px;background:var(--tone);border-radius:50%;margin-right:9px}
.layout .s1 i{border-radius:1px;transform:rotate(45deg)}
.layout .s2 i{border-radius:1px}
.layout button.series{border:1px dashed #92aaa6;color:#c1d9d1;padding:8px 12px;background:transparent}
.layout .series[aria-pressed=false] i{background:none;border:1px solid var(--tone)}
.layout .series[aria-pressed=true],.layout .series:hover{background:#204e4f;border:1px solid var(--tone);color:white}
.layout .series span{font-weight:400}
.layout .chart{position:relative;margin:20px 0 8px;font:13px/1.35 system-ui}
.layout .y-title,.layout .x-title{font-weight:600;font-size:14px}
.layout .x-title{text-align:center;margin-top:26px}
.layout .lg-plot{position:relative;height:clamp(238px,29vw,310px);margin:16px 21px 0 43px}
.layout svg{width:100%;height:100%;overflow:visible;display:block}
.layout svg text{fill:#c1d9d1;font:12px var(--mono)}
.layout .dot{position:absolute;transform:translate(-50%,-50%);background:none;border:0;border-radius:50%;padding:0;width:30px;height:30px;min-height:0;display:grid;place-items:center;color:var(--tone)}
.layout .dot i{margin:0;box-shadow:0 0 0 2px #123b3c;width:13px;height:13px}
.layout .dot b{position:absolute;font:700 13px var(--mono);text-shadow:0 0 3px #123b3c,0 0 4px #123b3c;white-space:nowrap}
.layout .dot[aria-pressed=true]:before,.layout .dot:hover:before{content:"";position:absolute;inset:2px;border:2px solid currentColor;border-radius:50%}
.layout .dot:hover,.layout .dot:focus{z-index:2}
.layout .lg-tip{position:absolute;z-index:3;border-radius:7px;background:#fffdf5;color:var(--ink);padding:10px 13px;pointer-events:none;box-shadow:0 3px 14px #001f2370;line-height:1.55}
.layout .lg-tip b{display:block}
.layout .lg-comparison{border-top:1px solid #497070;margin:14px 0;padding-top:8px;min-height:99px}
.layout table{border-collapse:collapse;width:100%;font-size:14px;table-layout:fixed}
.layout th,.layout td{padding:3px 0;border:0;text-align:right;color:inherit;overflow-wrap:anywhere}
.layout th{color:#c1d9d1;font-size:13px;font-weight:500}
.layout th:first-child,.layout td:first-child{text-align:left;width:42%}
.layout .delta{font-weight:700;color:#fff;line-height:1.7}
.layout .gain{color:var(--mint)}
.layout .loss{color:var(--yellow)}
.layout details{border-color:#497070;padding-bottom:0}
.layout summary{color:var(--mint)}
.layout .pick{border:0;text-align:left;padding:7px 5px;font-size:inherit}
.layout .pick i{box-shadow:0 0 0 1px #123b3c}
@media(max-width:850px){.layout .series span{display:none}}
@media(max-width:590px){
.layout{padding:15px 12px}
.layout button,.layout label,.layout table,.layout .delta{font-size:12px}
.layout .series-bar{gap:5px}
.layout button.series{padding:9px 7px}
.layout .series-bar label{margin:0}
.layout i{width:9px;height:9px;margin-right:5px}
.layout .lg-plot{margin-left:35px;margin-right:16px;height:260px}
.layout .dot b,.layout svg text{font-size:11px}
.layout th{font-size:11px}
.layout .row{gap:5px}
.layout .lg-restore{padding:7px 9px}
}
"""

SCRIPT = """
for (const panel of document.querySelectorAll('.layout[data-graph]')) {
const $=sel=>panel.querySelector(sel), graph=JSON.parse(panel.dataset.graph);
const plot=$('.lg-plot'), svg=$('.lg-plot svg'), dots=$('.lg-dots'), tip=$('.lg-tip'), chart=$('.chart');
const series=[...panel.querySelectorAll('.series')], picks=[...panel.querySelectorAll('.pick')];
const {points}=graph, fmt=n=>n.toLocaleString('en-US'), enabled=i=>series[i].getAttribute('aria-pressed')==='true';
let pins=graph.pins.slice(), guides=[];
function line(x1,y1,x2,y2,color,width=1){
  const node=document.createElementNS(svg.namespaceURI,'line');
  for(const [key,value] of Object.entries({x1,y1,x2,y2,stroke:color,'stroke-width':width}))node.setAttribute(key,value);
  svg.append(node);
  return node;
}
function ticks(axis,count){
  const max=Math.max(...points.map(p=>p[axis])), size=max/count;
  const power=10**Math.floor(Math.log10(size));
  const step=Math.ceil(size/power*2)*power/2;
  return Array.from({length:count+1},(_,i)=>i*step);
}
function hide(){
  tip.hidden=true;
  guides.forEach(l=>l.remove());
  guides=[];
}
function show(p){
  hide();
  guides=[line(p.u,p.v,p.u,plot.clientHeight,'#d6f0e5'),line(0,p.v,p.u,p.v,'#d6f0e5')];
  guides.forEach(l=>l.setAttribute('stroke-dasharray','3 4'));
  tip.innerHTML='<b>'+p.label+' per frame</b>'+graph.x+' · '+fmt(p.x)+' B<br>'+graph.y+' · '+fmt(p.y)+' B';
  tip.hidden=false;
  tip.style.left=Math.max(0,Math.min(plot.offsetLeft+p.cx-tip.offsetWidth/2,chart.clientWidth-tip.offsetWidth))+'px';
  const y=plot.offsetTop+p.cy;
  tip.style.top=(y>tip.offsetHeight+20 ? y-tip.offsetHeight-19 : y+19)+'px';
}
function delta(n){
  return '<td class="'+(n<0?'gain':n>0?'loss':'')+'">'+(n>0?'+':n<0?'−':'')+fmt(Math.abs(n))+' B</td>';
}
function compare(){
  const [a,b]=pins.map(i=>points[i]);
  for(const item of [...dots.children,...picks])item.setAttribute('aria-pressed',String(pins.includes(+item.dataset.index)));
  let content='<table><thead><tr><th>Rows per frame</th><th>'+graph.x+'</th><th>'+graph.y+'</th></tr></thead><tbody>';
  pins.forEach((i,j)=>{
    const p=points[i];
    content+='<tr class="s'+p.s+'"><td><i></i>'+(j?'B':'A')+' · '+p.label+'</td><td>'+fmt(p.x)+' B</td><td>'+fmt(p.y)+' B</td></tr>';
  });
  const match=b && a.s===b.s;
  if(match)content+='<tr class="delta"><td>Change from A to B</td>'+delta(b.x-a.x)+delta(b.y-a.y)+'</tr>';
  content+='</tbody></table>';
  if(!b)content+='<p>Select '+(a?'a second point.':'two points to compare.')+'</p>';
  else if(!match)content+='<p>Different inputs. Choose two points of the same colour to isolate the effect of frame size.</p>';
  $('.lg-comparison').innerHTML=content;
}
function choose(i){
  pins=pins.includes(i)?pins.filter(j=>j!==i):pins.length===2?[i]:[...pins,i];
  compare();
}
function draw(){
  hide();
  svg.replaceChildren();
  dots.replaceChildren();
  const w=plot.clientWidth,h=plot.clientHeight,visible=points.filter(p=>enabled(p.s));
  if(!w || !h)return;
  const xt=ticks('x',w<440?3:6),yt=ticks('y',5);
  const X=x=>x*w/xt.at(-1),Y=y=>h-y*h/yt.at(-1);
  function grid(v,vertical){
    const x=vertical?X(v):0,y=vertical?h:Y(v);
    line(x,y,vertical?x:w,vertical?0:y,v?'#305858':'#84a6a0');
    const t=document.createElementNS(svg.namespaceURI,'text');
    t.setAttribute('x',vertical?x:-7);
    t.setAttribute('y',vertical?h+17:y+4);
    t.setAttribute('text-anchor',vertical?'middle':'end');
    t.textContent=fmt(v);
    svg.append(t);
  }
  xt.forEach(v=>grid(v,true));
  yt.forEach(v=>grid(v,false));
  for(const p of visible){p.u=X(p.x);p.v=Y(p.y)}
  if($('.lg-connect').checked)series.forEach((button,s)=>{
    const group=visible.filter(p=>p.s===s).sort((a,b)=>a.n-b.n);
    const color=getComputedStyle(button).getPropertyValue('--tone');
    group.slice(1).forEach((p,i)=>line(group[i].u,group[i].v,p.u,p.v,color,1.6).setAttribute('opacity','.68'));
  });
  // Spread overlapping touch targets. Anchor their leaders and guides at the measured positions.
  const occupied=[];
  for(const p of visible){
    let x=p.u,y=p.v;
    function free(a,b){return occupied.every(([u,v])=>Math.hypot(u-a,v-b)>=32)}
    if(!free(x,y)){
      const candidates=[];
      for(let r=16;r<=128;r+=8)for(let i=0;i<16;i++){
        const a=x+r*Math.cos(i*Math.PI/8),b=y+r*Math.sin(i*Math.PI/8);
        if(a>=6 && a<=w-6 && b>=6 && b<=h-6 && free(a,b)
          && visible.every(q=>q===p || Math.hypot(q.u-a,q.v-b)>=18))candidates.push([a,b]);
      }
      if(candidates.length){
        [x,y]=candidates[0];
        line(p.u,p.v,x,y,getComputedStyle(series[p.s]).getPropertyValue('--tone')).setAttribute('stroke-dasharray','2 2');
        line(p.u-1,p.v,p.u+1,p.v,'#fff',4);
      }
    }
    p.cx=x;p.cy=y;
    occupied.push([x,y]);
  }
  for(const p of visible){
    const i=points.indexOf(p),dot=document.createElement('button');
    dot.className='dot s'+p.s;
    dot.dataset.index=i;
    dot.style.left=p.cx+'px';
    dot.style.top=p.cy+'px';
    dot.setAttribute('aria-label',p.label+' per frame. '+graph.x+' '+p.x+' bytes. '+graph.y+' '+p.y+' bytes.');
    dot.innerHTML='<i></i><b>'+p.n+'</b>';
    const offsets=[[0,-23],[0,23],[25,0],[-25,0],[21,-19],[-21,-19],[21,19],[-21,19]];
    const [dx,dy]=offsets.find(([a,b])=>p.cx+a>=0 && p.cx+a<=w && p.cy+b>=0 && p.cy+b<=h
      && occupied.every(([x,y])=>Math.abs(p.cx+a-x)>=21 || Math.abs(p.cy+b-y)>=17)) || offsets[0];
    occupied.push([p.cx+dx,p.cy+dy]);
    dot.lastChild.style.transform='translate('+dx+'px,'+dy+'px)';
    dot.onmouseenter=dot.onfocus=()=>show(p);
    dot.onmouseleave=dot.onblur=hide;
    dot.onclick=()=>{choose(i);show(p)};
    dot.onkeydown=e=>{if(e.key==='Escape')hide()};
    dots.append(dot);
  }
  compare();
}
series.forEach((button,s)=>button.onclick=()=>{
  if(enabled(s) && series.filter((_,i)=>enabled(i)).length===1){
    series.forEach(b=>b.setAttribute('aria-pressed','true'));
    draw();return;
  }
  button.setAttribute('aria-pressed',String(!enabled(s)));
  pins=pins.filter(i=>enabled(points[i].s));
  draw();
});
picks.forEach((button,i)=>button.onclick=()=>{
  series[points[i].s].setAttribute('aria-pressed','true');
  choose(i);
  draw();
});
$('.lg-connect').onchange=draw;
$('.lg-restore').onclick=()=>{
  pins=graph.pins.slice();
  series.forEach(item=>item.setAttribute('aria-pressed','true'));
  $('.lg-connect').checked=true;
  draw();
};
new ResizeObserver(draw).observe(plot);
draw();
}
"""
