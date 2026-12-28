import {MODEL,PLANNER,stored,copyFile,finish} from './weights.js';
import {DONE} from './lines.js';
const api=chrome, wait=ms=>new Promise(r=>setTimeout(r,ms));
const {host}=await (await fetch('local.json',{cache:'no-store'})).json();
const send=async (path,body)=>{
  const response=await fetch(host+path,{method:'POST',body:JSON.stringify(body),cache:'no-store'});
  if(!response.ok) throw Error('local channel closed');
  return response.json();
};
async function install(model){
  if((await stored(model))?.bytes===model.bytes)return;
  const raw=await fetch(host+model.file,{cache:'no-store'});
  if(!raw.ok)throw Error('Missing '+model.file);
  await copyFile(await raw.blob(),{},model);
  await finish({strict:true},model);
}
let current,ended;
api.runtime.onMessage.addListener((msg,sender)=>{
  if(sender.id===api.runtime.id && msg.to==='panel' && msg.type==='ended')ended?.(msg);
});
async function command(c){
  const t=await api.tabs.get(current);
  if(!t.active||!/^https?:/.test(t.url)||t.status!=='complete')throw Error('Target changed or loading');
  if(c.expected && c.expected!==t.url)throw Error('URL changed. Inspect before acting.');
  if(c.op==='observe'){
    const a=await api.runtime.sendMessage({type:'dexterity-observe',tabId:current});
    if(a.error)throw Error(a.error);
    return {page:a.value};
  }
  if(c.op!=='run'||!c.line||!c.expected)throw Error('Invalid command');
  const end=new Promise(resolve=>{ended=resolve});
  const a=await api.runtime.sendMessage({to:'background',type:'start',tabId:current,
      instruction:c.line,capture:'cdp',cursor:'hidden',inference:'fast',lock:true,maxSeconds:45,endRule:'release'});
  if(!a?.ok&&!a?.ended)throw Error(a?.error||'No start confirmation');
  const result=await end;
  ended=null;
  if(!DONE.test(result.reason))throw Error(result.reason);
  return {reason:result.reason};
}
try{
  const self=await api.tabs.getCurrent();
  for(let n=0;n<100;n++){
    const tabs=(await api.tabs.query({windowId:self.windowId})).filter(t=>t.active&&/^https?:/.test(t.url));
    if(tabs.length===1 && tabs[0].status==='complete'){current=tabs[0].id;break;}
    await wait(200);
  }
  if(!current)throw Error('No active HTTP target');
  await install(MODEL);
  let result={ready:api.runtime.getManifest().version};
  while(true){
    const c=await send('next',result);
    if(c.op==='close'){await api.windows.remove(self.windowId);break;}
    if(c.op==='idle'){result=null;continue;}
    try {result=c.op==='planner'?(await install(PLANNER),{installed:true}):await command(c);}
    catch(e){result={error:e.message};}
  }
}catch(e){console.warn('local failed',e.message);await send('failed',{error:e.message}).catch(()=>{});}
