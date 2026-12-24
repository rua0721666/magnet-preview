import sys,os,json,secrets,re,time,threading,webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'lib'))
sys.path.insert(0,str(root))
import libtorrent as lt
import thumb,stills,tempfile,indexed
preview_lock=threading.Lock()
host='127.0.0.1:18647'
key=secrets.token_hex(24)
lock=threading.Lock()
task=None
ses=None
meta_gate=threading.Lock()
def engine():
 global ses
 if ses is None:
  ses=lt.session(dict(dht_bootstrap_nodes="router.bittorrent.com:6881,router.utorrent.com:6881,dht.libtorrent.org:25401",enable_upnp=False,enable_natpmp=False,enable_lsd=False,announce_to_all_trackers=True,announce_to_all_tiers=True))
 return ses
def metadata(d):
 # Short metadata-only job in a separate paused-on-ready handle.
 k,_=stills.parse(d['uri'])
 if d.get('discover') is not True:raise ValueError('未授权获取文件名')
 if not meta_gate.acquire(False):raise ValueError('正在查询另一条链接')
 try:
  with lock:
   if task:raise ValueError('请先停止播放，再查询其他文件名')
   session=engine()
   p=lt.parse_magnet_uri('magnet:?xt=urn:btih:'+k)
   p.flags &= ~(lt.torrent_flags.auto_managed|lt.torrent_flags.paused)
   p.flags |= lt.torrent_flags.stop_when_ready|lt.torrent_flags.upload_mode|lt.torrent_flags.default_dont_download|lt.torrent_flags.override_web_seeds
   p.trackers=['udp://tracker.opentrackr.org:1337/announce','https://tracker.tamersunion.org:443/announce','https://tracker.gbitt.info/announce']
   with tempfile.TemporaryDirectory(dir=root,ignore_cleanup_errors=True) as tmp:
    p.save_path=tmp
    h=session.add_torrent(p)
    try:
     deadline=time.monotonic()+4
     while time.monotonic()<deadline:
      st=h.status()
      if st.has_metadata:
       fs=h.torrent_file().files()
       choices=[(fs.file_size(i),fs.file_path(i)) for i in range(min(fs.num_files(),4096)) if re.search(r'\.(mp4|mkv|avi|webm|mov|m4v)$',fs.file_path(i),re.I)]
       name=max(choices,default=(0,st.name))[1]
       c=stills.code(name)
       if c:stills.remember(k,c)
       return dict(code=c,origin='主文件名',received=st.total_payload_download)
      time.sleep(.08)
     return dict(code='',origin='',received=h.status().total_payload_download)
    finally:session.remove_torrent(h)
 finally:meta_gate.release()
def stop():
 global task
 if task:
  ses.remove_torrent(task['h'],lt.options_t.delete_files)
  task=None
def start(uri,public=False):
 global task
 xt=re.search(r'[?&]xt=urn:btih:([0-9a-f]{40}|[a-z2-7]{32})(?:&|$)',uri,re.I)
 if not xt:raise ValueError('请输入有效的 BTIH 磁力链接')
 p=lt.parse_magnet_uri('magnet:?xt=urn:btih:'+xt[1])
 uid=secrets.token_hex(12)
 folder=root/'cache'/uid
 folder.mkdir(parents=True)
 if public:
  p.trackers=['udp://tracker.opentrackr.org:1337/announce','https://tracker.tamersunion.org:443/announce','https://tracker.gbitt.info/announce']
 p.save_path=str(folder)
 p.flags|=lt.torrent_flags.default_dont_download
 stop()
 task=dict(h=engine().add_torrent(p),uid=uid,folder=folder,files=[])
 return uid
def status(t):
 h=t['h']
 s=h.status()
 if s.errc.value():raise ValueError(s.errc.message())
 if s.has_metadata and 'ti' not in t:
  ti=h.torrent_file()
  fs=ti.files()
  t['ti']=ti
  for i in range(fs.num_files()):
   name=fs.file_path(i)
   if re.search(r'\.(mp4|webm|m4v|mov|mkv|ogv)$',name,re.I) and fs.file_size(i):
    t['files'].append(dict(i=i,name=name,size=fs.file_size(i)))
  t['files'].sort(key=lambda f:(not f['name'].lower().endswith('.mp4'),-f['size']))
 initial={}
 if 'selected' in t:
  first=t['first']
  have=h.have_piece(first)
  if not have:
   avail=h.piece_availability()
   initial=dict(sources=avail[first] if len(avail)>first else 0)
   if not t.get('restricted') and h.file_priority(t['selected']['i'])>0:
    last=t['last']
    h.prioritize_pieces([7 if first<=k<=min(first+2,last) or k==last else 0 for k in range(t['ti'].num_pieces())])
    t['restricted']=True
   initial['started']=any(q['piece_index']==first and q.get('finished',0)>0 for q in h.get_download_queue())
   h.set_piece_deadline(first,0)
  elif t.get('limited'):
   t['limited']=False
   h.prioritize_pieces([4 if first<=k<=t['last'] else 0 for k in range(t['ti'].num_pieces())])
   h.set_piece_deadline(t['last'],100)
 return dict(**initial,uid=t['uid'],dht=ses.status().dht_nodes,ready=s.has_metadata,files=t['files'],received=s.total_payload_download,known=s.list_peers,peers=s.num_peers,speed=s.download_rate)
def choose(t,i):
 f=next(f for f in t['files'] if f['i']==i)
 h=t['h']
 ti=t['ti']
 h.clear_piece_deadlines()
 h.prioritize_files([4 if j==i else 0 for j in range(ti.num_files())])

 h.set_flags(lt.torrent_flags.sequential_download)
 t.pop('stamp',None)
 t['selected']=f
 first=ti.map_file(i,0,1).piece
 last=ti.map_file(i,f['size']-1,1).piece
 t.update(first=first,last=last,limited=True,restricted=False)
 h.set_piece_deadline(first,0)
 h.set_piece_deadline(last,500)
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def reply(self,data,typ='application/json',code=200):
  if isinstance(data,dict):data=json.dumps(data).encode()
  self.send_response(code)
  self.send_header('Content-Type',typ)
  self.send_header('Cache-Control','no-store')
  self.send_header('X-Frame-Options','DENY')
  self.send_header('Cross-Origin-Resource-Policy','cross-origin' if typ=='image/gif' else 'same-origin')
  self.send_header('Content-Length',str(len(data)))
  self.end_headers()
  self.wfile.write(data)
 def valid(self):
  return self.headers.get('Host')==host and self.headers.get('Origin','http://'+host)=='http://'+host
 def do_POST(self):
  if not self.valid() or self.headers.get('X-Key')!=key:return self.send_error(403)
  try:
   d=json.loads(self.rfile.read(max(0,min(16384,int(self.headers['Content-Length'])))))
   if self.path=='/indexed':return self.reply(indexed.snapshot(d))
   if self.path=='/lookup':return self.reply(stills.lookup(d))
   if self.path=='/metadata':return self.reply(metadata(d))
   if self.path=='/picture':return self.reply(stills.picture(d))
   if self.path=='/clear-images':
    for n in range(1,7):stills.file_for(d['code'],n).unlink(missing_ok=True)
    return self.reply(dict(ok=True))
   if self.path=='/preview':
    t=task
    if not t or t['uid']!=d.get('uid') or t.get('selected',{}).get('i')!=d.get('i'):return self.reply(dict(error='任务已切换'),400)
    if not preview_lock.acquire(False):return self.reply(dict(note='正在提取关键帧…',frames=[]))
    try:
     stamp=(t['selected']['i'],t['h'].status().num_pieces)
     if t.get('stamp')!=stamp or d.get('refresh'):
      t['preview']=thumb.preview(t)
      t['stamp']=stamp
     return self.reply(t['preview'])
    finally:preview_lock.release()
   with lock:
    if self.path=='/health':result=dict(ok=True,version=3,active=bool(task) )
    elif self.path=='/start' and d.get('intent')=='stream':result=dict(uid=start(d['uri'],d.get('public') is True))
    elif not task or task['uid']!=d.get('uid'):raise ValueError('任务已停止或被其他页面替换')
    elif self.path=='/status':result=status(task)
    elif self.path=='/select' and not d.get('only'):choose(task,d['i']);result={}
    elif self.path=='/stop':stop();result={}
    else:return self.send_error(404)
   self.reply(result)
  except Exception as e:self.reply(dict(error=str(e) or '请求失败'),400)
 def do_GET(self):
  if not self.valid():return self.send_error(403)
  if self.path.startswith('/ready.gif?'):
   import base64
   return self.reply(base64.b64decode('R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw=='),'image/gif')
  if self.path=='/':return self.reply((root/'index.html').read_bytes().replace(b'__KEY__',key.encode()),'text/html; charset=utf-8')
  t=task
  if not t or 'selected' not in t:return self.send_error(404)
  f=t['selected']
  if self.path!='/video/'+t['uid']+'/'+str(f['i']):return self.send_error(404)
  try:self.stream(t,f)
  except (OSError,RuntimeError):pass
 def stream(self,t,f):
  h,ti,i,n=t['h'],t['ti'],f['i'],f['size']
  path=(t['folder']/f['name']).resolve()
  if not path.is_relative_to(t['folder']):return self.send_error(403)
  r=self.headers.get('Range')
  a,b=0,n-1
  if r:
   m=re.fullmatch(r'bytes=(\d*)-(\d*)',r)
   if not m or not any(m.groups()):return self.send_error(416)
   a=int(m[1]) if m[1] else max(0,n-int(m[2]))
   if m[1] and m[2]:b=min(b,int(m[2]))
   if a>b:return self.send_error(416)
  self.send_response(206 if r else 200)
  self.send_header('Accept-Ranges','bytes')
  self.send_header('Cross-Origin-Resource-Policy','same-origin')
  self.send_header('Cache-Control','no-store')
  self.send_header('Content-Type',{'.webm':'video/webm','.ogv':'video/ogg','.mkv':'video/x-matroska'}.get(path.suffix.lower(),'video/mp4'))
  if r:self.send_header('Content-Range',f'bytes {a}-{b}/{n}')
  self.send_header('Content-Length',str(b-a+1))
  self.end_headers()
  while a<=b and task is t and t['selected'] is f:
   p=ti.map_file(i,a,1)
   if not h.have_piece(p.piece):
    for j in range(p.piece,min(ti.map_file(i,n-1,1).piece+1,p.piece+3)):
     if not h.have_piece(j):h.set_piece_deadline(j,100*(j-p.piece))
   last=h.status().total_payload_download
   until=time.monotonic()+300
   while not h.have_piece(p.piece) or not path.exists():
    if task is not t or t['selected'] is not f or time.monotonic()>until:return
    current=h.status().total_payload_download
    if current>last:last=current;until=time.monotonic()+300
    time.sleep(.25)
   with path.open('rb') as src:
    src.seek(a)
    data=src.read(min(b-a+1,ti.piece_length()-p.start,524288))
   if not data:return
   self.wfile.write(data)
   a+=len(data)
if __name__=='__main__':
 try:server=ThreadingHTTPServer(('127.0.0.1',18647),Handler)
 except OSError:
  webbrowser.open('http://'+host);sys.exit(0)

 print('http://'+host+'   Press Ctrl+C to stop',flush=True)
 webbrowser.open('http://'+host)
 try:server.serve_forever()
 except KeyboardInterrupt:stop();time.sleep(1)

