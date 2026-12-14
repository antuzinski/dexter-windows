// Define once per CUA session. Only dexRun with explicit permission can dispatch input.
async function dexCapture(tab, button, pad) {
    const region = await button.evaluate((element, margin) => {
        const r = element.getBoundingClientRect();
        if (r.x < 0 || r.y < 0 || r.right > innerWidth || r.bottom > innerHeight) {
            throw Error('Button outside viewport');
        }
        const x = Math.max(0, Math.floor(r.x - margin));
        const y = Math.max(0, Math.floor(r.y - margin));
        const width = Math.min(innerWidth, Math.ceil(r.right + margin)) - x;
        const height = Math.min(innerHeight, Math.ceil(r.bottom + margin)) - y;
        return {
            rect: [r.x, r.y, r.width, r.height],
            clip: [x, y, width, height],
            scale: 1 / devicePixelRatio,
        };
    }, pad);

    // Edge can stop painting an occluded tab until the first screencast frame.
    const cdp = await tab.capabilities.get('cdp');
    const methods = ['Page.screencastFrame'];
    const { cursor } = await cdp.readEvents({ methods });
    await cdp.send('Page.startScreencast', { format: 'jpeg', quality: 30 });
    try {
        const { events } = await cdp.readEvents({
            methods, afterSequence: cursor, limit: 1, timeoutMs: 2500,
        });
        if (events.length) {
            await cdp.send('Page.screencastFrameAck', { sessionId: events[0].params.sessionId });
        }
        const [x, y, width, height] = region.clip;
        const { data } = await cdp.send('Page.captureScreenshot', {
            format: 'jpeg', quality: 55, fromSurface: true,
            clip: { x, y, width, height, scale: region.scale },
        }, { timeoutMs: 5500 });
        return { rect: region.rect, clip: region.clip, data };
    } finally {
        await cdp.send('Page.stopScreencast');
    }
}

async function dexRpc(relay, url, data) {
    if (typeof relay?.localRequest === 'function') return relay.localRequest(url, data);
    if (!/^http:\/\/127\.0\.0\.1:\d+\/[\w-]+$/.test(url) || await relay.url() !== url) throw Error('Relay changed');
    const result = relay.playwright.getByRole('status').filter({ hasText: /^\{/ });
    await relay.playwright.getByRole('textbox', { name: 'Кадр Dexter' }).fill(JSON.stringify(data));
    await result.waitFor({ state: 'visible', timeoutMs: 80000 });
    if (await relay.url() !== url) throw Error('Relay changed');
    const reply = JSON.parse(await result.innerText({ timeoutMs: 2000 }));
    if (reply.error && reply.error !== 'miss') throw Error(reply.error);
    return reply;
}

async function dexFrame(tab, button, pad, relay, relayUrl, expected, lease) {
    try {
        return await dexCapture(tab, button, pad);
    } catch (error) {
        // Only a failed frame can trigger this. Never replay a click or a whole batch.
        if (!lease || await tab.url() !== expected ||
            !/timeout|timed out|unable to capture screenshot|surface unavailable/i.test(error.message) ||
            /disconnected|permission|denied|interrupted/i.test(error.message) ||
            await button.count() !== 1 || !await button.isEnabled()) throw error;
        const title = await tab.title();
        if (!title || await tab.url() !== expected) throw error;
        const result = await dexRpc(relay, relayUrl, {op:'restore_for_capture', title, lease});
        if (!result.restored) throw error;
        try {
            if (await tab.url() !== expected || await tab.title() !== title) throw Error('Tab changed');
            return await dexCapture(tab, button, pad);
        } finally {
            const end = await dexRpc(relay, relayUrl, {op:'finish_capture', lease});
            if (!end.minimized) throw Error('Window changed during capture');
        }
    }
}

async function dexPoint(tab, label, relay, relayUrl, lease) {
    const expected = await tab.url();
    const origin = label === 'Продолжить' ? 'https://id.sber.ru' : 'https://giga.chat';
    if (new URL(expected).origin !== origin && !/^http:\/\/127\.0\.0\.1:\d+\/fixture$/.test(expected)) throw Error('Unexpected origin');
    const button = tab.playwright.getByRole('button', { name: label, exact: true }).filter({ visible: true });
    const started = Date.now();
    for (const pad of [18, 26]) {
        if (await tab.url() !== expected || await button.count() !== 1 || !await button.isEnabled()) throw Error('Target changed');
        const frame = await dexFrame(tab, button, pad, relay, relayUrl, expected, lease);
        if (await tab.url() !== expected) throw Error('Page changed');
        const point = await dexRpc(relay, relayUrl, { label, lease, ...frame });
        if (point.error === 'miss') continue;
        if (!Number.isFinite(point.x) || !Number.isFinite(point.y) || await tab.url() !== expected) throw Error('Invalid result');
        if (await dexHit(button, point)) return { ...point, attempt: pad === 18 ? 1 : 2, ms: Date.now() - started };
    }
    throw Error('Dexter missed twice');
}

async function dexHit(button, point) {
    return await button.isEnabled() && await button.evaluate((element, p) => {
        const at = document.elementFromPoint(p.x, p.y);
        return at === element || element.contains(at);
    }, point);
}

// The caller pins the tab, exact draft and optional single click separately from the queue.
async function dexRun(tab, relay, url, { expected, editor, text, click, actions }) {
    const start = Date.now(), points = [];
    const rpc = data => dexRpc(relay, url, data);
    const same = async () => {
        if (!expected || await tab.url() !== expected) throw Error('Tab changed');
    };
    const composer = async () => {
        await same();
        if (new URL(expected).origin !== 'https://giga.chat' && !/^http:\/\/127\.0\.0\.1:\d+\/fixture$/.test(expected)) throw Error('Unexpected composer origin');
        if (await tab.playwright.getByRole('button', {name:/^Войти( и попробовать)?$/}).filter({visible:true}).count()) throw Error('Login required');
        if (!text || !editor || await editor.count() !== 1 || !await editor.isVisible()) throw Error('Missing editor');
        return editor.evaluate((e, t) => {
            const draft = e.value ?? e.innerText;
            const outside = document.body.innerText;
            const occurrences = outside.split(t).length - 1;
            return {draft, duplicate: occurrences > (e.innerText?.includes(t) ? 1 : 0)};
        }, text);
    };
    const guard = async (empty = false) => {
        const state = await composer();
        if (state.duplicate || (state.draft !== text && !(empty && !state.draft.trim()))) throw Error('Draft changed or duplicate');
        return state.draft;
    };
    await same();
    if (actions) await rpc({op:'act', actions});
    for (;;) {
        const {step:s, lease, ...status} = await rpc({op:'next'});
        if (!s) return {...status, points, ms:Date.now()-start};
        try {
            if (s.text && s.text !== text) throw Error('Unapproved text');
            if (s.action !== 'wait') await same();
            if (s.action === 'type' || s.action === 'key') {
                await guard(s.action === 'type');
                await rpc({op:'commit', lease});
                if (s.action === 'type') {
                    if (await guard(true) !== text) await editor.fill(text);
                } else {
                    await guard();
                    await editor.press(s.key);
                }
                await guard();
            } else if (s.action === 'wait') {
                // A new chat may get a session URL. Never rebind input to that URL automatically.
                const checkHistoryUrl = async () => {
                    const actual = await tab.url();
                    if (actual !== expected && !(expected === 'https://giga.chat/' &&
                        /^https:\/\/giga\.chat\/sessions\/[\da-f-]+$/i.test(actual))) throw Error('Chat changed');
                };
                await checkHistoryUrl();
                await tab.playwright.getByText(s.text, {exact:true}).filter({visible:true}).first().waitFor({state:'visible', timeoutMs:s.timeout_ms});
                if (await editor.evaluate(e=>(e.value ?? e.innerText).trim())) throw Error('Draft still present');
                await checkHistoryUrl();
            } else if (s.action === 'locate' || s.action === 'pointer') {
                if (s.label === 'Отправить') await guard();
                const p = await dexPoint(tab, s.label, relay, url, lease);
                points.push(p);
                if (s.action === 'pointer') {
                    if (click !== s.label) throw Error('Click not authorized');
                    click = null;
                    const cdp = await tab.capabilities.get('cdp');
                    const button = tab.playwright.getByRole('button', {name:s.label,exact:true}).filter({visible:true});
                    await rpc({op:'commit',lease});
                    if (s.label === 'Отправить') await guard();
                    if (!await dexHit(button,p)) throw Error('Target moved');
                    await same();
                    const event = {x:p.x,y:p.y,button:'left',clickCount:1};
                    try {
                        await cdp.send('Input.dispatchMouseEvent',{...event,type:'mousePressed'});
                    } finally {
                        await cdp.send('Input.dispatchMouseEvent',{...event,type:'mouseReleased'});
                    }
                }
            } else throw Error('Unknown action');
            await rpc({op:'done',lease});
        } catch (error) {
            const reason = /duplicate/.test(error.message) ? 'duplicate' :
                /missed/.test(error.message) ? 'miss' : /Login/.test(error.message) ? 'login' :
                /timeout|timed out/i.test(error.message) ? 'timeout' : 'changed';
            await rpc({op:'fail',lease,reason}).catch(()=>{});
            throw error;
        }
    }
}

// Only visible text from the last question and its own answer. Never return the sidebar.
function dexAnswer(snapshot, text, limit) {
    const block = snapshot.split('heading "Вопрос"').pop();
    const heading = block.lastIndexOf('heading "Ответ"');
    const start = heading >= 0 ? block.indexOf('\n', heading) : block.indexOf(text) + text.length;
    if (start < 0 || !block.slice(0,start).includes(text)) return '';
    const parts = block.slice(start).split(/- button "(?:Хороший ответ|Скопировать ответ)"/);
    if (parts.length === 1) return '';
    return parts[0].split('\n').map(line =>
        line.trim().match(/^- (?:generic|paragraph|text|listitem|cell): (.+)/)?.[1]
    ).filter(Boolean).join('\n').slice(0, Math.min(Math.max(0,limit),8192));
}

// One browser invocation per message. Detailed reports are reserved for failures.
async function dexChat(tab, relay, url, {id, text, expected, standalone=false, locateOnly=false, limit=1600}) {
    const pw = tab.playwright, visible = {visible:true};
    const editor = pw.getByRole('textbox',{name:'Сообщение',exact:true}).filter(visible);
    const copies = pw.getByRole('button',{name:'Скопировать ответ',exact:true}).filter(visible);
    const stop = pw.getByRole('button',{name:'Остановить',exact:true}).filter(visible);
    const sent = pw.getByText(text,{exact:true}).filter(visible);
    if (await tab.url() !== expected || await stop.count() || await sent.count() ||
        await editor.count() !== 1) return {status:'check_history'};
    const before = await copies.count();
    try {
        if (standalone) await dexRpc(relay,url,{op:'chat',id,text,locate_only:locateOnly});
        const result = await dexRun(tab,relay,url,{expected,editor,text,click:locateOnly?null:'Отправить'});
        const finalId = id+(locateOnly?'-send':'-check');
        if (result.held || result.pending.length || result.running ||
            result.done[finalId] !== (locateOnly?'locate':'wait') || result.points.length !== 1)
            return {status:'check_history',step:result.held?.id};
        if (locateOnly) return {status:'located'};
        const history = async () => {
            const here = await tab.url();
            return (here === expected || (expected === 'https://giga.chat/' &&
                    /^https:\/\/giga\.chat\/sessions\/[\da-f-]+$/i.test(here))) &&
                await sent.count() === 1 && !await editor.evaluate(e=>(e.value??e.innerText).trim());
        };
        if (!await history()) return {status:'check_history'};
        const until = Date.now()+75000;
        while (Date.now() < until) {
            try {
                await copies.nth(before).waitFor({state:'visible',timeoutMs:10000});
                await stop.waitFor({state:'hidden',timeoutMs:10000});
                if (!await history() || await copies.count() !== before+1) return {status:'check_history'};
                const answer = dexAnswer(await pw.domSnapshot(), text, limit);
                if (!await history()) return {status:'check_history'};
                return {status:answer?'answered':'inspect_answer',url:await tab.url(),answer};
            } catch (error) {
                if (!/timeout|timed out/i.test(error.message) || !await history()) throw error;
            }
        }
        return {status:'sent_waiting',url:await tab.url()};
    } catch (error) {
        return {status:'check_history',reason:/duplicate/.test(error.message)?'duplicate':
            /missed/.test(error.message)?'miss':/Login/.test(error.message)?'login':'inspect',
            ...(relay?.localRequest ? {modelUnavailable:error.message==='model_unavailable'} : {})};
    }
}
if (typeof module !== 'undefined' && module.exports) module.exports = {dexChat,dexRun,dexAnswer};
