// Dexterity is a coordinate predictor only. It never attaches to the user's tab.
'use strict';
const path=require('node:path'),readline=require('node:readline');
const {chromium}=require(path.join(path.dirname(process.execPath),'package'));
const [ext,profile,exe]=process.argv.slice(2);
let ctx,panel;
async function start(){
    ctx=await chromium.launchPersistentContext(profile,{executablePath:exe,headless:false,chromiumSandbox:true,
        args:['--start-minimized','--disable-backgrounding-occluded-windows',
            '--disable-extensions-except='+ext,'--load-extension='+ext]});
    const worker=ctx.serviceWorkers()[0]||await ctx.waitForEvent('serviceworker',{timeout:10000});
    panel=ctx.pages()[0];
    const dev=await ctx.newCDPSession(panel);
    const {windowId}=await dev.send('Browser.getWindowForTarget');
    await dev.send('Browser.setWindowBounds',{windowId,bounds:{windowState:'minimized'}});
    await panel.goto(new URL('panel.html',worker.url()).href);
    if(!await panel.evaluate(async()=>await (await import('./weights.js')).stored())){
        const input=await panel.evaluateHandle(()=>document.createElement('input'));
        await input.evaluate(el=>el.type='file');
        await input.asElement().setInputFiles(path.join(path.dirname(ext),'dexter-tcq3.bin'));
        await input.evaluate(async el=>{
            const weights=await import('./weights.js');
            await weights.copyFile(el.files[0]);
            await weights.finish({strict:true});
        });
    }
    return panel.evaluate(async()=>{
        const {Session}=await import('./session.js');
        const {createEngine}=await import('./engine.js');
        const engine=await createEngine(()=>{});
        globalThis.predict=async({data,instruction})=>{
            let point=null,finish;
            const done=new Promise(resolve=>{finish=resolve});
            const s=new Session({width:1024,height:768,capture:'cdp',start:[512,510],cursor:'arrow',
                instruction,endRule:'release',motion:'smooth',inference:'fast',maxSeconds:14},engine,e=>{
                if(e.type==='mouse'&&e.command.left&&!point)point={x:e.command.x,y:e.command.y};
                if(e.type==='ended')finish({point:e.reason.startsWith('clicked')?point:null,reason:e.reason});
            });
            await s.source.pushImage(data);
            await s.start();
            return done;
        };
        return {ms:engine.loadMs};
    });
}
(async()=>{
    try{
        for await(const line of readline.createInterface({input:process.stdin})){
            try{
                const q=JSON.parse(line);
                const r=q.op==='start'?await start():await panel.evaluate(q=>globalThis.predict(q),q);
                process.stdout.write(JSON.stringify(r)+'\n');
            }catch(e){process.stdout.write(JSON.stringify({error:e.message.split('\n')[0].slice(0,120)})+'\n')}
        }
    }finally{if(ctx)await ctx.close()}
})().catch(()=>process.exitCode=1);
