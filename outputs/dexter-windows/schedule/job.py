"""One scheduled conversation. Only the local test accepts a non-GigaChat origin."""
import time
START=time.perf_counter()
import sys, json, os, subprocess, contextlib, re, msvcrt
from datetime import datetime,timezone,timedelta
from client import SYSTEM,ROOT,WORK,App
sys.path.insert(0,str(SYSTEM.parent))
MSK=timezone(timedelta(hours=3))
HOME='https://giga.chat/'
RUNS=WORK/'gigachat-runs'
STATE=WORK/'schedule-state'
PROOF=WORK/'account-proof.json'
PLAN=WORK/'schedule-plan.json'
def read(p,default=None):
    if not p.exists() and default is not None:return default
    return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,data):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_suffix('.tmp')
    with tmp.open('w',encoding='utf-8') as f:
        json.dump(data,f,ensure_ascii=False,indent=2)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(p)
def now():return datetime.now(MSK)
def due(plan,moment):
    dt=moment.astimezone(MSK)
    d=dt.date().isoformat()
    job=plan.get(d)
    if not job or dt.strftime('%H:%M')<job['at']:return None
    return d,job['text'],int((dt.replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)).timestamp()*1000)
def ensure_model(stale):
    # A long-lived model child can inherit pipe handles. Wait for the launcher only.
    output=STATE/'model-pid.txt'
    with output.open('wb') as f:
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-File',str(SYSTEM/'model.ps1'),
                  '-ReplacePid',str(int(stale))],stdout=f,stderr=subprocess.DEVNULL,
                  creationflags=subprocess.CREATE_NO_WINDOW,timeout=260,check=True)
    return int(output.read_text().strip())
def exact(h,expected,n):
    return h.get('url')==expected and h.get('empty') and not h.get('busy') and h.get('counts')==[1]*n and h.get('answers')==n
def checked(b,url,texts,wait=12):
    until=time.monotonic()+wait
    while True:
        h=b.command('history',texts=texts)
        if exact(h,url,len(texts)):return h
        if time.monotonic()>=until:raise RuntimeError('History unconfirmed')
        time.sleep(.6)
def current_chat(b,d,dayfile,home,texts,wait=12):
    """Keep the live tab while a new conversation acquires its permanent address."""
    until=time.monotonic()+wait
    while True:
        h=b.command('history',texts=texts)
        url=h.get('url')
        pinned=d.get('url')
        if url:
            if pinned and url!=pinned:raise RuntimeError('Session changed')
            if url!=home and (home!=HOME or not re.fullmatch(r'https://giga\.chat/sessions/[\da-f-]+',url,re.I)):
                raise RuntimeError('Unexpected destination')
            if exact(h,url,len(texts)):
                if not pinned and (url!=HOME and texts):
                    d['url']=url
                    save(dayfile,d)
                return h
        if time.monotonic()>=until:raise RuntimeError('History unconfirmed')
        time.sleep(.5)

def proof(b,r,deadline):
    state=b.command('open',url=HOME)
    if state['state']!='ready':raise RuntimeError('Sign-in needs attention')
    if state['url']!=HOME:b.command('open',url=HOME)
    if not b.command('identity',relay=r.url,deadline=deadline,profile=read(PROOF,{}).get('profile'))['verified']:
        raise RuntimeError('Sign-in needs attention')
    b.check()
def recover(b,d,dayfile,home,relay=None,deadline=0):
    texts=[x['text'] for x in d['messages']]
    url=d.get('url')
    if not url and texts:
        # A first click may have reached the server before the session URL was saved.
        b.command('open',url=home)
        found=[]
        for link in b.command('links',relay=relay,deadline=deadline)['links']:
            b.command('open',url=link)
            try:checked(b,link,texts,wait=2)
            except RuntimeError:continue
            found.append(link)
        if len(found)!=1:raise RuntimeError('First send unclear')
        url=d['url']=found[0]
        save(dayfile,d)
    target=url or home
    if target!=HOME or not relay:b.command('open',url=target)
    h=checked(b,target,texts)
    if texts:
        for msg in d['messages']:msg['status']='answered'
        save(dayfile,d)
    return h
def elapsed():return round(time.perf_counter()-START,3)
def execute(home,first,deadline,dayfile,sidefile,metrics,probe=False):
    from browser import Browser
    from edge_harness import Relay
    test=home!=HOME
    d=read(dayfile,dict(status='running',messages=[]))
    meta=read(sidefile,{})
    stages=metrics['stages']={}
    def mark(name):stages[name]=elapsed()
    if d['status']=='complete':
        if meta.get('thread') and not meta.get('archived'):
            with App() as a:a.archive(meta['thread'])
            meta['archived']=True
            save(sidefile,meta)
        return 'already_complete'
    if d['messages'] and d['messages'][0]['text']!=first:raise RuntimeError('Plan changed')
    if len(d['messages'])>3:raise RuntimeError('Unexpected history')
    from fast import FastPointer
    def fallback():
        pid=0 if test else ensure_model(meta.get('stalled',0))
        if meta.pop('stalled',None):save(sidefile,meta)
        return pid
    with contextlib.ExitStack() as stack:
        r=Relay(standalone=True,pointer=FastPointer(fallback,metrics))
        mark('pointer_ready')
        r.thread.start()
        stack.callback(r.finish)
        rehearsal=test and metrics.get('mode')=='rehearsal'
        b=stack.enter_context(Browser('rehearsal' if rehearsal else test))
        metrics['browser']=os.environ.get('DEXTER_CHAT_BROWSER','edge')
        mark('browser_minimized')
        try:
            if not test or rehearsal:
                proof(b,r,deadline)
                mark('account_verified')
            if rehearsal:
                s=b.command('status')
                if s.get('url')!=HOME or not s.get('empty'):raise RuntimeError('No fresh chat')
                metrics['login_clicks']=b.command('stats')['clicks']
                b.command('switch_fixture',url=home)
            h=recover(b,d,dayfile,home,r.url,deadline)
            mark('history_ready')
            if probe:
                result=b.command('chat',id='probe',relay=r.url,expected=home,locateOnly=True,text='тест кнопки')
                if result.get('status')!='located' or not b.command('status').get('empty'):raise RuntimeError('Probe failed')
                return 'located'
            a=None
            def session():
                nonlocal a
                if a is None:
                    a=stack.enter_context(App())
                    if meta.get('thread'):
                        if not a.archived(meta['thread']):
                            a.call('thread/resume',threadId=meta['thread'],sandbox='read-only')
                    else:
                        meta['thread']=a.start()
                        save(sidefile,meta)
                return a
            while len(d['messages'])<3:
                texts=[x['text'] for x in d['messages']]
                n=len(texts)+1
                if time.time()*1000>=deadline:raise RuntimeError('Expired')
                if n==1:q=first
                else:
                    if not h.get('answer'):raise RuntimeError('Empty answer')
                    app=session()
                    q=app.question(meta['thread'],texts,h['answer'])
                    metrics['turns']=metrics.get('turns',0)+1
                    metrics['tokens']=app.usage.get(meta['thread'])
                    mark('question_'+str(n))
                b.check()
                h=current_chat(b,d,dayfile,home,texts)
                item=dict(text=q,status='intent')
                d['messages'].append(item)
                save(dayfile,d)
                result=b.command('chat',relay=r.url,id='q'+str(n),text=q,expected=h['url'],deadline=deadline)
                if n==1 and result.get('session') and result.get('attempted'):
                    d['url']=result['session']
                    save(dayfile,d)
                # Only a positive pre-dispatch observation permits another send.
                # An exception, lost reply or ambiguous click leaves intent on disk.
                if result.get('attempted') is False and result.get('reason')!='duplicate':
                    checked(b,h['url'],texts)
                    d['messages'].pop()
                    save(dayfile,d)
                    raise RuntimeError('model_unavailable' if result.get('modelUnavailable') else 'No click dispatched')
                h=current_chat(b,d,dayfile,home,texts+[q],wait=85)
                item['status']='answered'
                save(dayfile,d)
                mark('answer_'+str(n))
                b.check()
            texts=[x['text'] for x in d['messages']]
            if d.get('url'):
                b.command('open',url=d['url'])
                h=checked(b,d['url'],texts)
                mark('history_reloaded')
            else:
                h=current_chat(b,d,dayfile,home,texts)
                mark('history_in_tab')
            metrics.update(counts=h['counts'],answers=h['answers'])
            b.check()
            d['status']='complete'
            save(dayfile,d)
            if meta.get('thread'):
                if a is None:a=stack.enter_context(App())
                a.archive(meta['thread'])
                meta['archived']=metrics['archived']=True
                save(sidefile,meta)
            mark('archived')
            return 'complete'
        except Exception as exc:
            if 'model_unavailable' in str(exc) and metrics.get('backup_pid'):
                meta['stalled']=metrics['backup_pid']
                save(sidefile,meta)
            raise
        finally:
            metrics.update(samples=b.samples,visible=b.visible,foreground=b.foreground,predictions=r.pointer.calls)
            if sys.exc_info()[0] is None:metrics.update(b.command('stats',timeout=3))

def notify(day,reason):
    message={'login':'Нужно подтвердить вход в ГигаЧат в отдельном профиле Edge.',
             'history':'Не удалось проверить доставку в ГигаЧате. Повторная отправка остановлена.',
             'driver':'Беседа в ГигаЧате не завершена. Отчёт сохранён в work/schedule-state.'}[reason]
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-File',str(SYSTEM/'notify.ps1'),day,message],
            timeout=30,creationflags=subprocess.CREATE_NO_WINDOW,check=True)

def run(mode):
    STATE.mkdir(exist_ok=True)
    with (STATE/'job.lock').open('a+b') as lock:
        lock.seek(0)
        try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:return 0
        metrics={'mode':mode,'started':now().isoformat()}
        key=mode
        if mode=='scheduled':
            if not (STATE/'enabled').is_file():return 0
            match=due(read(PLAN),now())
            if not match:return 0
            key,first,deadline=match
            dayfile=RUNS/(key+'.json')
            meta=STATE/(key+'.json')
            if read(dayfile,{}).get('status')=='complete' and read(meta,{}).get('archived',True):return 0
        report=STATE/(key+'-result.json')
        try:
            if mode in ('benchmark','rehearsal'):
                import tempfile
                from fixture import local_site
                from pathlib import Path
                first='какой горшок выбрать для базилика на подоконнике?'
                deadline=int((time.time()+900)*1000)
                with tempfile.TemporaryDirectory(dir=STATE) as folder,local_site() as (home,stats):
                    dayfile=Path(folder)/'day.json'
                    meta=Path(folder)/'meta.json'
                    try:
                        result=execute(home,first,deadline,dayfile,meta,metrics)
                        metrics['recheck']=execute(home,first,deadline,dayfile,meta,{})
                        if stats['posts']!=3 or stats['reloads']!=1 or metrics['recheck']!='already_complete' or metrics['foreground'] or metrics['clicks']-metrics.get('login_clicks',0)!=3:
                            raise RuntimeError('Fixture mismatch')
                    finally:
                        metrics.update(stats)
                        if read(meta,{}).get('thread'):metrics['test_thread']=read(meta)['thread']
                        metrics['test_questions']=[m['text'] for m in read(dayfile,{}).get('messages',[])]
                u=metrics['tokens']
                metrics['credits']=(200*(u['inputTokens']-u['cachedInputTokens'])+10*u['cachedInputTokens']+1000*u['outputTokens'])/1e6
            elif mode=='probe':
                result=execute(HOME,'',int((time.time()+600)*1000),STATE/'probe-day.json',STATE/'probe-side.json',metrics,probe=True)
            else:result=execute(HOME,first,deadline,dayfile,meta,metrics)
            metrics['result']=result
            return 0
        except Exception as e:
            metrics['error']=type(e).__name__+' '+str(e).split('\n')[0][:130]
            if mode=='scheduled':
                info=read(meta,{})
                code='login' if 'Sign-in' in str(e) else 'history' if 'History' in str(e) or 'unclear' in str(e) else 'driver'
                if code=='login' or now().strftime('%H:%M')>='23:45':
                    if info.get('notified')!=code:
                        notify(key,code)
                        info['notified']=code
                        save(meta,info)
            return 1
        finally:
            metrics['seconds']=elapsed()
            if mode=='scheduled':
                save(STATE/'attempts'/(key+'-'+str(time.time_ns())+'.json'),metrics)
            save(report,metrics)
            if mode!='scheduled' and sys.stdout:print(json.dumps(metrics,ensure_ascii=False),flush=True)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('mode',choices=['probe','benchmark','rehearsal','scheduled'])
    raise SystemExit(run(parser.parse_args().mode))
