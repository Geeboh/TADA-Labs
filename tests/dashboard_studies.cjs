"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const html = fs.readFileSync(path.join(__dirname, "../athena/dashboard.html"), "utf8");
const sections = [...html.matchAll(/\/\* LAB ORDER \*\/([\s\S]*?)\/\* END LAB ORDER \*\//g)];
assert.equal(sections.length, 1, "expected one isolated lab ordering section");
const document = {activeElement: null};
const reorder = vm.runInNewContext(sections[0][1] + "\nreorderLabs", {document}, {timeout: 1000});

const enabled = [
  {lab: "A", busy: 0, queued: 0, mode: "active"},
  {lab: "B", busy: 0, queued: 2, mode: "paused"},
  {lab: "C", busy: 1, queued: 0, mode: "active"},
  {lab: "D", busy: 0, queued: 1, mode: "active"},
  {lab: "E", busy: 4, queued: 8, mode: "paused"},
  {lab: "F", busy: 0, queued: 9, mode: "active", blocked: "held"},
  {lab: "G", busy: 0, queued: 5, mode: "active"},
  {lab: "H", busy: 0, queued: 0, mode: "paused"},
];
const rows = new Map(enabled.map(({lab}) => [lab, {lab, cap: {value: "4"}}]));
const children = [...rows.values()];
let moves = 0;
const container = {
  children,
  contains(element) {
    return children.some(row => row === element || row.cap === element);
  },
  insertBefore(node, anchor) {
    const index = children.indexOf(node);
    assert.ok(index >= 0, "must reuse existing rows");
    assert.notEqual(node, anchor, "cannot move a row before itself");
    children.splice(index, 1);
    const target = anchor == null ? children.length : children.indexOf(anchor);
    assert.ok(target >= 0, "invalid insertion point");
    children.splice(target, 0, node);
    moves++;
  }
};
const unsaved = rows.get("E").cap;
unsaved.value = "17";
function poll(expected, order = enabled) {
  const snapshot = Object.freeze(order.map(lab => Object.freeze({blocked: "", ...lab})));
  reorder(snapshot, container, rows);
  assert.equal(children.map(row => row.lab).join(""), expected);
  for (const row of children) assert.equal(row, rows.get(row.lab));
  assert.equal(rows.get("E").cap, unsaved);
  assert.equal(unsaved.value, "17");
}

poll("CEDGBFAH"); // A paused worker still drains. Queue size cannot break ties.
const first = moves;
poll("CEDGBFAH");
assert.equal(moves, first, "stable polls must leave the DOM alone");

document.activeElement = unsaved;
enabled[0].busy = 1;
enabled[2].busy = 0;
enabled[2].queued = 2;
enabled[3].blocked = "held";
enabled[4].busy = enabled[4].queued = 0;
poll("CEDGBFAH");
assert.equal(moves, first, "wait until the editor loses focus");
document.activeElement = {}; // Focus outside the lab list permits the next update.
poll("ACGBDFEH");
assert.ok(moves > first);

enabled[1].mode = "active";
enabled[5].blocked = "";
enabled[6].busy = 2;
poll("AGBCFDEH");
poll("GAFCBDHE", [...enabled].reverse()); // Stable by supplied order, not prior DOM order.
const last = moves;
poll("GAFCBDHE", [...enabled].reverse());
assert.equal(moves, last);

// Reuse the actual form nodes as work moves in and out of the idle disclosure.
const {groupLabs, labActivity} = vm.runInNewContext(sections[0][1] + "\n({groupLabs,labActivity})",
  {document}, {timeout: 1000});
function group() {
  return {
    children: [],
    contains(item) {return this.children.some(row=>row===item || row.contains(item));},
    append(row) {this.insertBefore(row,null);},
    insertBefore(row,anchor) {
      if (row.host) row.host.children.splice(row.host.children.indexOf(row),1);
      this.children.splice(anchor ? this.children.indexOf(anchor) : this.children.length,0,row);
      row.host=this;
    }
  };
}
const open=group(), idle=group();
const controls=new Map();
const labs=["A","B","C","D","FRA-01"].map(lab=>{
  const form={dataset:{}, cap:{value:"4"}};
  const row={lab, contains:el=>el===form.cap, querySelector:()=>form};
  open.append(row);
  controls.set(lab,row);
  return {lab, mode:"active", queued:0, busy:0};
});
// A live roster must win over outstanding ledger claims in lab controls.
const recorded={lab:"FRA-01",busy:70,cost:70,queued:0,mode:"active"};
const authoritative=labActivity(recorded,{atlas_running:32,atlas_queued:3},false,
  {unknown:false,workers:[{lab:"FRA-01",kind:"trial",cost:2},{lab:"FRA-01",kind:"comparison",cost:1}]});
assert.equal(authoritative.busy,2);
assert.equal(authoritative.cost,2);
assert.equal(authoritative.studyBusy,1);
assert.equal(labActivity(recorded,{},false,{unknown:true,workers:[]}).unknown,true);
const fold=research=>groupLabs(labs.map(l=>labActivity(l,research)),controls,open,idle);
assert.match(html,/<details id="idleLabs" hidden>/);
assert.equal(fold(),5);
assert.equal(open.children.length,0);
labs[0].blocked="Invalid setup";
labs[1].mode="paused";
labs[2].queued=1;
labs[3].busy=1;
assert.equal(fold({atlas_queued:2}),0);
assert.deepEqual(open.children.map(row=>row.lab),["D","C","FRA-01","A","B"]);
const editor=controls.get("D").querySelector("form");
document.activeElement=editor.cap;
labs[3].busy=0;
assert.equal(fold({atlas_running:2}),0);
editor.cap.value="21";
editor.dataset.dirty="1";
document.activeElement=null;
assert.equal(fold({atlas_running:2}),0);
assert.equal(open.children[0].lab,"FRA-01");
assert.equal(controls.get("D").querySelector("form").cap.value,"21");
delete editor.dataset.dirty;
assert.equal(fold(),2);
assert.equal(idle.children[0],controls.get("D"));
assert.equal(labs[4].queued,0,"study counts must not mutate the underlying trial snapshot");

// Exercise the live table, totals and filters with a single director snapshot.
assert.ok(!html.includes("/api/studies"),"dashboard cannot use two unsynchronised polling loops");
const studyCode = html.match(/\/\* STUDY OVERVIEW \*\/([\s\S]*?)\/\* END STUDY OVERVIEW \*\//)[1];
function node(tag, text = "", cls = "") {
  return {tag, textContent: text, className: cls, dataset: {}, children: [],
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    setAttribute(key,value) { this[key] = value; }};
}
const ui = Object.fromEntries([...html.matchAll(/id="(\w+)"/g)].map(m => [m[1],node("div")]));
const view={value:"overview"};
ui.studyFilter.querySelector=()=>view;
ui.studySearch.value="";
const {showStudies,workTotals} = vm.runInNewContext(studyCode + "\n({showStudies,workTotals})", {
  node, $:id=>ui[id], put:(element,text)=>{element.textContent=text;}, clock:{format:()=>"07:40"}
}, {timeout: 1000});
const content=element=>[element.textContent,...element.children.map(content)].join(" ");
const atlas=["BIT-02","RAD-01","NUM-01","CON-02"].map(topic=>({topic,title:topic+" test",state:"queued"}));
const topics=atlas.concat(Array.from({length:16},(_,i)=>({topic:"sample-"+i,atlas:1,state:"done"})),
  [{topic:"range-union",state:"done"}]);
const job={...atlas[0], id:"R-2", programme:"FRA", parent:"R-1", depth:1, params:{width:12},
  question:"Do shorter spans help?",step:2,total:4,cost:1,state:"running",attempts:2};
const snapshot={
  active:true,mode:"running",slots:48,
  labs:[
    {lab:"LAB-001",name:"Numerical terrain",mode:"active",busy:1,cost:2,done:7,queued:3,failed:1,
      running:[{id:"T1",hypothesis:"Repeat the low bit",weight:2}],next:{id:"T2",hypothesis:"Next trial"}},
    {lab:"FRA-01",mode:"paused",busy:0,cost:0,done:1,queued:0,failed:0}
  ],
  recent:[{id:"T0",lab:"LAB-001",outcome:"Retest",finding:"Shorter prefix",finished:100}],
  research:{
    revision:"f".repeat(40),peak:48,supervision:{time:Date.now()/1000,worker_slots:48,worker_count:47},queued:4,running:46,slots:46,done:17,failed:1,followups:5,
    active:Array.from({length:46},(_,i)=>({...job,id:"R-"+(i+2)})),topics,upcoming:[atlas[1]],
    recent:[{...atlas[3],state:"done",metric:"Bs",values:[456,234],started:102,finished:103.5},
      {...atlas[2],state:"failed",values:null,reason:"Mismatch",finished:105}]
  }
};
function roster(s,session="one") {
  const workers=s.labs.flatMap(l=>(l.running||[]).map(j=>({...j,lab:l.lab,cost:j.weight,kind:"trial",stage:"executing"})))
    .concat(s.research.active.map(j=>({...j,lab:j.topic==="DISCOVERY"?"ATHENA-RESEARCH":"FRA-01",kind:"comparison",stage:"executing"})));
  return {version:1,session,workers};
}
snapshot.research.supervision.execution=roster(snapshot);
assert.deepEqual({...workTotals(snapshot)},{running:47,slots:48,done:25,queued:7,failed:2,interrupted:0,unknown:false});
const stale={...snapshot,research:{...snapshot.research,supervision:{time:Date.now()/1000-40,worker_slots:64,worker_count:64}}};
assert.equal(workTotals(stale).unknown,true);
assert.equal(workTotals(stale).slots,0);
const pending={...snapshot,research:{...snapshot.research,running:142,slots:142,supervision:{time:Date.now()/1000,worker_slots:48,worker_count:47,execution:snapshot.research.supervision.execution,awaiting_commit_slots:96}}};
assert.equal(workTotals(pending).slots,48);
assert.equal(workTotals(pending).running,47);
function display(mode,term="",data=snapshot) {
  assert.ok(html.includes('name="view" value="'+mode+'"'));
  view.value=mode;
  ui.studySearch.value=term;
  showStudies(data);
  return content(ui.studyRows);
}
const overview=display("overview");
assert.match(overview,/Repeat the low bit.*2 slots/);
assert.match(overview,/Do shorter spans help.*width=12.*From R-1.*Candidate · run 2 \/ 4.*Attempt 2/);
assert.match(overview,/Next trial.*3 queued in lab.*RAD-01.*FRA-01 paused/);
assert.match(overview,/Mismatch.*456 → 234 bytes.*48.68% lower.*1.5 s.*Shorter prefix/);
assert.match(ui.studyCount.textContent,/8 lab trials.*17 studies.*5 follow-ups/);
assert.match(ui.representationLink.textContent,/16 \/ 20 initial studies/);
assert.match(ui.studyRevision.textContent,/Build ffffffff · Peak 48 slots/);
display("active");
assert.equal(ui.studyRows.children.length,47);
assert.match(display("active","fra-01"),/R-47/);
assert.equal(ui.studyRows.children.length,46);
assert.equal(display("queue","rad-01").includes("Next trial"),false);
assert.match(display("results","num-01"),/Failed.*Mismatch/);
const interrupted={...snapshot,active:false};
assert.equal(workTotals(interrupted).running,0);
assert.equal(workTotals(interrupted).slots,0);
assert.match(display("queue","",interrupted),/Awaiting director recovery/);
assert.match(ui.studyStatus.textContent,/awaiting recovery · 47/);
const timed={...snapshot,research:{...snapshot.research,recent:[
  {state:"done",metric:"elapsed",values:[0.00024,0.00012],topic:"batch"},
  {state:"done",metric:"reader_p95_ms",values:[4,6],topic:"index"}
]}};
assert.match(display("results","",timed),/seconds.*50.00% lower.*4 → 6 ms read latency.*50.00% higher/);
display("topics");
assert.equal(ui.studyRows.children.length,21);
display("topics","unmatched");
assert.equal(ui.studyEmpty.hidden,false);
const empty={active:true,mode:"running",labs:[],research:{}};
display("overview","",empty);
assert.match(ui.studyStatus.textContent,/unavailable.*No work is queued/);
display("overview","",{...empty,research:{revision:"local",hold:"No pin",done:0,followups:0}});
assert.match(ui.studyStatus.textContent,/No pin/);

// Host-scale backlog must not obscure the research activity table.
const crowded={...snapshot,slots:64,meta_review:{queued:65314,running:16,escalated:26,
  examples:Array.from({length:12},(_,i)=>({id:"LAB-001-"+i,reason:"Substantial finding needs independent judgement"})),
  completed_last_5_minutes:112,blocking_reason:"Shared execution pool occupied"},
  research:{...snapshot.research,supervision:{time:Date.now()/1000,idle_with_eligible_seconds:675,
    unexplained_seconds:25,resource_slots:1195,worker_slots:64,worker_count:63,execution:{
      version:1,session:"one",workers:[...snapshot.research.supervision.execution.workers,...Array.from({length:16},(_,i)=>({
        id:"META-REVIEW:"+i,lab:"ATHENA-META",cost:1,kind:"review",stage:"executing",state:"running"
      }))]}}}};
display("queue","",crowded);
assert.match(ui.studyStatus.textContent,/Unexplained dispatch delay.*64 of 64 configured slots/);
assert.doesNotMatch(ui.studyStatus.textContent,/1195|Substantial finding|65,314/);
assert.match(ui.studyReviewSummary.textContent,/65,314 queued.*16 verifying.*26 escalated.*112 receipts/);
assert.ok(ui.studyRows.children.length>0);
display("queue","",{...crowded,active:false});
assert.match(ui.studyReviewSummary.textContent,/16 claims awaiting recovery/);
assert.doesNotMatch(ui.studyReviewSummary.textContent,/16 verifying/);
assert.ok(html.includes('href="/athena#meta" class="more">Trial review and escalations'));
display("overview","",{...crowded,research:{...crowded.research,supervision:{...crowded.research.supervision,unexplained_seconds:0,hold:"Timing comparison"}}});
assert.match(ui.studyStatus.textContent,/Eligible work waiting.*Timing comparison/);
display("overview","",{...crowded,research:{...crowded.research,supervision:{...crowded.research.supervision,time:Date.now()/1000-40}}});
assert.doesNotMatch(ui.studyStatus.textContent,/dispatch delay/);
display("overview","",snapshot);
assert.equal(ui.studyReview.hidden,true);

// A direct Intelligence link must display the register before the first history scan.
const script = fs.readFileSync(path.join(__dirname,"../athena/intelligence.html"),"utf8").split("<script>")[1].split("</script>")[0];
new vm.Script(script);
new vm.Script(html.split("<script>")[1].split("</script>")[0]);
const part = script.slice(script.indexOf("function representationPanel"),script.indexOf("function departmentResearchView"));
const details = {revision:"current",agenda:atlas.map(r=>({...r,atlas:true,status:"Queued"})),studies:[
  {id:"past",topic:"BIT-02",time:103,revision:"old",arms:[{},{},{},{}]},
  {id:"bad",topic:"NUM-01",time:105,revision:"current",arms:[null,null,null,null]}
]};
const panels=[];
const renderDetails = vm.runInNewContext(part+"\nrepresentationView",{
  data:{research_department:{next_phase:details}},num:String,anchor:()=>null,note:x=>x,
  table:(label,cols,rows)=>rows, panel:(title,...content)=>({title,content})});
renderDetails({append:item=>panels.push(item)});
assert.match(panels[0].title,/FRA-01/);
assert.equal(panels[0].content.at(-1).length,4);
assert.equal(panels[0].content.at(-1)[0].at(-1),"Awaiting evidence");
assert.ok(script.includes('anchor("/#studies"'));
assert.doesNotMatch(script,/at least five minutes between comparisons|First unattempted representation study/);
assert.ok(script.includes('["representations","FRA-01",representationView]'));

const uro={topic:"URO-13",title:"Burst recovery",state:"done",metric:"unrecovered",values:[236,47],atlas:1};
const withUro={...snapshot,research:{...snapshot.research,topics:[...topics,uro]}};
assert.match(display("topics","uro",withUro),/236 → 47 failed recoveries/);
assert.match(ui.representationLink.textContent,/16 \/ 20 initial studies · URO 1 \/ 1 pilots/);
display("topics","fra-01",withUro);
assert.equal(ui.studyRows.children.length,20);

const choice={uroStage:"Open"};
const inventory=["URO-111","URO-41","URO-07","URO-32"].map((id,i)=>({
  id,records:[{source:{path:"docs/URO-REGISTER.md"},title:"Test",recorded:[["Open","Pilot","Related","Open"][i],"prior","next"]}]
}));
const showRegister=vm.runInNewContext(part+"\nrepresentationView",{
  data:{research_department:{next_phase:details},institutional:{directions:inventory}},choice,
  select:()=>null,controls:()=>null,num:String,anchor:()=>null,note:x=>x,
  table:(label,cols,rows)=>rows,panel:(title,...content)=>({title,content})});
const withRegister=[];
showRegister({append:item=>withRegister.push(item)});
assert.equal(withRegister[1].content.at(-1).map(row=>row[0]).join(","),"URO-32,URO-111");

// Live graph is directly above the unified activity list and uses the same snapshot.
assert.ok(html.indexOf('id="researchFlow"') < html.indexOf('id="studies"'));
assert.ok(html.includes('showFlow(s);\n  showStudies(s);'));
assert.ok(html.includes('prefers-reduced-motion:reduce'));
const flowCode=html.match(/\/\* RESEARCH FLOW \*\/([\s\S]*?)\/\* END RESEARCH FLOW \*\//)[1];
const {flowModel,showFlow}=vm.runInNewContext(studyCode+"\n"+flowCode+"\n({flowModel,showFlow})",{
  node:(tag,text="",cls="")=>Object.assign(node(tag,text,cls),{style:{}}), $:id=>ui[id],
  put:(element,text)=>{element.textContent=text;}
});
ui.researchFlow.classList={remove:()=>{}};
// The server, which can see the full queue and converging receipts, owns routes.
const route=(from,target,extra={})=>({from,target,running:1,queued:0,held:0,interrupted:0,
  done:0,failed:0,examples:[from+"-00001 → "+target+"-00001"],...extra});
const routes=[route("FRA-01","LAB-001"),route("LAB-001","ATHENA-RESEARCH"),route("FRA-01","ATHENA-RESEARCH")];
const live={...snapshot,flow:{routes},labs:snapshot.labs.map(l=>l.lab==="LAB-001"?{
  ...l,running:[{...l.running[0],parent:"FRA-SOURCE",parent_lab:"FRA-01"}]
}:l),research:{...snapshot.research, lanes:{
  "FRA-01":{queued:3,running:45,done:17,failed:1},
  "ATHENA-RESEARCH":{queued:1,running:1,done:0,failed:0}
},active:[...snapshot.research.active.slice(0,45),{
  id:"D-1",topic:"DISCOVERY",atlas:1,state:"running",step:3,total:4,cost:1,
  sources:[{id:"T0",lab:"LAB-001"},{id:"T0",lab:"LAB-001"},{id:"R-1",topic:"BIT-02"}]
}]}};
live.research.supervision={...live.research.supervision,execution:roster(live),worker_ids:["T1",...live.research.active.map(j=>j.id)]};
const flow=flowModel(live);
const raced={...live,slots:64,labs:live.labs.map(l=>({...l,running:[],busy:0,cost:0})),research:{
  ...live.research,active:[],supervision:{...live.research.supervision,worker_count:8,worker_slots:8,execution:{
    version:1,session:"one",workers:live.research.supervision.execution.workers.slice(1,9)}}}};
assert.equal(workTotals(raced).running,8);
assert.equal(flowModel(raced).rows.reduce((n,l)=>n+l.slots,0),8);
assert.equal(flowModel(raced).rows.reduce((n,l)=>n+l.jobs.length,0),8);
assert.equal(workTotals({...raced,motion:{active:true,session:"new"}}).unknown,true);
assert.equal(workTotals({...raced,snapshot_stale:true}).unknown,true);
assert.equal(workTotals({...raced,observed_at:raced.research.supervision.time+1}).slots,8);
const bad={...raced,research:{...raced.research,supervision:{...raced.research.supervision,worker_slots:9}}};
assert.equal(workTotals(bad).unknown,true);
assert.equal(flowModel(bad).rows.reduce((n,l)=>n+l.slots,0),0);
const waiting={...live,research:{...live.research,supervision:{time:Date.now()/1000,worker_slots:0,worker_count:0,execution:{version:1,session:"one",workers:[]},worker_ids:[],awaiting_commit_ids:["T1",...live.research.active.map(j=>j.id)]}}};
assert.equal(flowModel(waiting).rows.reduce((n,l)=>n+l.slots,0),0);
assert.equal(flowModel(waiting).rows.reduce((n,l)=>n+l.jobs.length,0),0);
assert.equal(flow.rows.reduce((n,l)=>n+l.slots,0),48);
assert.equal(flow.rows.reduce((n,l)=>n+l.running,0),47);
assert.equal(flow.rows.reduce((n,l)=>n+l.queued,0),7);
assert.equal(flow.rows.reduce((n,l)=>n+l.done,0),25);
assert.equal(flow.rows.reduce((n,l)=>n+l.failed,0),2);
assert.equal(flow.rows.find(l=>l.id==="FRA-01").jobs.length,45);
assert.equal(flow.rows.find(l=>l.id==="ATHENA-RESEARCH").jobs[0].topic,"DISCOVERY");
assert.equal(flow.links.length,3);
assert.equal(flow.links.find(e=>e.from==="LAB-001" && e.target==="ATHENA-RESEARCH").running,1);
showFlow(live);
assert.match(ui.flowState.textContent,/48 \/ 48 slots/);
assert.match(content(ui.flowLanes),/45 workers/);
assert.match(content(ui.flowLinks),/FRA-01.*LAB-001.*1 running/);
const prior=ui.flowLanes.children;
showFlow(live);
assert.equal(ui.flowLanes.children,prior,"identical flow snapshot should not rebuild the rows");
const stopped={...live,active:false,flow:{routes:routes.map(r=>({...r,running:0,interrupted:1}))}};
const recovery=flowModel(stopped);
assert.equal(recovery.rows.reduce((n,l)=>n+l.running,0),0);
assert.equal(recovery.rows.reduce((n,l)=>n+l.slots,0),0);
assert.equal(recovery.rows.reduce((n,l)=>n+l.interrupted,0),47);
assert.ok(recovery.links.every(e=>!e.running));
showFlow(stopped);
assert.match(ui.flowState.textContent,/Recovery pending/);
assert.match(content(ui.flowLanes),/recovering/);
assert.ok(!ui.flowLinks.children.some(e=>e.className.includes(" live")));
showFlow({...empty,active:false});
assert.equal(ui.flowLanes.children.length,0);
assert.match(ui.flowHint.textContent,/Study status unavailable/);

// Exercise the actual inlined code and its keyboard-equivalent picker.
const asset=name=>fs.readFileSync(path.join(__dirname,"../athena",name),"utf8");
const cycleCode=asset("flow.js"), transferCode=asset("transfers.js");
new vm.Script(html.split("<script>")[1].split("</script>")[0]
  .replace("/*flow.js*/",cycleCode).replace("/*transfers.js*/",transferCode));
const classes=new Set();
ui.researchFlow.classList={
  remove:key=>classes.delete(key),add:key=>classes.add(key),
  toggle:(key,on)=>on?classes.add(key):classes.delete(key)
};
const history={flow:{complete:true,routes:[route("LAB-001","ATHENA-RESEARCH",{running:0,done:5})]}};
const doc={hidden:false,createElementNS:(ns,tag)=>node(tag),addEventListener:(name,fn)=>{doc[name]=fn;}};
const ctx=vm.createContext({document:doc,archive:history,node:(...a)=>Object.assign(node(...a),{style:{}}),
  $:id=>ui[id],put:(element,text)=>{element.textContent=String(text);}});
const renderer=vm.runInContext([studyCode,flowCode,transferCode,cycleCode,"({researchCycle,showFlow,flowModel})"].join("\n"),ctx);
const all=el=>[el,...el.children.flatMap(all)];
const find=prefix=>all(ui.cycleScene).filter(n=>n["data-pick"]?.startsWith(prefix));
const select=value=>{ui.cyclePick.value=value;ui.cyclePick.onchange();};
const pulses=()=>all(ui.cycleScene).filter(n=>n.class==="packet");
const stream={session:"one",active:true,first:1,last:1,
  events:[{event:"start",lab:"LAB-001",id:"T1",seq:1,time:100}]};
const render=(s=live,motion=stream)=>renderer.showFlow({...s,motion});
render();
assert.equal(find("slot:").length,48);
assert.equal(find("lab:").length,3);
assert.equal(ui.cyclePick.children.filter(o=>o.value.startsWith("worker:")).length,47);
assert.equal(pulses().length,0,"opening the page must not replay recent movement");
const initial=ui.cycleScene.children[0];
render();
assert.equal(initial,ui.cycleScene.children[0],"static polls keep the same diagram");
select("slot:1");
assert.match(ui.cycleInfo.textContent,/T1.*Slots 1, 2/);
select("worker:D-1");
assert.match(ui.cycleInfo.textContent,/DISCOVERY.*ABBA run 3/);
select("slot:3");
const priorWorker=ui.cycleInfo.textContent;
render({...live,research:{...live.research,active:live.research.active.slice().reverse()}});
assert.equal(ui.cycleInfo.textContent,priorWorker,"live slot labels must survive order changes");
render({...live,slots:3});
assert.equal(find("slot:").length,48);
assert.match(ui.cycleNotice.textContent,/Draining/);
render({...live,slots:64});
assert.equal(find("slot:").length,64);
select("slot:64");
assert.match(ui.cycleInfo.textContent,/Available/);
ui.cycleLog.open=true;
const burst={...stream,last:4,first:3,events:["start","done"].map((event,i)=>({
  seq:i+3,event,time:105,lab:"LAB-001",id:"fast"}))};
render(live,burst);
assert.ok(pulses().length>0);
assert.match(content(ui.cycleLogRows),/fast/);
assert.match(ui.cycleNotice.textContent,/1 events? missed/);
assert.equal(find("slot:").length,48,"events never add to occupied capacity");
render(live,burst);
assert.equal(pulses().length,0,"duplicate events must not replay");
render(live,{...burst,session:"two"});
assert.equal(pulses().length,0);
ui.cycleMotion.onclick();
assert.ok(classes.has("still"));
ui.cycleMotion.onclick();
doc.hidden=true;doc.visibilitychange();
assert.ok(classes.has("sleep"));
doc.hidden=false;doc.visibilitychange();
assert.ok(classes.has("sleep"),"wake waits for a fresh snapshot");
render();
assert.ok(!classes.has("sleep"));
doc.activeElement=ui.cyclePick;
const optionsWhileFocused=ui.cyclePick.children;
render({...live,slots:64});
assert.equal(ui.cyclePick.children,optionsWhileFocused,"live refresh must keep native picker intact");
doc.activeElement=null;
const diagramWhileFocused=ui.cycleScene.children[0];
ui.cyclePick.onblur();
assert.notEqual(ui.cyclePick.children,optionsWhileFocused);
assert.equal(ui.cycleScene.children[0],diagramWhileFocused);
renderer.researchCycle.freeze();
assert.match(ui.cycleNotice.textContent,/Connection lost/);
render(stopped);
assert.ok(!all(ui.cycleScene).some(n=>n.class==="current"));
const dense=Array.from({length:14},(_,i)=>route("LAB-001","FIELD-"+i,{running:0,queued:2}));
render({...live,flow:{routes:[...dense,{...routes[1],done:3}]}});
ui.cycleRoutes.onclick();
assert.equal(find("link:").length,15);
assert.equal(ui.flowLinks.children.length,15);
select("link:LAB-001>ATHENA-RESEARCH");
assert.match(ui.cycleInfo.textContent,/1 running.*5 done/,"historical counts overlap live previews");
select("lab:LAB-001");
assert.match(ui.cycleInfo.textContent,/34 links/);
history.flow={complete:false,routes:[]};
render({...empty,slots:1,active:false});
assert.match(content(ui.cycleScene),/No cross-lab/);
assert.match(ui.cycleNotice.textContent,/partial/);
ui.cycleMain.onclick();
assert.equal(find("slot:").length,1);
