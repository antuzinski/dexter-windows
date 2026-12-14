// Exercise the checked-in browser driver with an in-memory tab and relay.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(__dirname + '/edge_dex_browser.js', 'utf8');
const env = {URL};
vm.runInNewContext(source, env);
const text = 'проверка Dexter', expected = 'https://giga.chat/';
async function frameScenario(failure, secondFailure=false, restored=true) {
    const calls=[];
    const tab={url:async()=>expected,title:async()=>'ГигаЧат'};
    const button={count:async()=>1,isEnabled:async()=>true};
    env.dexCapture=async()=>{
        calls.push('capture');
        if(failure&&(calls.length===1||secondFailure))throw Error(failure);
        return 'frame';
    };
    env.dexRpc=async(_,url,request)=>{
        assert.equal(request.lease,'token');
        calls.push(request.op);
        return {restored,minimized:true};
    };
    const result=env.dexFrame(tab,button,18,null,'test',expected,'token');
    const retry=failure==='capture timed out';
    if(failure&&(!retry||!restored||secondFailure))await assert.rejects(result,new RegExp(failure));
    else assert.equal(await result,'frame');
    const sequence=['capture'];
    if(retry)sequence.push('restore_for_capture');
    if(retry&&restored)sequence.push('capture','finish_capture');
    assert.deepEqual(calls,sequence);
}
async function scenario({duplicate=false, changed=false, click='Отправить', fail=false, move=false}={}) {
    let draft='', history=duplicate ? text : '', address=expected, clicks=0, failed=false;
    const steps = [{action:'type',text},{action:'pointer',text,label:'Отправить'},{action:'wait',text}];
    const editor = {
        count:async()=>1, isVisible:async()=>true,
        evaluate:async(fn,t)=>fn({value:draft, innerText:''},t),
        fill:async value=>{draft=value},
    };
    env.document={body:{get innerText(){return history}}};
    env.dexPoint=async()=>{if(changed)draft='другой текст';return {x:23,y:45}};
    env.dexHit=async()=>!move;
    env.dexRpc=async(_,url,{op})=>{
        if(op==='next')return {step:steps[0],lease:'step'};
        if(op==='done')steps.shift();
        if(op==='fail')failed=true;
        return {ok:true};
    };
    const tab = {
        url:async()=>address,
        playwright:{
            getByRole:()=>({filter:()=>({count:async()=>0})}),
            getByText:()=>({filter:()=>({first:()=>({waitFor:async()=>assert.equal(history,text)})})}),
        },
        capabilities:{get:async()=>({send:async(method,e)=>{
            assert.equal(method,'Input.dispatchMouseEvent');
            assert.equal(e.x,23);
            if(e.type==='mouseReleased'){
                clicks++;
                address=expected+'sessions/00000000-0000-4000-8000-000000000001';
                history=draft;
                draft='';
                if(fail)throw Error('uncertain release');
            }
        }})},
    };
    const run=env.dexRun(tab,null,'test',{expected,editor,text,click});
    if(duplicate||changed||!click||fail||move){
        await assert.rejects(run,/Draft changed|Click not authorized|uncertain release|Target moved/);
        assert.equal(failed,true);
    }else{
        await run;
        assert.equal(steps.length,0);
    }
    assert.equal(clicks,fail||!(duplicate||changed||!click||move)?1:0);
}
async function chatScenario({duplicate=false,uncertain=false,wrong=false,locateOnly=false,foreign=false}={}) {
    let address=expected, sent=duplicate?1:0, calls=0, queue=0, answers=0;
    const locator=(count, additional={})=>({
        count:async()=>count(),filter(){return this},nth(){return this},waitFor:async()=>{},...additional
    });
    const editor=locator(()=>1,{evaluate:async fn=>fn({value:''})});
    const body='- heading "Вопрос" [level=3]\n- paragraph: '+(wrong?'another':text)+
        '\n- heading "Ответ" [level=3]\n- paragraph: ответ\n- button "Хороший ответ"\n- generic: Подкаст\n- button "Скопировать ответ"';
    const tab={url:async()=>address,playwright:{
        getByRole:(role,{name})=>role==='textbox'?editor:locator(()=>name==='Скопировать ответ'?answers:0),
        getByText:()=>locator(()=>sent),domSnapshot:async()=>body
    }};
    env.dexRpc=async(r,u,data)=>{assert.equal(data.op,'chat');queue++};
    env.dexRun=async(t,r,u,options)=>{
        calls++;
        if(locateOnly){
            assert.equal(options.click,null);
            return {done:{'id-send':'locate'},points:[{}],pending:[]};
        }
        assert.equal(options.click,'Отправить');
        sent++; answers++;
        address=foreign?'https://example.com/':expected+'sessions/00000000-0000-4000-8000-000000000001';
        if(uncertain)throw Error('uncertain release');
        return {done:{'id-check':'wait'},points:[{}],pending:[]};
    };
    const result=await env.dexChat(tab,null,'test',{id:'id',text,expected,standalone:true,locateOnly});
    assert.equal(result.status,duplicate||uncertain||foreign?'check_history':wrong?'inspect_answer':locateOnly?'located':'answered');
    if(result.status==='answered')assert.equal(result.answer,'ответ');
    assert.equal(calls,duplicate?0:1);
    assert.equal(queue,calls);
}
(async()=>{
    await frameScenario(null);
    await frameScenario('capture timed out');
    await frameScenario('capture timed out',true);
    await frameScenario('capture timed out',false,false);
    await frameScenario('permission denied');
    await frameScenario('Button outside viewport');
    for(const options of [{},{duplicate:true},{changed:true},{click:null},{fail:true},{move:true}])await scenario(options);
    for (const options of [{},{duplicate:true},{uncertain:true},{wrong:true},{foreign:true},{locateOnly:true}])await chatScenario(options);
    assert.equal(env.dexAnswer('- paragraph: '+text+'\n- generic: ОК\n- button "Скопировать ответ"\n- paragraph: Кликов 1',text,100),'ОК');
    console.log('6 capture, 6 browser driver and 6 chat scenarios passed');
})().catch(error=>{console.error(error);process.exitCode=1});
