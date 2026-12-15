'use strict';
const path=require('node:path'), readline=require('node:readline');
const work=path.resolve(__dirname,'../../../work');
const {chromium}=require(path.join(process.execPath,'../package'));
let test=process.argv[2]==='test';
const rehearsal=process.argv[2]==='rehearsal';
let context,page,cdp,win,url;
const home='https://giga.chat/';
const validThread=s=>/^https:\/\/giga\.chat\/sessions\/[\da-f-]+$/i.test(s);
const loop=s=>/^http:\/\/127\.0\.0\.1:\d+\/fixture$/.test(s);
const role=(type,name)=>page.getByRole(type,{name,exact:true}).filter({visible:true});
const button=name=>role('button',name);
const editor=()=>role('textbox','Сообщение');
const login=()=>page.getByRole('button',{name:/^Войти( и попробовать)?$/}).filter({visible:true});
const sleep=n=>new Promise(r=>setTimeout(r,n));
async function start(){
    context=await chromium.launchPersistentContext(path.join(work,test?'dexter-edge-local-test':'dexter-edge-chat-profile'),{
        channel:'msedge',headless:false,chromiumSandbox:true,locale:'ru-RU',viewport:{width:1180,height:820},
        args:['--start-minimized','--no-first-run','--no-default-browser-check','--disable-backgrounding-occluded-windows']});
    page=context.pages()[0]||await context.newPage();
    page.setDefaultTimeout(10000);
    cdp=await context.newCDPSession(page);
    win=(await cdp.send('Browser.getWindowForTarget')).windowId;
    await minimize();
    return {ready:true}
}
async function minimize(){
    const state=async()=>(await cdp.send('Browser.getWindowBounds',{windowId:win})).bounds.windowState;
    if(await state()!=='minimized')await cdp.send('Browser.setWindowBounds',{windowId:win,bounds:{windowState:'minimized'}});
    for(let i=0;i<30;i++){if(await state()==='minimized')return;await sleep(100)}
    throw Error('not_minimized')
}
async function status(){
    const origin=new URL(page.url()).origin;
    if(test?!loop(page.url()):origin!=='https://giga.chat')return {state:'unexpected_domain'};
    if(await login().count())return {state:'login',label:await login().first().innerText()};
    if(await editor().count()===1&&(test||page.url()===home||await role('link','Новый чат').count()>=1))
        return {state:'ready',empty:await editor().evaluate(e=>!(e.value??e.innerText).trim()),url:page.url()};
    const body=await page.locator('body').innerText();
    return {state:'unknown',editor:await editor().count(),profile:await page.getByRole('link',{name:/Профиль/i}).count(),
        challenge:/код из|подтвердите вход|капч|captcha/i.test(body),consent:/соглашен|согласен/i.test(body)}
}
async function open(dest){
    if(test?!loop(dest):dest!==home&&!validThread(dest))throw Error('wrong_origin');
    url=dest;
    await page.goto(dest,{waitUntil:'domcontentloaded',timeout:45000});
    for(let i=0;i<40;i++){const s=await status();if(s.state==='ready'&&(test||i>=3)||s.state==='login'&&i>=5||s.state==='sber'&&i>=5)return s;await sleep(500)}
    return status()
}
const {dexRun,dexChat,dexAnswer}=require(path.join(work,'edge_dex_browser.js'));
let frame,seq=0,restores=0,clicks=0,deadline=0;
const tab={url:()=>page.url(),title:()=>page.title(),playwright:{
    getByRole:(...args)=>page.getByRole(...args),getByText:(...args)=>page.getByText(...args),
    domSnapshot:()=>page.locator('body').ariaSnapshot()
},capabilities:{get:()=>({
    async readEvents({afterSequence,timeoutMs}){
        if(afterSequence===undefined) {
            cdp.once('Page.screencastFrame',params=>{frame={params};seq++});
            return {cursor:seq}
        }
        const until=Date.now()+timeoutMs;
        while(seq===afterSequence&&Date.now()<until)await sleep(25);
        return {events:seq>afterSequence?[frame]:[]}
    },
    async send(method,params,options){
        if(method==='Input.dispatchMouseEvent'&&params.type==='mousePressed'){
            if(!(Date.now()<deadline))throw Error('expired');
            clicks++;
        }
        if(!options)return cdp.send(method,params);
        let timer;
        try{return await Promise.race([cdp.send(method,params),new Promise((_,no)=>{
            timer=setTimeout(()=>no(Error('capture timeout')),options.timeoutMs)
        })])}finally{clearTimeout(timer)}
    }
})}};
const relayFor=endpoint=>({async localRequest(dest,data){
    if(endpoint!==dest||!/^http:\/\/127\.0\.0\.1:\d+\/[\w-]+$/.test(dest))throw Error('wrong_relay');
    if(data.op==='restore_for_capture'){
        restores++;
        await cdp.send('Browser.setWindowBounds',{windowId:win,bounds:{windowState:'normal'}});
        return {restored:true}
    }
    if(data.op==='finish_capture'){await minimize();return {minimized:true}}
    const r=await fetch(dest,{method:'POST',redirect:'error',headers:{Origin:new URL(dest).origin,
        'Content-Type':'application/json'},body:JSON.stringify(data),signal:AbortSignal.timeout(330000)});
    const result=await r.json();
    if(result.error&&result.error!=='miss')throw Error(result.error);
    return result
}});
async function history(texts){
    const s=await status();
    if(s.state!=='ready')return s;
    const counts=await Promise.all(texts.map(text=>page.getByText(text,{exact:true}).filter({visible:true}).count()));
    return {...s,counts,answers:await button('Скопировать ответ').count(),busy:!!await button('Остановить').count(),
        answer:texts.length?dexAnswer(await tab.playwright.domSnapshot(),texts.at(-1),2000):''}
}
async function handle(q){
    deadline=q.deadline||0;
    if(q.op==='stats')return {clicks,restores};
    if(q.op==='history')return history(q.texts);
    if(q.op==='links'){
        if(test||page.url()!==home||await login().count())throw Error('wrong_history_page');
        const history=role('region','История чатов');
        const links=async()=>[...new Set((await page.getByRole('link').evaluateAll(els=>els.map(e=>e.href))).filter(validThread))];
        if(!await history.count()&&!(await links()).length){
            const menu=button('Меню');
            await menu.waitFor({state:'visible',timeout:5000});
            if(await menu.getAttribute('aria-expanded')!=='true'){
                await dexRun(tab,relayFor(q.relay),q.relay,{expected:home,click:'Меню',
                    actions:[{id:'open-history',action:'pointer',label:'Меню'}]});
            }
        }
        for(let i=0;i<30&&!(await links()).length;i++)await sleep(300);
        await sleep(500);
        return {links:(await links()).slice(0,12)}
    }
    if(q.op==='chat'){
        const s=await status();
        if(s.state!=='ready'||!s.empty||s.url!==q.expected)throw Error('unsafe_composer');
        const before=clicks;
        try{
            const result=await dexChat(tab,relayFor(q.relay),q.relay,{...q,standalone:true,limit:2000});
            if(clicks!==before&&q.expected===home){
                for(let i=0;i<40&&page.url()===home;i++)await sleep(250);
            }
            return {...result,attempted:clicks!==before,session:validThread(page.url())?page.url():null}
        }finally{
            if(clicks===before&&page.url()===q.expected&&await editor().count()===1&&
                await editor().evaluate((e,t)=>(e.value??e.innerText)===t,q.text))await editor().fill('');
        }
    }
    if(q.op==='start')return start();
    if(q.op==='switch_fixture'&&rehearsal&&!test&&loop(q.url)){
        test=true;
        return {ok:true}
    }
    if(q.op==='open')return open(q.url);
    if(q.op==='status')return status();
    throw Error('unknown_op')
}
(async()=>{
  try{
    for await(const line of readline.createInterface({input:process.stdin})){
        let response;
        try{response=await handle(JSON.parse(line))}
        catch(e){response={error:e.message.split('\n')[0].replace(/https?:\/\/\S+/g,'[url]').slice(0,200)}}
        process.stdout.write(JSON.stringify(response)+'\n')
    }
  }finally{if(context)await context.close()}
})().catch(()=>process.exitCode=1);
