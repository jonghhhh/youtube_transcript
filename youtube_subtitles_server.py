#!/usr/bin/env python3
"""Local companion for youtube_subtitles.html. Python 3.10+; no web framework."""
import argparse
import datetime
import html
import importlib.metadata
import json
import re
import subprocess
import sys
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

PAGE = Path(__file__).resolve().with_name('youtube_subtitles.html')
LOCK = threading.Lock()
ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
LANG = re.compile(r'^[a-zA-Z]{2,3}(?:-[A-Za-z0-9]{2,12})*$')

def normalize_url(raw):
    p = urlsplit(raw.strip())
    if p.scheme not in ('http','https') or p.username or p.password or p.port not in (None,80,443):
        raise ValueError('유효한 YouTube URL을 입력하세요.')
    host = p.hostname
    parts = p.path.strip('/').split('/')
    if host == 'youtu.be':
        vid = parts[0]
    elif host in ('youtube.com','www.youtube.com','m.youtube.com','music.youtube.com'):
        vid = parse_qs(p.query).get('v',[''])[0] if p.path == '/watch' else (parts[1] if len(parts)==2 and parts[0] in ('shorts','live','embed') else '')
    else:
        vid = ''
    if not ID.fullmatch(vid):
        raise ValueError('개별 YouTube 영상 URL만 지원합니다.')
    return 'https://www.youtube.com/watch?v='+vid

def parse_vtt(raw, automatic=False, timestamps=False):
    raw = raw.replace('\r\n','\n').replace('\r','\n').lstrip('\ufeff')
    cues = []
    for block in re.split(r'\n[ \t]*\n',raw):
        lines = block.splitlines()
        if not lines or lines[0].startswith(('NOTE','STYLE','REGION')): continue
        pos = next((i for i,l in enumerate(lines) if re.match(r'^\s*(?:\d+:)?\d\d:\d\d[.,]\d+\s+-->',l)),None)
        if pos is None: continue
        time = lines[pos].split('-->')[0].strip()
        cue = []
        for line in lines[pos+1:]:
            line = ' '.join(html.unescape(re.sub(r'<[^>]*>','',line)).split())
            if line: cue.append(line)
        if cue: cues.append((time,cue))
    out=[]; previous=[]
    for time, lines in cues:
        fresh=lines[:]
        if automatic and previous:
            # Remove repeated rolling caption lines only across consecutive cues.
            for k in range(min(len(previous),len(fresh)),0,-1):
                if previous[-k:] == fresh[:k]:
                    fresh=fresh[k:]; break
            if fresh and previous:
                # Partial overlap of at least three words; conservative, not global dedup.
                a=' '.join(previous).split(); b=fresh[0].split()
                for k in range(min(len(a),len(b),40),2,-1):
                    if a[-k:]==b[:k]:
                        fresh[0]=' '.join(b[k:]); break
        previous=lines
        fresh=[x for x in fresh if x]
        if fresh: out.append((f'[{time}] ' if timestamps else '')+' '.join(fresh))
    return '\n'.join(out)

def extract(raw, lang, timestamps):
    url=normalize_url(raw)
    if not LANG.fullmatch(lang): raise ValueError('언어 코드가 잘못되었습니다.')
    if not LOCK.acquire(blocking=False): raise ValueError('다른 영상 처리 중입니다. 잠시 후 다시 실행하세요.')
    try:
        with tempfile.TemporaryDirectory(prefix='yt-sub-') as tmp:
            p=Path(tmp)
            patterns=','.join(re.escape(x) for x in (lang,lang+'-orig'))
            args=[sys.executable,'-m','yt_dlp','--ignore-config','--no-playlist','--skip-download','--write-info-json','--write-subs','--write-auto-subs','--sub-langs',patterns,'--sub-format','vtt','--socket-timeout','25','--retries','2','--extractor-retries','2','--sleep-requests','0.75','--sleep-subtitles','2','-o',str(p/'video.%(ext)s'),'--',url]
            proc=subprocess.run(args,capture_output=True,encoding='utf-8',errors='replace',timeout=180)
            infofile=p/'video.info.json'
            info=json.loads(infofile.read_text(encoding='utf-8')) if infofile.exists() else {}
            manual=info.get('subtitles') or {}; auto=info.get('automatic_captions') or {}
            candidates=[]
            for code in (lang,lang+'-orig'):
                f=p/f'video.{code}.vtt'
                if f.exists():
                    kind='manual' if code in manual else 'auto' if code in auto else 'unknown'
                    candidates.append((0 if kind=='manual' else 1 if code.endswith('-orig') else 2,code,kind,f))
            m={k:info.get(k) for k in ('id','title','channel','uploader','channel_url','upload_date','duration','view_count','like_count','description')}
            m['url']=url; m['input_url']=raw; m['collected_at']=datetime.datetime.now().astimezone().isoformat(timespec='seconds')
            m['available_manual']=sorted(manual); m['available_auto']=sorted(auto)
            warning='\n'.join(x for x in proc.stderr.splitlines() if x.strip())[-2500:]
            for _,code,kind,f in sorted(candidates):
                transcript=parse_vtt(f.read_text(encoding='utf-8-sig',errors='replace'),kind=='auto',timestamps)
                if transcript.strip(): return {'status':'ok','meta':m,'language':code,'kind':kind,'text':transcript,'warning':warning}
            return {'status':'error' if proc.returncode or candidates or not info else 'no_subtitles','meta':m,'error':warning or ('자막 파일이 비어 있거나 해석할 수 없습니다.' if candidates else '요청한 언어의 자막이 없습니다.' if info else '영상 정보를 가져오지 못했습니다.')}
    finally: LOCK.release()

class Handler(BaseHTTPRequestHandler):
    def send_data(self,status,content,ctype):
        self.send_response(status); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(content))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.end_headers(); self.wfile.write(content)
    def send_json(self,status,data): self.send_data(status,json.dumps(data,ensure_ascii=False).encode('utf-8'),'application/json; charset=utf-8')
    def valid_host(self): return self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}'
    def do_GET(self):
        if not self.valid_host(): return self.send_json(403,{'error':'Invalid host'})
        if self.path=='/api/health':
            try: version=importlib.metadata.version('yt-dlp')
            except importlib.metadata.PackageNotFoundError: version=None
            return self.send_json(200,{'version':version})
        if self.path in ('/','/youtube_subtitles.html') and PAGE.exists(): return self.send_data(200,PAGE.read_bytes(),'text/html; charset=utf-8')
        self.send_json(404,{'error':'Not found'})
    def do_POST(self):
        if not self.valid_host() or self.headers.get('Origin')!=f'http://127.0.0.1:{self.server.server_port}' or self.headers.get('Sec-Fetch-Site') not in (None,'same-origin'):
            return self.send_json(403,{'error':'로컬 웹페이지에서만 실행할 수 있습니다.'})
        if self.path!='/api/extract': return self.send_json(404,{'error':'Not found'})
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<=8192 or self.headers.get_content_type()!='application/json': raise ValueError('잘못된 요청입니다.')
            data=json.loads(self.rfile.read(size)); raw=data['url']; lang=data.get('language','ko'); ts=data.get('timestamps',False)
            if not isinstance(raw,str) or not isinstance(lang,str) or not isinstance(ts,bool): raise ValueError('잘못된 요청입니다.')
            self.send_json(200,extract(raw,lang,ts))
        except subprocess.TimeoutExpired: self.send_json(504,{'error':'영상 처리 시간 초과 (180초).'})
        except (ValueError,KeyError,TypeError,AttributeError) as e: self.send_json(400,{'error':str(e)})
        except Exception as e: self.send_json(500,{'error':str(e)})

def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--port',type=int,default=8765); parser.add_argument('--no-browser',action='store_true'); opt=parser.parse_args()
    if not PAGE.exists(): sys.exit(f'HTML 파일을 같은 폴더에 넣으세요: {PAGE}')
    try: importlib.metadata.version('yt-dlp')
    except importlib.metadata.PackageNotFoundError: sys.exit('먼저 실행: python -m pip install -U "yt-dlp[default]"')
    server=ThreadingHTTPServer(('127.0.0.1',opt.port),Handler); url=f'http://127.0.0.1:{server.server_port}/'; print(f'열기: {url} (종료: Ctrl+C)',flush=True)
    if not opt.no_browser: threading.Timer(.4,lambda:webbrowser.open(url)).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
if __name__=='__main__': main()
