const samples=[];
const LIMIT=2048;
export function recordDecisionLatency(ms){
 if(!Number.isFinite(ms)||ms<0)return;
 samples.push(ms);
 if(samples.length>LIMIT)samples.splice(0,samples.length-LIMIT);
}
function percentile(sorted,p){return sorted.length?sorted[Math.min(sorted.length-1,Math.ceil(sorted.length*p)-1)]:null;}
export function getPerformanceSnapshot(){
 const sorted=[...samples].sort((a,b)=>a-b);
 const round=v=>v===null?null:Number(v.toFixed(2));
 return {sampleCount:sorted.length,p50Ms:round(percentile(sorted,.50)),p95Ms:round(percentile(sorted,.95)),p99Ms:round(percentile(sorted,.99)),maxMs:round(sorted.at(-1)??null),within50MsPercent:sorted.length?round(sorted.filter(x=>x<=50).length/sorted.length*100):null};
}
