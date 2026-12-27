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

// Drive the actual dashboard renderer with a synthetic release and cost data.
const studyCode = html.match(/\/\* STUDY OVERVIEW \*\/([\s\S]*?)\/\* END STUDY OVERVIEW \*\//)[1];
function node(tag, text = "", cls = "") {
  return {tag, textContent: text, className: cls, dataset: {}, children: [],
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = items; },
    setAttribute(key,value) { this[key] = value; }};
}
const ui = Object.fromEntries([...html.matchAll(/id="(study\w+)"/g)].map(m => [m[1],node("div")]));
const render = vm.runInNewContext(studyCode + "\nshowStudies", {node, $:id=>ui[id],
  put:(element,text)=>{element.textContent=text;}, clock:{format:()=>"07:40"}}, {timeout: 1000});
const studies = {
  revision:"f".repeat(40), next_topic:"data-batch-recovery", next_title:"Batch replay",
  wait_seconds:180, hold:"Director paused", latest:{}, progress:{},
  atlas:["BIT-02","RAD-01","NUM-01","CON-02"].map(topic=>({topic,title:topic+" test",status:"Queued"}))
};
render(studies);
assert.equal(ui.studyGroups.children.length,4);
assert.equal(ui.studyRows.children.length,4);
assert.match(ui.studyLead.textContent,/BIT-02/);
assert.match(ui.studySchedule.textContent,/data-batch-recovery.*3m 0s/);
assert.equal(ui.studyStatus.textContent,"Director paused");
assert.equal(ui.studyRevision.textContent,"Build ffffffff");
studies.hold = "";
studies.progress = {topic:"BIT-02",step:2,total:4,time:101};
render(studies);
assert.match(ui.studySchedule.textContent,/BIT-02.*2 of 4/);
assert.doesNotMatch(ui.studySchedule.textContent,/data-batch/);
Object.assign(studies.atlas[0],{status:"Lower",latest:103,metric:"Bs",values:[456,234]});
Object.assign(studies.atlas[2],{status:"Incomplete or inconsistent",latest:105,reason:"Mismatch"});
studies.progress = {};
studies.latest = {topic:"NUM-01",time:105};
render(studies);
assert.match(ui.studyLead.textContent,/RAD-01/);
assert.match(ui.studyCount.textContent,/1 \/ 4 complete.*1 incomplete/);
assert.match(ui.studyRows.children[0].children[2].textContent,/456 → 234 bytes/);
assert.equal(ui.studyRows.children[2].children[3].textContent,"Mismatch");
assert.equal(ui.studyGroups.children[0].children[1].value,1);
assert.throws(()=>render({...studies,unavailable:true}),/unavailable/);

// A direct Intelligence link must display the register before the first history scan.
const script = fs.readFileSync(path.join(__dirname,"../athena/intelligence.html"),"utf8").split("<script>")[1].split("</script>")[0];
new vm.Script(script);
new vm.Script(html.split("<script>")[1].split("</script>")[0]);
const part = script.slice(script.indexOf("function representationPanel"),script.indexOf("function departmentResearchView"));
const details = {revision:"current",agenda:studies.atlas.map(r=>({...r,atlas:true})),studies:[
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
assert.ok(script.includes('["representations","FRA-01",representationView]'));

studies.atlas.push({topic:"URO-13",title:"Burst recovery",status:"Lower",metric:"unrecovered",values:[236,47]});
render(studies);
assert.equal(ui.studyGroups.children.length,5);
assert.equal(ui.studyGroups.children[4].children[1].value,1);
assert.match(ui.studyRows.children[4].children[2].textContent,/236 → 47 failed recoveries/);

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
