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
    revision:"f".repeat(40),peak:48,queued:4,running:46,slots:46,done:17,failed:1,followups:5,
    active:Array.from({length:46},(_,i)=>({...job,id:"R-"+(i+2)})),topics,upcoming:[atlas[1]],
    recent:[{...atlas[3],state:"done",metric:"Bs",values:[456,234],started:102,finished:103.5},
      {...atlas[2],state:"failed",values:null,reason:"Mismatch",finished:105}]
  }
};
assert.deepEqual({...workTotals(snapshot)},{running:47,slots:48,done:25,queued:7,failed:2,interrupted:0});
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
