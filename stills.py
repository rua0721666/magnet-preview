"""On-demand stills by catalogue number. Does not read video data."""
import base64, concurrent.futures, http.client, json, os, re, secrets, threading, time
from pathlib import Path
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.parse import parse_qs,urlsplit
root=Path(__file__).resolve().parent
pool=concurrent.futures.ThreadPoolExecutor(max_workers=8)
host='pics.dmm.co.jp'
mutex=threading.Lock()
def parse(uri):
    u=urlsplit(uri.strip())
    if u.scheme!='magnet':raise ValueError('请粘贴 magnet 链接')
    p=parse_qs(u.query)
    for xt in p.get('xt',[]):
        m=re.fullmatch(r'urn:btih:([a-f0-9]{40}|[a-z2-7]{32})',xt,re.I)
        if m:
            k=m[1].upper()
            return (base64.b32decode(k).hex() if len(k)==32 else k.lower()),p.get('dn',[''])[0]
    raise ValueError('无法识别链接中的 BTIH')
def code(name):
    m=re.search(r'(?<![a-zA-Z0-9])([A-Za-z]{2,10})[-_ ](\d{2,5})(?!\d)',name)
    if not m or m[1].upper() in ('H264','XVID','VIDEO','PART','SHA','UTF','WEB','FULL','DVD','AUDIO','DISC','FILE','EPISODE','MOVIE','HD','CD','MP','HDR','AVC','HEVC','FC'):return ''
    return m[1].upper()+'-'+m[2]
def normalize(s):
    if not re.fullmatch(r'[A-Za-z]{2,10}-[0-9]{2,5}',s):raise ValueError('请输入字母和数字组成的作品编号，如 ABC-123')
    prefix,n=s.lower().split('-')
    return prefix+n.zfill(5)
def local(k):
    try:return json.loads((root/'catalog.json').read_text(encoding='utf-8-sig')).get(k,'')
    except (ValueError,OSError):return ''
def remember(k,c):
    normalize(c)
    with mutex:
        p=root/'catalog.json'
        db=json.loads(p.read_text(encoding='utf-8-sig')) if p.exists() else {}
        db[k]=c
        tmp=p.with_suffix('.tmp')
        tmp.write_text(json.dumps(db,indent=2),encoding='utf8')
        tmp.replace(p)
def file_for(c,n):
    if type(n)!=int or not 1<=n<=6:raise ValueError('无效图号')
    return root/'stills-cache'/(normalize(c)+'-'+str(n)+'.jpg')
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):return None
def get(c,n,allow=False):
    path=file_for(c,n)
    if path.is_file() and path.stat().st_size<=1400000:
        return path.read_bytes(),True
    if not allow:return b'',False
    cid=normalize(c)
    req=Request(f'https://{host}/digital/video/{cid}/{cid}jp-{n}.jpg',headers={'User-Agent':'Mozilla/5.0','Accept':'image/jpeg'})
    with build_opener(NoRedirect).open(req,timeout=7.4) as r:
        if r.status!=200 or r.headers.get_content_type()!='image/jpeg':return b'',False
        data=r.read(1400001)
        if not (5000<=len(data)<=1400000 and data[:3]==b'\xff\xd8\xff' and data[-2:]==b'\xff\xd9'):return b'',False
        try:
            path.parent.mkdir(exist_ok=True)
            tmp=path.with_suffix('.'+secrets.token_hex(5)+'.tmp')
            tmp.write_bytes(data);tmp.replace(path)
        except OSError:pass
        return data,False

def lookup(data):
    k,name=parse(data['uri'])
    candidate=local(k)
    return dict(code=candidate or code(name),origin='本机文件名记录' if candidate else '链接文件名' if code(name) else '')
def picture(data):
    c=data['code'];n=data['n']
    try:
        img,cached=pool.submit(get,c,n,data.get('online') is True).result(timeout=8)
    except (OSError,http.client.HTTPException,TimeoutError):return dict(error='图片站连接超时或不可用')
    if not img:return dict(img='')
    return dict(img=base64.b64encode(img).decode('ascii'),cached=cached)
