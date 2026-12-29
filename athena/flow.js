/* Inline SVG, with no external resources or separate polling loop. */
const researchCycle = (() => {
  const root=$("researchFlow"), board=$("cycle"), pick=$("cyclePick"), host=$("cycleScene");
  const cyan="#65eaff", gold="#ffb778", mint="#70f3cc", pink="#ff9391", dim="#a3c1da", ink="#e7faff";
  const mono={"font-family":"ui-monospace,Consolas,monospace"};
  const caps={"letter-spacing":"1.5px"};
  const num=n=>n==null?"—":n.toLocaleString();
  const count=(n,name)=>num(n)+" "+name+(n===1?"":"s");
  const pad=n=>String(n).padStart(2,"0");
  const short=n=>n>=100000?Intl.NumberFormat("en",{notation:"compact",maximumFractionDigits:1}).format(n):num(n);
  const add=(parent,tag,attrs={})=>{
    const el=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for (const [k,v] of Object.entries(attrs)) el.setAttribute(k,v);
    if (parent) parent.append(el);
    return el;
  };
  const group=(p,attrs)=>add(p,"g",attrs);
  const box=(p,x,y,width,height,fill,stroke="none",rx=6,a={})=>add(p,"rect",{x,y,width,height,fill,stroke,rx,...a});
  const dot=(p,cx,cy,r,fill,a={})=>add(p,"circle",{cx,cy,r,fill,...a});
  const line=(p,d,stroke,w=1,a={})=>add(p,"path",{d,fill:"none",stroke,"stroke-width":w,...a});
  function txt(p,x,y,text,size=14,fill=ink,weight=500,anchor="start",a={}) {
    add(p,"text",{x,y,fill,"font-size":size,"font-weight":weight,"text-anchor":anchor,...a}).textContent=text;
  }
  function wire(p,d,color,width,live=false) {
    if (live) {
      line(p,d,color,width+16,{opacity:.045});
      line(p,d,color,width+7,{opacity:.14});
    }
    line(p,d,color,width,{opacity:live?.85:.63});
    if (live) line(p,d,"#ecffff",Math.min(3,width+1),{pathLength:100,"stroke-linecap":"round",
      "stroke-dasharray":"2 48",class:"current"});
  }
  function packet(p,d,color) {
    line(p,d,color,5,{class:"packet",pathLength:100,"stroke-linecap":"round","stroke-dasharray":"4 110"});
  }
  function spark(p,x,y,color,r=3) {
    dot(p,x,y,7*r,color===gold?"url(#cycleAmber)":"url(#cycleGlow)");
    if (r>3) line(p,"M"+(x-8)+" "+y+"h16M"+x+" "+(y-8)+"v16",color,.9,{opacity:.8});
    dot(p,x,y,r,color);
    dot(p,x,y,r*.58,"#ffffff");
  }
  function backdrop(svg,h) {
    const defs=add(svg,"defs");
    for (const [id,stops] of [
      ["cycleSky",["#133958","#0b223b","#061225"]],
      ["cycleGlow",[cyan,cyan,cyan]],
      ["cycleAmber",[gold,gold,gold]],
      ["cycleCore",["#1c7891","#134866","#0e2844"]]
    ]) {
      const grad=add(defs,"radialGradient",{id});
      stops.forEach((c,i)=>add(grad,"stop",{offset:i/2,"stop-color":c,
        "stop-opacity":id==="cycleGlow" || id==="cycleAmber"?[.8,.17,0][i]:1}));
    }
    const panelFill=add(defs,"linearGradient",{id:"cyclePanel",x2:0,y2:1});
    for (const [offset,color] of [[0,"#143654"],[.5,"#0b2138"],[1,"#0a1b32"]]) {
      add(panelFill,"stop",{offset,"stop-color":color});
    }
    const pattern=add(defs,"pattern",{id:"cycleGrid",patternUnits:"userSpaceOnUse",width:24,height:24});
    dot(pattern,1,1,.9,"#629cbc",{opacity:.32});
    box(svg,0,0,1160,h,"url(#cycleSky)","none",0);
    box(svg,0,0,1160,h,"url(#cycleGrid)","none",0);
    box(svg,10,10,1140,h-20,"none","#274866",11);
    for (const x of [0,1160]) for (const y of [0,h]) {
      const g=group(svg,{transform:"translate("+x+" "+y+") scale("+(x?-1:1)+" "+(y?-1:1)+")"});
      line(g,"M16 95V24L24 16H200L210 26H276","#4982a2");
      line(g,"M16 50V24L24 16H58",cyan,2);
      dot(g,277,26,2,cyan);
    }
  }

  // Claims are observable, CPU identities are not. Preserve virtual positions
  // across polls, including multi-slot trials and reductions of the slot limit.
  function allocate(rows,capacity,previous=[]) {
    const workers=rows.flatMap(l=>l.jobs.map(job=>({lab:l.id,job,slots:[],number:0})));
    const cells=Array(Math.max(capacity,workers.reduce((n,w)=>n+w.job.cost,0))).fill(null);
    const keys=new Map(workers.map(w=>[w.job.id,w]));
    const numbers=new Set();
    previous.forEach((old,i)=>{
      const w=old && keys.get(old.job.id);
      if (!w) return;
      w.number=old.number;
      numbers.add(w.number);
      if (i<cells.length && w.slots.length<w.job.cost) {
        cells[i]=w;
        w.slots.push(i+1);
      }
    });
    let next=1;
    for (const w of workers) {
      while (numbers.has(next)) next++;
      if (!w.number) w.number=next++;
      while (w.slots.length<w.job.cost) {
        const i=cells.indexOf(null);
        cells[i]=w;
        w.slots.push(i+1);
      }
    }
    return {cells,workers};
  }
  function describe(w) {
    const j=w.job;
    return [w.lab,j.id,j.topic,j.question || j.hypothesis || j.title,
      j.stage==="receipt intake"?"Validating / securing receipt":j.kind==="review"?"Independent verification":j.total===4?(j.step?"ABBA run "+j.step+" of 4":"Starting ABBA"):"Trial running",
      "Slots "+w.slots.join(", "),j.parent && "From "+j.parent].filter(Boolean).join(" · ");
  }
  let view="main", selected="", entries=new Map(), previous=[], state, signature="";
  let canCompare=false, cursor=null, missed=0, fresh=[], sleeping=document.hidden, paused=false;
  function hit(parent,key,label,details,attrs={}) {
    const g=group(parent,{"data-pick":key,class:key===selected?"picked":"",...attrs});
    add(g,"title").textContent=label+" · "+details;
    entries.set(key,{label,details});
    return g;
  }
  function inspect() {
    const entry=entries.get(selected);
    if (document.activeElement!==pick) pick.value=entry?selected:"";
    put($("cycleInfo"),entry?entry.details:view==="main"?
      "Select a lab or slot to trace its workers. W identifies a worker. Slot numbers show capacity, not CPU cores.":
      "Select a sender, recipient or path to trace the evidence. Counts refer to source and target pairs.");
  }
  function choose(key) {
    selected=selected===key?"":key;
    if (state) {
      draw();
      signature="";
    }
  }
  host.onclick=e=>{
    const target=e.target.closest("[data-pick]");
    if (target) choose(target.getAttribute("data-pick"));
  };
  pick.onchange=()=>{
    const key=pick.value;
    selected=entries.has(key)?key:"";
    if (state) draw();
  };
  pick.onblur=()=>{ if (state) syncPicker(); };
  for (const [key,id] of [["main","cycleMain"],["routes","cycleRoutes"]]) {
    $(id).onclick=()=>{
      pick.blur?.();
      view=key;
      $("cycleMain").setAttribute("aria-pressed",view==="main");
      $("cycleRoutes").setAttribute("aria-pressed",view==="routes");
      $("cycleViewport").scrollLeft=0;
      choose("");
    };
  }
  $("cycleFit").onclick=()=>{
    const fit=board.classList.toggle("fit");
    $("cycleFit").setAttribute("aria-pressed",fit);
    put($("cycleFit"),fit?"Actual size":"Fit");
  };
  $("cycleMotion").onclick=()=>{
    paused=!paused;
    root.classList.toggle("still",paused);
    $("cycleMotion").setAttribute("aria-pressed",paused);
    put($("cycleMotion"),paused?"Resume motion":"Pause motion");
  };
  $("cycleExpand").onclick=()=>{
    const open=board.classList.toggle("expanded");
    for (const section of document.querySelectorAll("main > :not(#researchFlow), #researchFlow > :not(#cycle)")) {
      section.inert=open;
    }
    $("cycleExpand").setAttribute("aria-pressed",open);
    put($("cycleExpand"),open?"Restore":"Expand");
    if (!open) board.scrollIntoView({block:"nearest"});
  };
  board.onkeydown=e=>{
    if (e.key==="Escape" && board.classList.contains("expanded")) $("cycleExpand").click();
  };
  document.addEventListener("visibilitychange",()=>{
    sleeping=document.hidden;
    root.classList.add("sleep");
    signature="";
    canCompare=false;
    cursor=null;
  });

  function panel(svg,x,y,w,h,title,stat,color) {
    const g=group(svg);
    box(g,x-2,y-2,w+4,h+4,"#0b2138",color,11,{"stroke-opacity":.18,"stroke-width":5});
    box(g,x,y,w,h,"url(#cyclePanel)",color,9,{"stroke-opacity":.7});
    box(g,x+2,y+2,w-4,34,"#12324c","none",7);
    line(g,"M"+x+" "+(y+37)+"h"+w,"#326585");
    line(g,"M"+(x+18)+" "+y+"h79",color,2);
    spark(g,x+97,y,color,2);
    line(g,"M"+(x+w-53)+" "+(y-5)+"h27l5 -5h26","#578cad",1);
    txt(g,x+15,y+24,title,15,ink,650,"start",caps);
    txt(g,x+w-14,y+24,stat,14,color,600,"end",mono);
    return g;
  }
  function drawCycle(svg,end) {
    const {s,rows,totals:t,workers,cells,director}=state;
    const y=72, cy=Math.round((end+y)/2);
    const chosen=selected.startsWith("worker:")?workers.find(w=>w.job.id===selected.slice(7)):
      selected.startsWith("slot:")?cells[Number(selected.slice(5))-1]:null;
    const focus=chosen?.lab || (selected.startsWith("lab:")?selected.slice(4):"");
    const activeLab=lab=>!focus || lab===focus;
    const tone=w=>w.job.stage==="receipt intake"?gold:w.job.kind==="review"?mint:w.job.total===4?cyan:gold;
    const events=fresh.filter(e=>!focus || focus===e.lab);
    const seen=(...types)=>events.some(e=>types.includes(e.event));
    const route=(p,d,c,live,pulse)=>{
      wire(p,d,live?c:"#416380",live?2.1:1,live);
      if (pulse) packet(p,d,c);
    };
    txt(svg,580,44,director.toUpperCase(),16,t.interrupted?gold:ink,650,"middle",caps);
    for (const x of [327,833]) {
      const dir=x===327?1:-1;
      line(svg,"M"+x+" 43h"+dir*68,cyan,1.2);
      spark(svg,x+dir*68,43,cyan,2.3);
    }
    // Distinct, aligned ports keep the lab and capacity panels legible at 64 slots.
    const left=panel(svg,34,y,336,end-y,"LABS & PROGRAMMES",rows.length+" lanes",cyan);
    const right=panel(svg,790,y,336,end-y,"EXECUTION",t.unknown?"Unconfirmed":count(t.running,"worker"),gold);
    const rowH=Math.min(29,(end-y-72)/Math.max(rows.length,1));
    const top=y+63+(end-y-72-rowH*rows.length)/2;
    const traces=group(svg);
    // Fine circuit traces are static. Only telemetry may illuminate moving paths.
    for (const flip of [1,-1]) {
      const g=group(traces,{transform:flip===1?"translate(0 0)":"translate(1160 0) scale(-1 1)"});
      for (const top of [true,false]) {
        const side=group(g,{transform:"translate(374 "+(top?y:end)+") scale(1 "+(top?1:-1)+")"});
        for (let i=0;i<4;i++) {
          const a=4+i*7;
          line(side,"M"+a+" 0l15 15v"+(33+i*6)+"l13 13h"+(28-i*7),i===2?gold:"#4a92ae",1,{opacity:.6});
          dot(side,60,61+i*6,1.6,i===2?gold:cyan);
        }
        spark(side,60,73,gold,2);
      }
    }
    const pin=(index,total,spread)=>cy+(index-(total-1)/2)*Math.min(10,spread/Math.max(1,total-1));
    function trace(side,origin,target,color,live,flash) {
      const p=group(traces,{transform:side==="left"?"":"translate(1160 0) scale(-1 1)"});
      const path="M370 "+origin+" C447 "+origin+" 415 "+target+" 482 "+target+" H507";
      const reverse="M507 "+target+" H482 C415 "+target+" 447 "+origin+" 370 "+origin;
      route(p,side==="left"?path:reverse,color,live,flash);
      dot(p,370,origin,3,live?color:"#507996");
      if (live || flash) spark(p,370,origin,color,3.3);
    }
    txt(left,50,y+55,"Programme",13,dim);
    for (const [x,label] of [[235,"Queue"],[295,"Jobs"],[352,"Slots"]]) txt(left,x,y+55,label,13,dim,500,"end");
    rows.forEach((l,i)=>{
      const level=top+(i+.5)*rowH;
      const busy=l.running>0, hold=l.hold || l.interrupted;
      const tint=busy?cyan:hold?pink:l.queued?gold:dim;
      const details=[l.name,l.hold || s.labs.find(a=>a.lab===l.id)?.mode,num(l.queued)+" queued",
        t.unknown?"Worker occupancy unknown":count(l.running,"worker"),t.unknown?"Slot occupancy unknown":l.slots+" slots",num(l.done)+" done",num(l.failed)+" failed",
        l.interrupted && l.interrupted+" awaiting recovery"].filter(Boolean).join(" · ");
      const g=hit(left,"lab:"+l.id,l.id,details,{opacity:activeLab(l.id)?1:.45});
      box(g,42,level-rowH/2+1,320,rowH-2,busy?"#103953":i%2?"#102a42":"#0b2138",
        focus===l.id?tint:"none",4,{class:"surface"});
      dot(g,54,level,3.6,busy||hold||l.queued?tint:"none",{stroke:tint});
      txt(g,65,level+5,l.id,Math.min(14,204/l.id.length),busy?ink:dim,600,"start",mono);
      for (const [x,n] of [[235,l.queued],[295,l.running],[352,l.slots]]) {
        txt(g,x,level+5,t.unknown&&x!==235?"—":short(n),14,n?(x===235?gold:cyan):dim,n?700:400,"end",mono);
      }
      trace("left",level,pin(i,rows.length,106),cyan,busy&&activeLab(l.id),
        events.some(e=>e.lab===l.id && e.event==="start"));
    });

    // Each capacity cell carries its own slot number, worker and comparison phase.
    for (const w of workers) entries.set("worker:"+w.job.id,{label:"W"+pad(w.number)+" · "+w.job.id,details:describe(w)});
    const cols=8, bands=Math.max(1,Math.ceil(cells.length/cols));
    const pitch=Math.min(47,(end-y-100)/bands);
    const gridY=y+47+(end-y-100-bands*pitch)/2;
    for (let i=0;i<bands;i++) {
      const group=cells.slice(i*cols,(i+1)*cols).filter(w=>w && activeLab(w.lab) && (!chosen || w===chosen));
      trace("right",gridY+(i+.5)*pitch,pin(i,bands,92),group.length?tone(group[0]):cyan,
        !!group.length,group.some(w=>events.some(e=>w.job.id===e.id)));
    }
    cells.forEach((w,i)=>{
      const x=802+((cols-Math.min(cols,cells.length))/2+i%cols)*39.6, y0=gridY+Math.floor(i/cols)*pitch;
      const overflow=i>=s.slots, c=w?tone(w):dim;
      const detail=w?"W"+pad(w.number)+" · "+describe(w):t.unknown?"Occupancy unknown":"Available capacity";
      const light=w && (chosen?w===chosen:focus===w.lab);
      const g=hit(right,"slot:"+(i+1),"Slot "+pad(i+1),detail+(overflow?" · Draining above limit":""),
        {opacity:!focus || light?1:.39});
      box(g,x,y0,35,pitch-5,w?(c===cyan?"#10405a":c===mint?"#22554b":"#4a3430"):t.unknown?"#29303d":"#0b1a2e",
          overflow?pink:light?"#fff":w?c:"#33516c",4,{class:"surface","stroke-width":light?2:1});
      txt(g,x+17.5,y0+12,pad(i+1),11,overflow?pink:dim,500,"middle",mono);
      txt(g,x+17.5,y0+pitch-12,w?"W"+pad(w.number):t.unknown?"?":"·",13,c,700,"middle",mono);
      if (w?.job.total===4) for (let k=0;k<4;k++) {
        box(g,x+3+k*7.5,y0+pitch-8,6,2.5,k<w.job.step?cyan:"#32617a","none",1);
      }
    });
    for (const [x,c,label] of [[803,cyan,"ABBA"],[871,gold,"Trial/intake"],[973,mint,"Review"],[1049,dim,"Free"]]) {
      dot(right,x,end-31,4,label==="Free"?"none":c,{stroke:c});
      txt(right,x+11,end-26,label,14,c,550);
    }
    txt(right,1117,end-26,t.unknown?"—":Math.max(0,s.slots-t.slots),13,ink,600,"end",mono);
    drawCore(svg,cy,y,end,seen);
    drawFeedback(svg,end,seen);
  }

  function drawCore(svg,cy,y,end,seen) {
    const {s,totals:t,workers}=state;
    const g=group(svg,{transform:"translate(580 "+cy+")"});
    const running=!!t.running;
    dot(g,0,0,161,"url(#cycleGlow)",{opacity:running?.7:.27});
    // Routed pins on all four sides of the director chip.
    for (const angle of [0,90,180,270]) {
      const side=group(g,{transform:"rotate("+angle+")"});
      for (let i=-5;i<=5;i++) {
        const x=i*10, dx=i*4;
        box(side,x-2,-78,4,10,"#89d7ea","none",1);
        if (angle===90 || angle===270) continue;
        const d="M"+x+" -79v-13l"+dx+" -"+Math.abs(dx)+"v-11";
        line(side,d,i%3?cyan:gold,1.3,{opacity:.68});
        dot(side,x+dx,-103-Math.abs(dx),2,i%3?cyan:gold);
      }
    }
    const chip=hit(g,"core","Director",[state.director,num(t.queued)+" queued",count(t.running,"worker"),
      t.slots>s.slots?"Draining above configured limit":"",s.research?.hold].filter(Boolean).join(" · "));
    box(chip,-73,-73,146,146,"#0b273e",cyan,20,{opacity:.22,"stroke-width":8});
    box(chip,-69,-69,138,138,"url(#cycleCore)",cyan,16,{class:"surface","stroke-width":2});
    box(chip,-61,-61,122,122,"none","#76d6ed",10);
    box(chip,-56,-56,112,112,"none","#5a93b7",7,{"stroke-dasharray":"2 3"});
    txt(chip,0,-26,"ATHENA",16,ink,700,"middle",caps);
    txt(chip,0,10,t.unknown?"— / "+s.slots:t.slots+" / "+s.slots,26,t.slots>s.slots?pink:ink,700,"middle");
    txt(chip,0,34,"SLOTS",13,cyan,600,"middle",caps);
    for (const x of [-69,69]) {
      spark(chip,x,0,running?cyan:dim,3.5);
      for (const offset of [-56,56]) spark(chip,x,offset,cyan,2.2);
    }

    const queue=hit(svg,"queue","Queue",num(t.queued)+" waiting · "+t.interrupted+" interrupted · "+
      (s.research?.hold || "See lab totals for holds"));
    box(queue,464,y,232,67,"#0c243c","#498bac",9,{class:"surface"});
    txt(queue,580,y+23,"ALL QUEUED",13,dim,650,"middle",caps);
    txt(queue,580,y+52,short(t.queued),24,gold,650,"middle");
    const path="M580 "+(y+67)+"V"+(cy-79);
    wire(svg,path,cyan,2);
    if (seen("start")) packet(svg,path,cyan);
    spark(svg,580,y+67,cyan);
    const phases=[1,2,3,4].map(k=>workers.filter(w=>w.job.total===4 && w.job.stage!=="receipt intake" && w.job.step===k).length);
    const waiting=workers.filter(w=>w.job.total===4 && !w.job.step).length;
    const phase=hit(svg,"phase","ABBA comparisons","Four ordered comparison runs · "+waiting+" starting · "+
      phases.map((n,i)=>"Run "+(i+1)+" — "+n).join(" · "));
    const d="M580 "+(cy+79)+"V"+(end-68);
    wire(svg,d,cyan,2,!!(phases.some(Boolean) || waiting));
    if (seen("step")) packet(svg,d,gold);
    box(phase,458,end-68,244,68,"#0c243c","#498bac",9,{class:"surface"});
    txt(phase,580,end-47,"ABBA EXECUTING",12,dim,650,"middle",caps);
    phases.forEach((n,i)=>{
      const x=474+i*56;
      txt(phase,x,end-19,"ABBA"[i],14,n?cyan:dim,600);
      txt(phase,x+40,end-18,t.unknown?"—":n,17,ink,650,"end",mono);
      if (i<3) line(phase,"M"+(x+48)+" "+(end-32)+"v19","#37607d");
    });
  }

  function drawFeedback(svg,end,seen) {
    const {s,totals:t,links,history:h}=state;
    const e=executionView(s), sample=e.fresh?e.sample:{}, rates=sample.execution?.rates;
    const rate=k=>sample.receipt_pipeline!==false && (k!=="derived" || sample.deferred_derivation!==false) && Number.isFinite(rates?.per_minute?.[k])?num(rates.per_minute[k])+"/min":"—/min";
    const timed=Number.isFinite(rates?.window_seconds) ? " · "+Math.round(rates.window_seconds)+"s observed" : "";
    const r=s.research||{}, d=r.discovery||{}, review=s.meta_review||{}, inbox=sample.native_inbox;
    const tune=sample.tuning||{}, last=tune.last||{}, site=s.publication, learn=h?.learning;
    const active=links.reduce((n,l)=>n+(l.observed||0),0), y=end+43;
    const age=k=>Number.isFinite(sample[k])?Math.round(sample[k])+"s oldest":"Age unavailable";
    const unavailable=e.unknown?"Execution sample unavailable":!s.active?"Director inactive":"Not observed";
    const f=(k,v)=>Number.isFinite(v)?num(v)+" "+k:"— "+k;
    const native=inbox?"Direct PostgreSQL":s.backend==="postgresql"?"PostgreSQL / journal":"Journal / SQLite";
    const writers=Object.entries(sample.projection_lanes||{}).filter(([k,v])=>!k.startsWith("analysis")&&v.active).length;
    const stages=[
      ["intake","Receipt intake",inbox?f("in native inbox",inbox.pending):e.fresh?f("in intake",e.workers.filter(w=>w.stage==="receipt intake").length):"—",
       rate("durable")+" research handoffs",native+" · "+(inbox?f("fallbacks (run)",inbox.fallback)+" · "+f("failed",inbox.failed)+" · "+inbox.stage:unavailable)+" · "+rate("verification_durable")+" review receipts"+timed,inbox?.retrying?gold:cyan],
      ["projection","Result projection",f("receipts",sample.projection_receipts),rate("projected")+" research receipt acks",
       age("oldest_commit_wait_seconds")+" · "+(e.fresh?writers+" native writers active":unavailable)+" · includes replay acknowledgements"+timed,sample.projection_receipts>0?gold:cyan],
      ["derivation","Scientific derivation",f("awaiting",sample.analysis_receipts),rate("derived")+" deferred completed",
       age("oldest_analysis_wait_seconds")+" · "+(e.fresh?Object.entries(sample.projection_lanes||{}).filter(([k,v])=>k.startsWith("analysis")&&v.active).length+" active derivation writers":unavailable)+" · Deferred derivations, separate from review or historical learning"+timed,sample.analysis_receipts>0?gold:mint],
      ["review","Trial verification",f("queued",review.queued),f("escalated",review.escalated),
       f("technically verified",review.verified)+" · "+rate("review_projected")+" review receipt acks · "+(review.blocking_reason||"")+" · Escalations require judgement; verification is not acceptance",gold],
      ["results","Recorded results",f("trials",t.done-(r.done||0)),f("studies (build)",r.done),
       f("failed trials",t.failed-(r.failed||0))+" · "+f("failed studies (build)",r.failed)+" · "+f("accepted trials",s.accepted)+" · "+f("rejected trials",s.rejected),cyan],
      ["frontier","Discovery leads",f("leads",d.leads),f("follow-ups (build)",r.followups),
       f("generated questions",d.generated)+" · "+d.status+" · Leads are not validated discoveries",mint],
      ["reuse","Lab transfers",f("routes",links.length),e.unknown?"Live links unconfirmed":f("observed links",active),
       "Distinct source/target lanes; history "+(h?.flow?.complete?"complete for retained index":"partial")+" · Open Lab transfers",cyan],
      ["publication","Publication",site?.enabled?(s.motion?.services?.publishing?"Publishing":"Enabled"):site?"Disabled":"Unknown",
       site?.published?"Published "+new Date(site.published*1000).toISOString().slice(0,10):"No publication recorded",
       site?.status||"Publication unavailable",mint]
    ];
    txt(svg,34,y-10,"EVIDENCE PIPELINE",12,dim,650,"start",caps);
    txt(svg,1124,y-10,e.fresh?rate("offered")+" research results offered"+timed:unavailable,12,dim,500,"end");
    for (const [i,[key,title,value,note,detail,c]] of stages.entries()) {
      const x=34+(i%4)*284, yy=y+Math.floor(i/4)*123;
      if (i>=1 && i<=2) {
        const from=x-44, level=yy+50;
        wire(svg,"M"+from+" "+level+"H"+(x-5),c,2);
        line(svg,"M"+(x-12)+" "+(level-5)+"l6 5 -6 5",c,2);
        if (seen("done") && e.fresh) packet(svg,"M"+from+" "+level+"H"+(x-5),c);
      }
      const g=hit(svg,key,title,[value,note,detail].join(" · "));
      box(g,x,yy,240,100,"#0b223b","#376580",9,{class:"surface"});
      line(g,"M"+(x+14)+" "+yy+"h48",c,2);
      spark(g,x+17,yy+23,c,2.8);
      txt(g,x+29,yy+28,title.toUpperCase(),12,c,650,"start",caps);
      txt(g,x+15,yy+58,value,20,ink,650);
      txt(g,x+15,yy+82,note,13,dim);
    }
    const sy=y+246, supervisor=hit(svg,"supervisor","Adaptive supervisor",
      [tune.cause, sample.hold, f("outstanding claim slots",sample.durable_claim_slots),
       f("combined safety bound",sample.backlog_capacity), f("primary claim slots",sample.primary_claim_slots),
       f("primary pacing limit",sample.primary_claim_limit),f("durable admission headroom",sample.durable_admission_headroom),
       f("seconds eligible work waiting",sample.idle_with_eligible_seconds),
       Number.isFinite(last.io_full_avg10_pct)?"Last slowdown: "+last.io_full_avg10_pct+"% full I/O pressure":"",
       Number.isFinite(last.at)?"Measured "+new Date(last.at*1000).toISOString():""].filter(Boolean).join(" · "));
    box(supervisor,34,sy,1092,69,"#102b40","#376580",8,{class:"surface"});
    const tint=t.unknown?dim:tune.level?gold:mint;
    txt(supervisor,50,sy+24,"ATHENA-META · "+(e.fresh?(tune.cause||"Observing"):unavailable).toUpperCase(),15,tint,650);
    txt(supervisor,50,sy+47,e.fresh?
      (sample.hold||"No admission hold reported").slice(0,110):"No current claim about resource headroom",13,dim);
    txt(supervisor,1110,sy+24,e.fresh?"Outstanding "+num(sample.durable_claim_slots)+" / "+num(sample.split_budget?sample.backlog_capacity:(tune.limit??sample.backlog_capacity)):"—",14,ink,650,"end",mono);
    txt(supervisor,1110,sy+47,e.fresh?"Eligible wait "+num(Math.round(sample.idle_with_eligible_seconds||0))+"s · "+(sample.split_budget?"Primary "+num(sample.primary_claim_slots)+"/"+num(sample.primary_claim_limit):num(tune.study_lanes)+" study writer limit"):"",13,dim,500,"end");
    const ly=sy+84, l=hit(svg,"learning","Scientific learning",
      [learn?.boundary,learn?.source,learn?.last_step&&"Last scan "+new Date(learn.last_step.at*1000).toISOString(),
       learn?.complete?"Last completed rolling census":"Partial or unavailable census"].filter(Boolean).join(" · "));
    box(l,34,ly,1092,65,"#0b223b","#376580",8,{class:"surface"});
    txt(l,50,ly+24,"SCIENTIFIC LEARNING · 12 DEPARTMENTS",14,mint,650,"start",caps);
    txt(l,50,ly+47,learn?.last_step?num(learn.counts?.trial_digest_checked)+" digest-checked trials · "+num(learn.counts?.study_replayed)+" replayed studies · "+num(learn.forecast?.n)+" settled forecasts":"Awaiting first learning observation",13,dim);
    txt(l,1110,ly+35,learn?.last_step?num(learn.cycles)+" completed passes":"—",15,ink,650,"end");
    const services=[["Engineering",s.services?.engineer],["Qualification",s.services?.qualifier],["Deep dive",s.services?.deep_diver],["Updates",s.services?.child],
      ["Extraction",s.motion?.services?.extraction],["Provisioning",s.motion?.services?.provisioning],
      ["Documentation",s.motion?.services?.editorial],["Improvement",s.motion?.services?.improvement]];
    const baseline=ly+95;
    services.forEach(([label,value],i)=>{
      const x=48+i%4*274, yy=baseline+Math.floor(i/4)*22;
      const status=value==null?"Unknown":value?"Active":"Idle";
      const g=hit(svg,"service:"+i,label,status+" · Managed service outside slot accounting");
      dot(g,x,yy-4,3.5,value?mint:"#42627e");
      txt(g,x+10,yy,label+" · "+status,13,value?mint:dim,550);
    });
  }

  function draw() {
    const {rows,links}=state;
    const end=Math.max(478,rows.length*24+146);
    const height=view==="main"?end+520:Math.max(540,rows.length*32+148);
    entries=new Map();
    const svg=add(null,"svg",{viewBox:"0 0 1160 "+height,role:"img","aria-label":
      view==="main"?state.director+". "+rows.length+" programmes, "+(state.totals.unknown?"Worker occupancy unknown":state.totals.running+" workers."):"Directed lab transfers"});
    backdrop(svg,height);
    if (view==="main") drawCycle(svg,end);
    else drawTransfers({svg,height,add,group,hit,txt,box,dot,line,wire},rows,links,selected);
    if (!entries.has(selected)) selected="";
    host.replaceChildren(svg);
    showActiveLinks(links);
    syncPicker();
  }
  function syncPicker() {
    const options=JSON.stringify([...entries].map(([k,e])=>[k,e.label]));
    if (document.activeElement!==pick && options!==pick.dataset.options) {
      pick.dataset.options=options;
      const option=(value,label)=>Object.assign(node("option",label),{value});
      pick.replaceChildren(option("","Inspect diagram…"),...[...entries].map(([k,e])=>option(k,e.label)));
    }
    inspect();
  }

  // Surface actual running handoffs without requiring a switch to the full network.
  function showActiveLinks(links) {
    const el=$("cycleHot");
    const active=links.filter(l=>l.observed);
    el.hidden=view!=="main" || !active.length;
    const key=JSON.stringify(active.map(l=>[l.from,l.target,l.observed]));
    if (el.hidden || el.dataset.key===key) return;
    el.dataset.key=key;
    el.replaceChildren(node("span","Observed recipients"),...active.map(l=>{
      const button=node("button");
      button.append(node("span",l.from),node("span","→","flow-arrow"),node("span",l.target),
        node("strong","×"+l.observed));
      button.onclick=()=>{
        $("cycleRoutes").click();
        choose("link:"+l.from+">"+l.target);
        pick.focus({preventScroll:true});
      };
      return button;
    }));
  }

  function showLog() {
    const log=$("cycleLog"), target=$("cycleLogRows"), m=state.s.motion;
    if (!log.open || !m?.events.length) return target.replaceChildren();
    const items=m.events.slice().reverse().map(e=>{
      const label=e.event==="step"?"ABBA "+e.step+"/4":e.event;
      return node("div",[new Date(e.time*1000).toISOString().slice(11,23),label,e.lab,e.id,e.topic,
        e.parent && "from "+e.parent,e.slots && e.slots+" slots"].filter(Boolean).join(" · "));
    });
    target.replaceChildren(...items);
  }
  $("cycleLog").ontoggle=()=>{ if (state) showLog(); };
  function update(s,model,totals,director,history) {
    const m=s.motion;
    root.classList.toggle("sleep",sleeping);
    const resume=m?.session && cursor?.session===m.session && m.last>=cursor.last;
    if (resume) missed+=Math.max(0,m.first-cursor.last-1);
    else missed=0;
    fresh=resume && !sleeping && !paused && s.active && !totals.unknown && m.active ? m.events.filter(e=>e.seq>cursor.last) : [];
    cursor=m?{session:m.session,last:m.last}:null;
    const rows=model.rows.slice();
    const ids=new Set(rows.map(l=>l.id));
    for (const link of model.links) for (const id of [link.from,link.target]) {
      if (ids.has(id)) continue;
      rows.push({id,jobs:[],running:0,slots:0,queued:0,done:0,failed:0,name:"Historical endpoint"});
      ids.add(id);
    }
    const pool=allocate(rows,s.slots,previous);
    previous=pool.cells;
    const compare=state && !sleeping && !paused && canCompare;
    const reviewed=compare && (s.accepted>state.s.accepted || s.rejected>state.s.rejected);
    const discovered=compare && s.research?.discovery?.generated>state.s.research?.discovery?.generated;
    state={s,rows,links:model.links,totals,director,history,reviewed,discovered,...pool};
    canCompare=true;

    const messages=[];
    if (totals.slots>s.slots) messages.push("Draining above the new slot limit.");
    if (totals.unknown) messages.push("Worker roster unavailable: empty-looking cells are unconfirmed.");
    if (!s.research?.revision) messages.push("Study status unavailable.");
    else if (s.research.hold) messages.push(s.research.hold);
    if (!history?.flow?.complete) messages.push("Transfer history is partial.");
    else if ($("historyNotice").textContent) messages.push("Transfer history may be stale.");
    if (missed) messages.push(count(missed,"event")+" missed in this session.");
    put($("cycleNotice"),messages.join(" · "));
    const e=executionView(s);
    put($("opsSample"),e.fresh?"Worker roster observed "+Math.max(0,Math.round(e.age))+"s ago · queue counts from ledger"+(!s.motion?.active?" · persisted observation":"") :totals.unknown?"Worker roster unavailable / stale":"Director inactive");
    const learn=history?.learning;
    const learningKey=JSON.stringify([learn,$("historyNotice").textContent]);
    if ($("opsLearning").dataset.key!==learningKey) {
      $("opsLearning").dataset.key=learningKey;
      put($("opsLearningStatus"),learn?.last_step?
        (learn.complete?"Last completed rolling census":"Partial first census")+" · last scan "+new Date(learn.last_step.at*1000).toISOString()+" · "+(learn.source||"")+" "+num(learn.progress?.cursor)+" / "+num(learn.progress?.upper)+($("historyNotice").textContent?" · History may be stale":""):
        (learn?.error||"Awaiting first learning scan"));
      const departments=learn?.last_step?learn.departments||[]:[];
      $("opsDepartments").replaceChildren(...departments.map(([name,value,definition])=>{
        const el=node("div","","ops-dept");
        el.append(node("strong",name),node("b",num(value)),node("small",definition));
        return el;
      }));
      const f=learn?.forecast;
      put($("opsForecast"),learn?.last_step&&f?"Forecasts: "+num(f.n)+" settled · "+num(f.pending)+" pending · Brier "+num(f.brier)+" vs chance "+num(f.baseline)+" · "+(f.qualified?"Advisory qualification met":"Not qualified"):"Forecast qualification unavailable");
    }
    put($("cycleLogHeading"),m?.events.length?"Director events · "+m.events.length+" in the last 6 s · UTC":
      m?.active?"Director events · No events in the last 6 s":"Snapshot only · No local director event stream");
    showLog();
    // Avoid rebuilding hit targets and restarting animations on unchanged snapshots.
    const next=JSON.stringify(view==="routes"?[view,rows.map(l=>[l.id,l.name]),state.links]:[view,rows,state.links,director,s.slots,totals,s.research?.supervision,s.meta_review,s.research?.discovery,s.research?.hold,
      s.research?.followups,s.research?.done,s.research?.failed,s.publication,s.pending,s.accepted,s.rejected,
      s.services,s.motion?.services,history?.methods?.admitted,history?.reflection?.open,history?.improvement?.active,history?.learning]);
    const pulse=view==="main" && (fresh.length || reviewed || discovered);
    if (next!==signature || pulse) {
      draw();
      signature=pulse?"":next;
    }
    fresh=[];
    state.reviewed=state.discovered=false;
  }
  function freeze(message="Connection lost · Last snapshot, motion stopped") {
    root.classList.add("sleep");
    canCompare=false;
    cursor=null;
    fresh=[];
    signature="";
    put($("cycleNotice"),message);
    put($("opsSample"),message);
  }
  return {update,freeze};
})();
