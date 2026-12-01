import {validateRequest} from '../domain/native-request.mjs';

// Ports: composition edits, CLI execution and artifact checks belong to the host.
export async function executeNative(request,host){
  validateRequest(request);
  let result={version:1,operation:request.operation,source_digest:request.source_digest,ok:false};
  if(['inspect','copy','edit'].includes(request.operation)){
    return {...result,ok:true,...await host.composition(request)};
  }
  const command=await host.command(request);
  let report=null;
  if(['check','timeline'].includes(request.operation)){try{report=JSON.parse(command.stdout);}catch{}}
  result={...result,ok:command.ok,exit_code:command.exit_code,report,
    diagnostic:(command.reason?'CLI '+command.reason+'. ':'')+command.stderr.slice(-2400),summary:report?null:command.stdout.slice(-2400)};
  if(request.operation==='check')result.ok=result.ok&&report?.ok===true&&report?.browserSkipped===false&&Array.isArray(report?.layout?.samples)&&report.layout.samples.length>0;
  if(result.ok&&(request.operation==='snapshot'||request.operation==='render'&&request.format!=='video')){
    try{await host.collectSnapshots(request);}
    catch(error){result.ok=false;result.exit_code=1;result.diagnostic='CLI не создал полный набор PNG: '+(error.code??'invalid_output')+'. '+result.diagnostic;}
  }
  return result;
}
