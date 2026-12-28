// Local integration. Only the private extension page can request a Dexterity observation.
const localPage = api.runtime.getURL('local.html');
api.runtime.onMessage.addListener((msg,sender,reply)=>{
  if(sender.url!==localPage || msg.type!=='dexterity-observe') return;
  if(run){reply({error:'run active'});return;}
  pageCall({tabId:msg.tabId},'observe',[{limit:100}]).then(value=>reply({value}),e=>reply({error:e.message}));
  return true;
});

let booting=false;
async function bootLocal(){
  if(booting)return;
  booting=true;

  try {
    const resource=await fetch(localPage.replace('local.html','local.json'),{cache:'no-store'});
    if(!resource.ok)throw Error('Missing local configuration');
    const {host}=await resource.json();
    await api.tabs.create({url:localPage,active:false});
  }catch(e){console.warn('Dexterity boot failure',e.message)}
}
api.runtime.onStartup.addListener(bootLocal);
api.runtime.onInstalled.addListener(bootLocal);
