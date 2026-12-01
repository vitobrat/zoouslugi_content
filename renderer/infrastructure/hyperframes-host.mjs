import {readFile,mkdir,rename,stat} from 'node:fs/promises';
import path from 'node:path';
import {openComposition} from '@hyperframes/sdk';
import {runCommand} from './command.mjs';
import {timestamps} from '../domain/native-request.mjs';

export async function createHyperframesHost(root){
  const project='/work/source',artifacts='/work/artifacts';
  await mkdir(artifacts,{recursive:true});
  const browser=JSON.parse(await readFile(path.join(root,'.runtime/browser.json'),'utf8'));
  const env={PATH:'/usr/bin:/bin',HOME:'/tmp',LANG:'C.UTF-8',CI:'1',HYPERFRAMES_BROWSER_PATH:path.join(root,browser.relativePath),HYPERFRAMES_FFMPEG_PATH:path.join(root,'node_modules/@ffmpeg-installer/linux-x64/ffmpeg'),HYPERFRAMES_FFPROBE_PATH:path.join(root,'node_modules/@ffprobe-installer/linux-x64/ffprobe'),HYPERFRAMES_NO_TELEMETRY:'1',DO_NOT_TRACK:'1',HYPERFRAMES_NO_UPDATE_CHECK:'1',HYPERFRAMES_NO_AUTO_INSTALL:'1',HYPERFRAMES_SKIP_SKILLS:'1',HYPERFRAMES_NO_CAPTURE_DOTENV:'1',HF_TOOL_CONTEXT:JSON.stringify({version:1,capabilities:{events:{transport:{type:'ndjson-file',path:artifacts+'/events.ndjson'}},'project-lock':{waitMs:1500}}})};
  env.TMPDIR='/work/temporary';env.NODE_OPTIONS='--max-old-space-size=512';
  await mkdir(env.TMPDIR,{recursive:true});
  return {
    async composition(request){
      const params=request.parameters??{};
      const source=await readFile(path.join(project,params.file),'utf8');
      const comp=await openComposition(source,{history:false});
      try{
        if(request.operation==='copy'){
          if(!Array.isArray(params.updates)||!params.updates.length||params.updates.length>128)throw Error('Invalid copy batch');
          comp.batch(()=>{
            for(const update of params.updates){
              const elements=comp.getElements().filter(element=>element.attributes['data-copy-id']===update.id);
              if(elements.length!==1)throw Error('Copy binding is missing/ambiguous: '+update.id);
              const target=elements[0],variable=target.attributes['data-var-text'];
              if(target.children.length)throw Error('SDK unsupported: structured text has child elements; use a scoped source patch preserving animation.');
              if(variable){
                const operation={type:'setVariableValue',id:variable,value:update.text};
                if(comp.can(operation).ok)comp.dispatch(operation);
                else comp.setAttribute(target.id,'data-var-text',null);
              }
              comp.setText(target.id,update.text);
            }
          });
        }
        if(request.operation==='edit'){
          if(!Array.isArray(params.operations)||params.operations.length<1||params.operations.length>24)throw Error('Invalid SDK operation batch');
          for(const op of params.operations){
            if(!['setText','setStyle','setTiming','setAttribute','setVariableValue','setGsapTween'].includes(op.type))throw Error('Unsupported SDK operation');
            const supported=comp.can(op);if(!supported.ok)throw Error(`SDK unsupported: ${supported.code}: ${supported.message}`);
            if(op.type==='setText'){
              const targets=Array.isArray(op.target)?op.target:[op.target];
              if(comp.getElements().some(element=>targets.includes(element.id)&&element.children.length))throw Error('SDK unsupported: structured text has child elements; source patch required.');
            }
          }
          comp.batch(()=>{for(const op of params.operations)comp.dispatch(op);});
        }
        return {source:request.operation==='inspect'?null:comp.serialize(),elements:comp.getElements()};
      }finally{comp.dispose();}
    },
    async command(request){
      const params=request.parameters??{};let argv=[];
      if(request.operation==='timeline')argv=['timeline',project,'--json'];
      if(request.operation==='check')argv=request.format==='video'
        ?['check',project,'--json','--snapshots','--at-transitions','--max-transition-samples','32','--samples','9','--timeout','20000','--no-browser-gpu',...(params.times?['--at',timestamps(params.times)]:[])]
        :['check',project,'--json','--snapshots','--at',timestamps(request.slots.map(slot=>slot.time)),'--timeout','20000','--no-browser-gpu'];
      if(request.operation==='snapshot')argv=['snapshot',project,'--at',timestamps(params.times),'--output',artifacts+'/frames','--keep','--no-end','--no-browser-gpu','--timeout','20000','--describe','false',...(params.zoom?['--zoom',params.zoom,'--zoom-scale','2']:[])];
      if(request.operation==='render')argv=request.format==='video'
        ?['render',project,'--output',artifacts+'/video.mp4','--fps','30','--workers','1','--no-browser-gpu','--low-memory-mode','--no-best-effort','--strict','--quality','looks']
        :['snapshot',project,'--at',timestamps(request.slots.map(s=>s.time)),'--output',artifacts+'/rendered','--keep','--no-end','--no-browser-gpu','--timeout','20000','--describe','false'];
      return runCommand(process.execPath,[path.join(root,'node_modules/hyperframes/dist/cli.js'),...argv],{cwd:project,env,timeout:request.operation==='render'&&request.format==='video'?600000:150000,maxBuffer:4*1024*1024});
    },
    async collectSnapshots(request){
      const folder=request.operation==='snapshot'?'frames':'rendered';
      const selection=request.operation==='snapshot'?request.parameters.times:request.slots.map(slot=>slot.time);
      for(const time of selection){const file=await stat(artifacts+`/${folder}/at-${Number(time.toFixed(3))}s.png`);if(!file.isFile()||!file.size)throw Error('Empty snapshot');}
      if(request.operation==='render')for(const slot of request.slots)await rename(artifacts+`/rendered/at-${Number(slot.time.toFixed(3))}s.png`,artifacts+'/'+slot.name);
    },
  };
}
