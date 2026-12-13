const fs=require('fs'),assert=require('assert'),vm=require('vm');
const script=fs.readFileSync(__dirname+'/Scooters.html','utf8').split('<script>')[1].split('</script>')[0];
let nodes={},width=1440;
const noop=()=>{},canvas=new Proxy({measureText:s=>({width:s.length*7})},{get:(t,k)=>t[k]||noop});
const get=k=>nodes[k]??={value:'',children:[],add:noop,get clientWidth(){return width},clientHeight:320,getContext:()=>canvas};
const ctx={document:{getElementById:get},window:{},Option:function(){},devicePixelRatio:1};
vm.createContext(ctx);
const run=s=>vm.runInContext(s,ctx);
run(script);
function check(tab,...expected){
 run('tab='+tab+';draw()');
 const html=(get('out').innerHTML+run('JSON.stringify(charts.map(c=>c.rows.map(r=>r.slice(1).map(x=>c.format(x)))))')).replace(/\s/g,'');
 for(let s of expected)assert(html.includes(s),s+' missing');
 assert(!/NaN|undefined|Infinity/.test(html))
}
check(0,'18761654','197185','112826','66,95%','14,54%');
check(2,'9,35','5,20','67,4%','79,8%','53,1%','900,06','920,91','805,16');
check(3,'6,469','2,790','2,668','2,107','0,0775','0,0729','2,802','2,804','2,743');
check(4,'18253','14474','4928');
get('zone').value='Университет';check(1,'24,0%','82,4%');
get('start').value='2025-08-24';get('day').value='0';check(0,'Нетданных');check(3,'2,790');
get('start').value='2025-05-05';
for(width of [390,1440])for(const zone of ['',...run('groups(data,19).map(r=>r[0])')])for(const day of ['','0','1']){
 get('zone').value=zone;get('day').value=day;
 for(let i=0;i<5;i++)check(i)
}
console.log('OK · 270 dashboard states and reference metrics');
