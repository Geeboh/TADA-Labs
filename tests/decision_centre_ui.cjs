"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const html=fs.readFileSync(path.join(__dirname,"../athena/intelligence.html"),"utf8");
const start=html.indexOf("const diveDrafts=");
const end=html.indexOf("function representationPanel",start);
assert.ok(start>0&&end>start);
const calls=[],confirmations=[];
const node=(tag,...children)=>({tag,children,style:{},append(...a){this.children.push(...a)},add(o){this.children.push(o)},replaceChildren(...a){this.children=a},setAttribute(){}});
const el=(tag,cls,...children)=>node(tag,...children);
const data={research_department:{deep_dives:{active:[],archive:[]}}};
const context={assert,data,console,Date,JSON,Object,Number,Set,Math,
  el,row:(...a)=>node("row",...a),note:s=>node("note",s),metrics:x=>node("metrics",x),bars:x=>node("bars",x),
  table:(...a)=>node("table",...a),empty:s=>node("empty",s),controls:(...a)=>node("controls",...a),
  panel:(...a)=>node("panel",...a),trial:s=>s,stamp:()=>"",num:String,duration:String,finite:Number.isFinite,
  choice:{},Option:class {},draw:()=>{},update:()=>{},window:{confirm(s){confirmations.push(s);return true}},
  fetch:async(url,options)=>{const request=JSON.parse(options.body);calls.push(request);
    const source=data.research_department.deep_dives.active.find(r=>r.id===request.id);
    if(request.revision!==source.revision)return {ok:false,json:async()=>({error:"stale revision"})};
    return {ok:true,json:async()=>({opportunity:{...source,status:"Approved",revision:source.revision+1}})};
  },
};
const script=html.slice(start,end)+`
(async()=>{
  const settings={model:"test/luna",max_model:"test/luna",cost:.35,seconds:300};
  const one={id:"one",status:"Proposed",revision:1,settings,defaults:settings,mode:"auto",
    scope:{lab:"LAB-001",question:"One"},assessment:{eligible:true,snapshot:Date.now()/1000},briefing:{plain_english:["EXPLAIN BEFORE APPROVAL"]}};
  const two={...one,id:"two",revision:3,scope:{...one.scope,question:"Two"}};
  data.research_department.deep_dives.active=[one,two];
  assert.equal(diveEligible(one),true);
  assert.equal(diveEligible({...one,assessment:{eligible:false,snapshot:Date.now()/1000}}),false);
  const card=diveCard(one,{models:["test/luna"]});
  function flatten(n){return !n||typeof n!=="object"?[n]:Array.isArray(n)?n.flatMap(flatten):[n,...(n.children||[]).flatMap(flatten)]}
  const all=flatten(card);
  assert.ok(all.indexOf("EXPLAIN BEFORE APPROVAL")<all.indexOf("Approve deep dive"));
  const mark=all.find(n=>n?.type==="checkbox");
  mark.checked=true;mark.onchange();
  assert.equal(Object.keys(diveSelected).length,1);
  const number=all.find(n=>n?.type==="number"&&n.id.endsWith("-cost"));
  number.value=".5";number.oninput();
  assert.equal(Object.keys(diveSelected).length,0,"editing settings invalidates prior bulk review");
  mark.checked=true;mark.onchange();
  assert.equal(diveSelected.one.draft.settings.cost,.5);
  await diveBulk("approve",[diveSelected.one,{item:{...two,revision:2},draft:diveDraft(two),reason:""}]);
  assert.equal(data.research_department.deep_dives.active.find(r=>r.id==="one").status,"Approved");
  assert.equal(data.research_department.deep_dives.active.find(r=>r.id==="two").status,"Proposed");
  assert.match(diveBatchMessage,/1 of 2 decisions saved/);
})()`;
vm.runInNewContext(script,context,{timeout:1000}).then(()=>{
  assert.equal(calls.length,2);assert.equal(calls[0].settings.cost,.5);
  assert.match(confirmations[0],/Combined spend thresholds/);
  console.log("Decision Centre UI behavior passed");
}).catch(e=>{console.error(e);process.exitCode=1});
