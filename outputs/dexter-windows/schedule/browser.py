"""A private Windows desktop for one Edge child. Never switch desktops or access user's windows."""
import json,subprocess,threading,queue,secrets,os,time
import win32service,win32con,win32gui,win32process,win32api,win32event,msvcrt,contextlib
from client import ROOT,WORK,SYSTEM

class PrivateChild:
    def __init__(self,name,cmd):
        info=win32process.STARTUPINFO()
        info.lpDesktop='winsta0\\'+name
        info.dwFlags=win32con.STARTF_USESTDHANDLES|win32con.STARTF_USESHOWWINDOW
        info.wShowWindow=win32con.SW_HIDE
        i,w=os.pipe()
        r,o=os.pipe()
        self.stdin=os.fdopen(w,'w',encoding='utf-8')
        self.stdout=os.fdopen(r,'r',encoding='utf-8')
        with os.fdopen(i,'rb') as child_in,os.fdopen(o,'wb') as child_out,open(os.devnull,'wb') as err:
            for f in (child_in,child_out,err):os.set_inheritable(f.fileno(),True)
            info.hStdInput,info.hStdOutput,info.hStdError=[msvcrt.get_osfhandle(f.fileno()) for f in (child_in,child_out,err)]
            self.handle,thread,self.pid,_=win32process.CreateProcess(cmd[0],subprocess.list2cmdline(cmd),
                None,None,True,subprocess.CREATE_NO_WINDOW,None,str(ROOT),info)
            thread.Close()
    def poll(self):
        return None if win32event.WaitForSingleObject(self.handle,0)==win32event.WAIT_TIMEOUT else win32process.GetExitCodeProcess(self.handle)
    def wait(self,seconds):
        if win32event.WaitForSingleObject(self.handle,seconds*1000)==win32event.WAIT_TIMEOUT:
            raise subprocess.TimeoutExpired('Edge driver',seconds)
    def terminate(self):win32process.TerminateProcess(self.handle,1)

class Browser:
    def __init__(self,fixture=False):
        self.fixture=fixture
        self.proc=None
        self.desk=None
        self.lines=queue.Queue()
    def __enter__(self):
        try:
            name='DexterJob_'+secrets.token_hex(9)
            self.desk=win32service.CreateDesktop(name,0,win32con.GENERIC_ALL,None)
            import playwright
            from pathlib import Path
            node=Path(playwright.__file__).parent/'driver/node.exe'
            mode='rehearsal' if self.fixture=='rehearsal' else 'test' if self.fixture else 'live'
            self.proc=PrivateChild(name,[str(node),str(SYSTEM/'tab.js'),mode])
            threading.Thread(target=self._read,daemon=True).start()
            self.command('start')
            self.check()
            self.stop=threading.Event()
            self.samples=self.visible=self.foreground=0
            self.sampler=threading.Thread(target=self.sample,daemon=True)
            self.sampler.start()
            return self
        except BaseException:
            self.close()
            raise
    def _read(self):
        try:
            for line in self.proc.stdout:self.lines.put(json.loads(line))
        finally:self.lines.put(None)
    def windows(self):
        try:handles=self.desk.EnumDesktopWindows()
        except win32api.error as exc:
            if exc.winerror==0:return []
            raise
        return [h for h in handles if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h)=='Chrome_WidgetWin_1']
    def sample(self):
        while not self.stop.wait(.05):
            for h in self.windows():
                self.samples+=1
                self.visible+=int(not win32gui.IsIconic(h))
                self.foreground+=int(win32gui.GetForegroundWindow()==int(h))
    def check(self):
        handles=self.windows()
        if len(handles)!=1 or not win32gui.IsIconic(handles[0]) or win32gui.GetForegroundWindow() in map(int,handles):
            raise RuntimeError('Private Edge window is not minimized: '+str([win32gui.IsIconic(h) for h in handles]))
    def command(self,op,timeout=185,**data):
        self.proc.stdin.write(json.dumps(dict(op=op,**data),ensure_ascii=False)+'\n')
        self.proc.stdin.flush()
        try:r=self.lines.get(timeout=timeout)
        except queue.Empty:raise TimeoutError("Edge operation timed out")
        if r is None:raise RuntimeError('Edge driver exited')
        if 'error' in r:raise RuntimeError("Driver: "+r['error'])
        return r
    def close(self):
        if hasattr(self,'stop'):
            self.stop.set()
            self.sampler.join()
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(10)
            except (OSError,subprocess.TimeoutExpired):
                self.proc.terminate()
                self.proc.wait(5)
        if self.desk:self.desk.CloseDesktop()
    def __exit__(self,*args):self.close()
