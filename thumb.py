import av,base64,os,io,re
class Verified:
 def __init__(self,t,src):
  self.t=t;self.src=src;self.pos=0;self.left=24*1024*1024;self.missing=set()
  self.f=t['selected'];self.size=self.f['size'];self.ti=t['ti'];self.h=t['h']
 def seekable(self):return True
 def readable(self):return True
 def tell(self):return self.pos
 def seek(self,offset,whence=0):
  self.pos=max(0,[0,self.pos,self.size][whence]+offset)
  return self.pos
 def read(self,n=-1):
  if self.pos>=self.size or self.left<=0:return b''
  p=self.ti.map_file(self.f['i'],self.pos,1)
  if not self.h.have_piece(p.piece):
   if len(self.missing)<8 and self.t.get('selected') is self.f:
    self.missing.add(p.piece)
    self.h.set_piece_deadline(p.piece,800)
   return b''
  self.src.seek(self.pos)
  data=self.src.read(min(n if n>=0 else self.size,self.left,self.size-self.pos,self.ti.piece_length()-p.start))
  self.left-=len(data);self.pos+=len(data)
  return data

def jpeg(frame):
 w=480;h=max(2,min(960,round(frame.height*w/frame.width/2)*2))
 enc=av.CodecContext.create('mjpeg','w')
 enc.width=w;enc.height=h;enc.pix_fmt='yuvj420p'
 pic=frame.reformat(width=w,height=h,format=enc.pix_fmt)
 pic.pts=None
 return base64.b64encode(bytes(enc.encode(pic)[0])).decode()

def preview(t):
 h=t['h'];ti=t['ti'];f=t['selected'];path=(t['folder']/f['name']).resolve()
 frames=[];result=dict(frames=frames,note='等待可解码的已校验分片')
 if not path.is_relative_to(t['folder']) or not path.is_file():return result
 bits=h.status().pieces
 ready=[i for i in range(t['first'],t['last']+1) if i<len(bits) and bits[i]]
 if not ready:return result
 result['note']=f'已校验 {len(ready)} 片，等待索引或完整关键帧'
 with path.open('rb') as src:
  vf=Verified(t,src)
  try:
   with av.open(vf,mode='r',options={'protocol_whitelist':'file','probesize':'1048576','analyzeduration':'1000000'}) as c:
    stream=c.streams.video[0]
    stream.codec_context.thread_count=2
    stream.codec_context.skip_frame='NONKEY'
    duration=float(stream.duration*stream.time_base) if stream.duration else (c.duration or 0)/1000000
    for frac in [0,.1,.25,.5,.75,.9]:
     try:
      if frac:
       if not duration:break
       c.seek(int(frac*duration/stream.time_base),stream=stream)
      for pic in c.decode(stream):
       if not pic.is_corrupt:
        sec=round(float(pic.time or 0),2)
        if all(x['time']!=sec for x in frames):frames.append(dict(time=sec,img=jpeg(pic)))
        break
     except (av.FFmpegError,ValueError,IndexError):continue
  except (av.FFmpegError,ValueError,IndexError):pass
  if not frames:
   # Independently decodable Annex B or length-prefixed AVC access units.
   for k in ready[:8]:
    offset=max(0,k*ti.piece_length()-ti.files().file_offset(f['i']))
    vf.seek(offset);data=vf.read(2*1024*1024)
    if k+1 in ready:data+=vf.read(1048576)
    for m in re.finditer(b'\x00\x00[\x00-\x03].\x67',data,re.S):
     start=m.start()
     if data[start:start+4]==bytes([0,0,0,1]):raw=data[start:]
     else:
      raw=bytearray()
      for _ in range(80):
       size=int.from_bytes(data[start:start+4],'big');start+=4
       if not size or start+size>len(data):break
       raw.extend(b'\x00\x00\x00\x01'+data[start:start+size]);start+=size
     if not raw:continue
     try:
      with av.open(io.BytesIO(raw),format='h264') as c:
       for pic in c.decode(video=0):
        if pic.key_frame and not pic.is_corrupt:
         frames.append(dict(time=None,img=jpeg(pic),piece=k));break
     except (av.FFmpegError,ValueError):pass
     break
    if len(frames)>=6:break
 if frames:result['note']=f'已提取 {len(frames)} 张画面 · 点击放大'
 return result
