// Dependency-free model witness. No browser or CSS/layout claim.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const src=fs.readFileSync(path.join(__dirname,'../../docs/athena-library/TABULA.html'),'utf8');
const ids={};
function elem(){return {value:'',checked:false,children:[],textContent:'',style:{},setAttribute(){},replaceChildren(){this.children=[]},append(e){this.children.push(e)}}}
const document={getElementById:id=>ids[id]??=elem(),createElement:()=>elem()};
document.getElementById('mode').value='table';document.getElementById('arrival').value='16';
vm.runInNewContext(src.match(/<script>([\s\S]*?)<\/script>/)[1],{document});
const check=v=>assert.equal(ids.verified.textContent,v);
check('16/16');ids.map.checked=true;ids.map.onchange();check('0/16');
ids.mode.value='formula';ids.mode.onchange();check('16/16');ids.swap.onclick();check('14/16');
ids.mode.value='label';ids.mode.onchange();check('16/16');ids.reset.onclick();
ids.mode.value='label-parity';ids.mode.onchange();ids.physical.children[0].onclick();check('16/16');
ids.physical.children[1].onclick();check('14/16');ids.reset.onclick();ids.arrival.value='4';ids.arrival.oninput();check('4/16');
console.log('8 visual-model state assertions passed; DOM stub only, browser layout unqualified');
