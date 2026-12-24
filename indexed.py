"""Optional indexed screenshots. No peer traffic or video retrieval."""
import base64,concurrent.futures as futures,json,os,re,secrets,time,subprocess
from pathlib import Path
from urllib.parse import urlencode,urlsplit
from urllib.request import Request,build_opener,HTTPRedirectHandler
from urllib.error import HTTPError
import stills
root=Path(__file__).resolve().parent
pool=futures.ThreadPoolExecutor(max_workers=10)
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):return None
def fetch(url,accept,limit,timeout):
    req=Request(url,headers={'Accept':accept,'User-Agent':'MagnetPreview/3.1'})
    with build_opener(NoRedirect).open(req,timeout=timeout) as r:
        if r.status!=200:raise ValueError('服务未返回内容')
        data=r.read(limit+1)
        if len(data)>limit:raise ValueError('文件大小超出限额')
        return data,r.headers.get_content_type()
def validate(key):
    if not re.fullmatch('[a-f0-9]{40}',key):raise ValueError('无效的资源哈希')
    return root/'indexed-stills'/key
def store(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix('.'+secrets.token_hex(6)+'.tmp')
    tmp.write_bytes(data)
    tmp.replace(path)
def index(key,timeout=7):
    validate(key)
    uri='magnet:?xt=urn:btih:'+key
    raw,_=fetch('https://whatslink.info/api/v1/link?'+urlencode({'url':uri}),'application/json',524288,timeout)
    item=json.loads(raw)
    if not isinstance(item,dict):raise ValueError('无效的截图索引')
    if item.get('error') and not item.get('screenshots'):raise ValueError('WhatsLink 未返回可用的索引')
    urls=[]
    for entry in (item.get('screenshots') or [])[:12]:
        if not isinstance(entry,dict):continue
        src=entry.get('screenshot','')
        if not isinstance(src,str) or len(src)>4096:continue
        parsed=urlsplit(src)
        if parsed.scheme=='https' and parsed.netloc in ('whatslink.link','whatslink.info') and src not in urls:
            urls.append(src)
    return urls
def mime(data):
    if data[:3]==b'\xff\xd8\xff':return 'image/jpeg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'image/png'
    if data[:4]==b'RIFF' and data[8:12]==b'WEBP':return 'image/webp'
    return ''
def image(key,n,url,timeout=6):
    path=validate(key)/('%02d.img'%n)
    if path.is_file() and path.stat().st_size<=2500000:
        data=path.read_bytes()
        if mime(data):return data
    parsed=urlsplit(url)
    if parsed.scheme!='https' or parsed.netloc not in ('whatslink.link','whatslink.info'):raise ValueError('非指定图片来源')
    client=Path(os.environ.get('SystemRoot',r'C:\Windows'))/'System32'/'curl.exe'
    if os.name=='nt' and client.is_file():
        proc=subprocess.run([str(client),'-q','--globoff','--proto','=https','--max-filesize','2500000','--max-time',str(timeout),'-fsS','--header','Accept: image/jpeg,image/png,image/webp','--url',url],capture_output=True,timeout=timeout+1,creationflags=subprocess.CREATE_NO_WINDOW)
        if proc.returncode or len(proc.stdout)>2500000:raise ValueError('图片服务器暂时不可用')
        data=proc.stdout
    else:
        data,_=fetch(url,'image/jpeg,image/png,image/webp',2500000,timeout)
    if not mime(data):raise ValueError('非有效图片')
    store(path,data)
    return data
def cached(key):
    folder=validate(key)
    result={}
    for n in range(1,13):
        path=folder/('%02d.img'%n)
        if path.is_file() and path.stat().st_size<=2500000:
            data=path.read_bytes()
            if mime(data):result[n]=data
    return result
def snapshot(d):
    key,_=stills.parse(d['uri'])
    folder=validate(key)
    if d.get('action')=='clear':
        for n in range(1,13):(folder/('%02d.img'%n)).unlink(missing_ok=True)
        return dict(ok=True)
    images=cached(key);local=len(images);total=local
    if not images and d.get('online') is True:
        start=time.monotonic()
        try:urls=pool.submit(index,key).result(timeout=7.25)
        except HTTPError as e:raise ValueError('WhatsLink 返回 HTTP '+str(e.code))
        except (OSError,TimeoutError):raise ValueError('WhatsLink 暂时连接不上，请稍后再试')
        total=len(urls)
        if total:
            jobs={pool.submit(image,key,n,url):n for n,url in enumerate(urls,1)}
            done,_=futures.wait(jobs,timeout=max(0,8.25-(time.monotonic()-start)))
            for job in done:
                if not job.exception():images[jobs[job]]=job.result()
    return dict(count=total,local=local,frames=[dict(n=n,src='data:'+mime(data)+';base64,'+base64.b64encode(data).decode('ascii')) for n,data in sorted(images.items())])
