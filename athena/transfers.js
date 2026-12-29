/* Directed evidence links. Ports follow the opposite column's registry order
   to avoid crossings inside each lab's fan. Keep idle labs in both columns. */
function drawTransfers(scene,rows,links,selected) {
  const {svg,height,group,hit,txt,box,dot,line,wire}=scene;
  const cyan="#6ff4ff", amber="#ffc281", rose="#ff9d9e", blue="#76a6d5", dim="#a2bcd0";
  const states=["running","queued","held","interrupted","done","failed"];
  const tint=e=>e.running?cyan:e.queued?amber:e.held||e.interrupted?rose:blue;
  const sum=(edges,key)=>edges.reduce((n,e)=>n+(e[key]||0),0);
  const quantity=(n,noun)=>n.toLocaleString()+" "+noun+(n===1?"":"s");
  const describe=e=>states.filter(k=>e[k]).map(k=>e[k].toLocaleString()+" "+(k==="running"?"running claims":k)).join(" · ");
  const mono={"font-family":"monospace"};
  const labs=new Map(rows.map((r,i)=>[r.id,{...r,y:height/2+6+(i-(rows.length-1)/2)*32,
    inputs:[],outputs:[]}]));
  const edges=links.map(e=>{
    const key="link:"+e.from+">"+e.target;
    const count=states.reduce((n,k)=>n+(e[k]||0),0);
    const focus=key===selected || selected==="lab:"+e.from || selected==="target:"+e.target;
    const route={...e,key,focus,count,weight:Math.log2(1+count)};
    labs.get(e.from).outputs.push(route);
    labs.get(e.target).inputs.push(route);
    return route;
  });
  const tracing=edges.some(e=>e.focus);

  // One logarithmic scale for both columns. Reserve a hairline per link
  // even where a high-volume source has many low-volume destinations.
  let scale=3;
  for (const lab of labs.values()) {
    for (const ports of [lab.inputs,lab.outputs]) {
      if (ports.length) scale=Math.min(scale,(25-ports.length)/sum(ports,"weight"));
    }
  }
  for (const e of edges) e.width=.75+Math.max(0,scale)*e.weight;
  function layout(lab,ports,opposite,end) {
    ports.sort((a,b)=>labs.get(a[opposite]).y-labs.get(b[opposite]).y);
    let y=lab.y-(sum(ports,"width")+.25*ports.length)/2;
    for (const e of ports) {
      e[end]=y+e.width/2;
      y+=e.width+.25;
    }
  }

  txt(svg,40,52,"SOURCE LAB",16,cyan,700);
  txt(svg,1120,52,"RECEIVING LAB",16,cyan,700,"end");
  const counts=[quantity(sum(edges,"count"),"evidence link"),quantity(edges.length,"route"),
    quantity(sum(edges,"running"),"link")+" to running claims"];
  txt(svg,580,52,counts.join("   ·   "),16,"#dcf8ff",600,"middle");
  line(svg,"M40 66H270L277 73H883L890 66H1120","#337192");
  const paths=group(svg), nodes=group(svg);
  function port(lab,incoming) {
    const list=incoming?lab.inputs:lab.outputs;
    const key=(incoming?"target:":"lab:")+lab.id;
    const active=list.some(e=>e.focus)||key===selected;
    const total=sum(list,"count"), stats=Object.fromEntries(states.map(k=>[k,sum(list,k)]));
    const label=(incoming?"To ":"From ")+lab.id;
    const details=[lab.name,quantity(total,"link"),describe(stats)].filter(Boolean);
    const g=hit(nodes,key,label,details.join(" · "));
    const x=incoming?858:36, y=lab.y;
    const color=active?"#ffffff":total?tint(stats):dim;
    box(g,x,y-13,266,26,active?"#19526b":total?"#102e47":"#0c2136",
        active?cyan:total?"#306484":"#1b3a53",5);
    dot(g,x+14,y,4,total?color:"#0c2136",{stroke:color});
    const count=total.toLocaleString();
    txt(g,x+26,y+5,lab.id,Math.min(14,287/lab.id.length),total||active?"#e3faff":dim,600,"start",mono);
    txt(g,x+254,y+5,count,Math.min(14,86/count.length),color,600,"end",mono);
  }
  for (const lab of labs.values()) {
    layout(lab,lab.outputs,"target","start");
    layout(lab,lab.inputs,"from","end");
    port(lab,false);
    port(lab,true);
  }
  // Paint running and focused routes last. Each edge remains selectable
  // through the external inspector even where strands overlap.
  edges.sort((a,b)=>a.focus-b.focus || a.running-b.running || a.queued-b.queued);
  for (const e of edges) {
    const title=e.from+" → "+e.target;
    const info=[describe(e),...(e.examples||[])].join(" · ");
    const opacity=e.focus ? 1 : tracing ? .1 : e.running ? 1 : e.queued||e.held||e.interrupted ? .85 : .56;
    const g=hit(paths,e.key,title,info,{opacity});
    const color=tint(e);
    const d="M302 "+e.start+" H342 C514 "+e.start+" 646 "+e.end+" 818 "+e.end+" H848";
    wire(g,d,color,e.width,!!e.observed);
    line(g,d,"transparent",Math.max(9,e.width),{"pointer-events":"stroke"});
    const h=Math.min(8,Math.max(2,e.width/2+1));
    line(g,"M848 "+(e.end-h)+" L857 "+e.end+" L848 "+(e.end+h)+" Z","none",0,{fill:color});
  }
  if (!edges.length) {
    txt(svg,580,height/2,"No cross-lab evidence links to show",18,"#e3faff",600,"middle");
    txt(svg,580,height/2+26,"Parent trials and discovery sources appear here.",14,dim,500,"middle");
  }
  const y=height-39;
  for (const [x,color,label] of [[42,cyan,"Running claims"],[200,amber,"Queued"],[315,rose,"Held / interrupted"],
                                [510,blue,"Finished / failed"]]) {
    line(svg,"M"+x+" "+(y-5)+"h21",color,3);
    txt(svg,x+31,y,label,14,"#c4deef");
  }
  txt(svg,1120,y,"Width shows evidence links on a log scale",14,dim,500,"end");
}
