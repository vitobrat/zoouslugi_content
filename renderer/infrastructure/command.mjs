import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
const exec=promisify(execFile);

// execFile may resolve successfully when its timeout sends SIGTERM and the child exits 0.
export async function runCommand(file,args,options){
  const pending=exec(file,args,options);
  try{
    const {stdout,stderr}=await pending;
    const timedOut=pending.child.killed;
    return {stdout,stderr,ok:!timedOut,exit_code:timedOut?1:0,reason:timedOut?'deadline':null};
  }catch(error){
    const reason=error.code==='ERR_CHILD_PROCESS_STDIO_MAXBUFFER'?'output_limit':pending.child?.killed?'deadline':'process_failed';
    return {stdout:error.stdout??'',stderr:error.stderr??'',ok:false,exit_code:typeof error.code==='number'&&error.code!==0?error.code:1,reason};
  }
}
