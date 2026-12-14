"""Replay the same three answers and UI used for the previous measurement."""
import ast, json, threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from contextlib import contextmanager
from client import WORK

@contextmanager
def local_site():
    source={'PAGE': '<!doctype html><meta charset=utf-8><title>Dexter cold test</title>\n<style>body{margin:20px auto;max-width:760px;font:16px sans-serif}#log{height:52vh;overflow:auto}h3{margin:6px 0}p{margin:8px 0}textarea{width:70%;height:50px;margin-top:12px}#send{background:#153ea4;color:white;font:30px sans-serif;border:0;border-radius:50%;width:48px;height:48px}</style>\n<div id=log></div><textarea aria-label="Сообщение"></textarea><button id=send aria-label="Отправить">➜</button>\n<p>Кликов <output>0</output></p>\n<script>\nconst logArea=document.querySelector(\'#log\'), ed=document.querySelector(\'textarea\'), send=document.querySelector(\'#send\');\nfunction add(tag,s){const e=document.createElement(tag);e.textContent=s;logArea.appendChild(e);logArea.scrollTop=logArea.scrollHeight;return e}\nfunction render(rows){\nlogArea.replaceChildren();document.querySelector(\'output\').value=rows.length;\nfor(const [q,a] of rows){add(\'h3\',\'Вопрос\');add(\'p\',q);add(\'h3\',\'Ответ\');add(\'p\',a);add(\'button\',\'Скопировать ответ\')}\n}\nrender(RECORDS);\nsend.onclick=async()=>{if(!ed.value||send.disabled)return;\nsend.disabled=true;const res=await fetch(\'/answer\',{method:\'POST\',body:ed.value});if(!res.ok)return;\nconst rows=await res.json();add(\'h3\',\'Вопрос\');add(\'p\',ed.value);ed.value=\'\';add(\'button\',\'Остановить\');\nsetTimeout(()=>{render(rows);send.disabled=false},800)}\n</script>', 'answers': ['Для базилика нужен горшок с дренажными отверстиями объёмом около двух литров.', 'На дно можно положить тонкую сетку, чтобы не вымывался грунт.', 'Поливайте после подсыхания верхнего слоя почвы.']}
    rows=[]
    stats=dict(posts=0,reloads=0)
    class Site(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def reply(self,body,mime):
            self.send_response(200)
            self.send_header('Content-Type',mime+'; charset=utf-8')
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write(body.encode())
        def do_GET(self):
            if self.path!='/fixture':return self.send_error(404)
            if rows:stats['reloads']+=1
            self.reply(source['PAGE'].replace('RECORDS',json.dumps(rows).replace('<','\\u003c')),'text/html')
        def do_POST(self):
            if self.path!='/answer' or self.headers.get('Origin')!=origin:return self.send_error(403)
            with lock:
                stats['posts']+=1
                q=self.rfile.read(int(self.headers['content-length'])).decode()
                if len(rows)>=3 or any(q==x[0] for x in rows):return self.send_error(409)
                rows.append([q,source['answers'][len(rows)]])
                self.reply(json.dumps(rows),'application/json')
    lock=threading.Lock()
    with ThreadingHTTPServer(('127.0.0.1',0),Site) as srv:
        origin='http://127.0.0.1:'+str(srv.server_port)
        threading.Thread(target=srv.serve_forever,daemon=True).start()
        try:yield origin+'/fixture',stats
        finally:srv.shutdown()
