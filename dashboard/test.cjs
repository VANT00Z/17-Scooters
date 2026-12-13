const fs=require('fs'),assert=require('assert'),vm=require('vm');
const script=fs.readFileSync('Scooters.html','utf8').split('<script>')[1].split('</script>')[0];
let nodes={},v=['2025-05-05','2025-08-24','','','','',''];
const ctx={document:{getElementById:k=>nodes[k]??=( {} ),querySelectorAll:()=>v.map(value=>({value}))}};
vm.createContext(ctx);
vm.runInContext(script,ctx);
function check(tab,str){
 vm.runInContext('tab='+tab+';draw()',ctx);
 let html=(nodes.kpi.innerHTML+nodes.out.innerHTML).replace(/\s/g,'');
 assert(html.includes(str),html.slice(0,500));
 assert(!/NaN|undefined|Infinity/.test(html))
}
check(0,'18761654,13');check(0,'197185');check(1,'Ветер');check(2,'Контроль');check(3,'2,790');check(3,'2,107');
check(1,'2,802');check(1,'2,804');check(3,'2,743');check(3,'3,828');check(3,'3,841');check(3,'2,331');
check(3,'0,0729');check(2,'44,72');check(4,'Поток');check(5,'18из64');check(5,'14из32');check(1,'-49,6%');
check(3,'6,469'); check(3,'2,668'); check(3,'0,0775'); check(4,'Операцииспарком'); check(0,'66,95%');
v[2]='Z04';v[3]='0';v[6]='pm';check(0,'66,38%');vm.runInContext('heat=1;draw()',ctx);
v[4]='historical';v[5]='wet';v[0]='2025-08-01';check(1,'Нетданных');
console.log('OK');
for(const z of ['','Z02','Z04','Z08']){
 for (const w of ['','wet','unknown']){
 v=['2025-05-05','2025-08-24',z,'','',w,''];
 for(let i=0;i<6;i++)check(i,'');
 }}
console.log('72 filter states OK');
