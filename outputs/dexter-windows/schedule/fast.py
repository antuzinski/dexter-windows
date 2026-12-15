"""Crop-only WebGPU inference with a lazy, pre-click Dexter-1 fallback."""
import base64,io,os,threading,time,secrets
from pathlib import Path
import playwright,win32service,win32con
from browser import Browser,PrivateChild
from client import SYSTEM,WORK
from edge_pointer import BrowserFrame,EdgePointer,TargetMiss
from vla_client.session import SessionState,Phase

class FastBrowser(Browser):
    def __enter__(self):
        try:
            override=os.environ.get('DEXTERITY_CHROME')
            chrome=Path(override) if override else None
            if not chrome:
                root=Path(os.environ['LOCALAPPDATA'])/'ms-playwright'
                chrome=next(iter(sorted(root.glob('chromium-*/chrome-win64/chrome.exe'),reverse=True)),None)
            ext=WORK/'dexterity021'
            if not chrome or not chrome.is_file() or not (ext/'manifest.json').is_file():raise RuntimeError('Fast unavailable')
            name='Dexterity_'+secrets.token_hex(8)
            self.desk=win32service.CreateDesktop(name,0,win32con.GENERIC_ALL,None)
            node=Path(playwright.__file__).parent/'driver/node.exe'
            self.proc=PrivateChild(name,list(map(str,[node,SYSTEM/'fast.js',ext,WORK/'dty-chrome-profile',chrome])))
            threading.Thread(target=self._read,daemon=True).start()
            self.command('start',timeout=35)
            self.check()
            return self
        except BaseException:
            self.close()
            raise

class LocalSession:
    def state(self):return SessionState(Phase.READY)
    def capture_restarts(self):return ()
    def keepalive(self):pass

class FastPointer:
    def __init__(self,ensure_server,metrics):
        self.session=LocalSession()
        self.stopped=threading.Event()
        self.mouse=None
        self.calls=0
        self.ensure_server=ensure_server
        self.metrics=metrics
        self.events=metrics['inference']=[]
        self.fast=self.backup=None
    def connect(self):
        started=time.monotonic()
        try:self.fast=FastBrowser().__enter__()
        except Exception as e:self.metrics['fast_error']=type(e).__name__
        self.metrics['fast_start_s']=round(time.monotonic()-started,3)
    def close(self):
        if self.fast:self.fast.close()
        if self.backup:self.backup.close()
    def predict(self,rect,clip,frame,label):
        x,y,w,h=rect
        l,t,cw,ch=clip
        if not (l<=x<x+w<=l+cw and t<=y<y+h<=t+ch):raise ValueError('Bad rectangle')
        self.calls+=1
        if self.fast:
            start=time.monotonic()
            try:
                edge=BrowserFrame(frame)
                buf=io.BytesIO()
                edge.image().save(buf,'JPEG',quality=90)
                instruction='Click the only visible button in the center of the image.'
                self.fast.check()
                r=self.fast.command('predict',timeout=24,data=base64.b64encode(buf.getvalue()).decode(),instruction=instruction)
                self.fast.check()
                p=r.get('point')
                if not p:raise TargetMiss('No release')
                px=l+(p['x']-edge.content.x)*cw/edge.content.w
                py=t+(p['y']-edge.content.y)*ch/edge.content.h
                if not (x<=px<x+w and y<=py<y+h):raise TargetMiss('Outside target')
                self.events.append(['fast',round(time.monotonic()-start,3)])
                return dict(x=px,y=py,model='Dexterity Fast',prediction=self.calls)
            except Exception as e:
                self.events.append(['fast_'+type(e).__name__,round(time.monotonic()-start,3)])
                if not isinstance(e,TargetMiss):
                    self.fast.close()
                    self.fast=None
        if self.stopped.is_set():raise RuntimeError('Cancelled')
        start=time.monotonic()
        if self.backup is None:
            self.metrics['backup_pid']=self.ensure_server()
            self.backup=EdgePointer()
        self.backup.stopped=self.stopped
        result=self.backup.predict(rect,clip,frame,label)
        self.events.append(['dexter',round(time.monotonic()-start,3)])
        return result
