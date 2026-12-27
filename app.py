#!/usr/bin/env python3
"""万能视频下载器 Web版 — Render 免费部署。贴链接解析、清晰度多档、无水印、时段、MP3、H.264转码、中英切换。"""
import os, re, json, uuid, shutil, subprocess, tempfile, ipaddress, socket
import urllib.request
from urllib.parse import urlparse, quote
from flask import Flask, request, jsonify, send_file, abort, Response
import yt_dlp
from yt_dlp.utils import download_range_func

app = Flask(__name__)
MAX_MB = int(os.environ.get("MAX_MB", "400"))

def safe_url(u):
    try:
        p = urlparse(u)
        if p.scheme not in ("http", "https") or not p.hostname:
            return False
        host = p.hostname.lower()
        if host in ("localhost",) or host.endswith(".local") or host.endswith(".internal"):
            return False
        try:  # 字面 IP 才查内网；域名 DNS 在部分环境会返回代理保留段，误拦正常站
            ip = ipaddress.ip_address(host)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
                return False
        except ValueError:
            pass
        return True
    except Exception:
        return False

_URL_RE = re.compile(r"https?://[^\s<>\"'，。；：、）】》」』]+", re.I)
# 裸短链/裸域名：v.douyin.com/xxx、b23.tv/xxx、xhslink.com/xxx、youtu.be/xxx 等
_BARE_RE = re.compile(
    r"(?<![\w@./-])((?:[a-z0-9-]+\.)+(?:com|cn|tv|net|org|io|me|cc|be|link|site|app|top|xyz)"
    r"(?:/[^\s<>\"'，。；：、）】》」』]*)?)", re.I)
_TRAIL = ".,;:!?，。；：、）】》」』\"'"

def normalize_url(url):
    """抖音精选/发现等页面带 modal_id 参数时，改写成标准视频链接。"""
    try:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        if host.endswith("douyin.com"):
            m = re.search(r"(?:^|[?&])modal_id=(\d{6,})", p.query or "")
            if m:
                return f"https://www.douyin.com/video/{m.group(1)}"
    except Exception:
        pass
    return url

def extract_url(text):
    """从整段分享文本（抖音口令等）里提取第一个链接；提取不到返回 None。"""
    if not text:
        return None
    text = str(text).strip()
    m = _URL_RE.search(text)
    if m:
        return normalize_url(m.group(0).rstrip(_TRAIL))
    m = _BARE_RE.search(text)
    if m:
        cand = m.group(1).rstrip(_TRAIL)
        # 必须带路径才算链接，避免把 g@O.xs、12/21 这类口令碎片误认
        if "/" in cand and len(cand.split("/", 1)[1]) >= 2:
            return normalize_url("https://" + cand)
    return None

def no_link_error(lang):
    if lang == "en":
        return ("No link found in that text. In Douyin, tap Share → Copy link, "
                "then paste the whole copied text here.")
    return ("没找到链接。抖音里点「分享」→「复制链接」，把复制的整段文字粘贴到这里就行，"
            "不用自己删多余的字。")

def ydl_opts(extra=None):
    o = {"quiet": True, "no_warnings": True, "noplaylist": True,
         "remote_components": ["ejs:npm"], "socket_timeout": 30,
         "extractor_args": {"youtube": {"player_client": ["default"]}}}
    if extra: o.update(extra)
    return o

def parse_time(s):
    if s is None or str(s).strip() == "": return None
    s = str(s).strip().replace("分钟", "").replace("分", "")
    if re.fullmatch(r"\d+(\.\d+)?", s): return float(s) * 60  # 纯数字=分钟
    parts = [float(x) for x in s.split(":")]
    v = 0
    for x in parts: v = v * 60 + x
    return v

@app.route("/")
def index():
    return INDEX_HTML

@app.route("/healthz")
def healthz():
    return "ok"

@app.route("/api/thumb")
def thumb():
    """封面图后端代理：绕过 B站等平台防盗链。"""
    url = request.args.get("u", "")
    if not safe_url(url):
        abort(400)
    host = (urlparse(url).hostname or "").lower()
    referer = "https://www.bilibili.com/" if "hdslb.com" in host or "bilibili" in host else \
              "https://www.douyin.com/" if "douyin" in host or "byteimg" in host else \
              "https://www.youtube.com/" if "ytimg" in host else None
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                             "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"}
    if referer:
        headers["Referer"] = referer
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=15) as r:
            ctype = r.headers.get_content_type() or ""
            if not ctype.startswith("image/"):
                abort(502)
            data = r.read(5 * 1048576 + 1)
        if len(data) > 5 * 1048576:
            abort(502)
    except Exception:
        abort(502)
    resp = Response(data, content_type=ctype)
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp

@app.route("/api/parse", methods=["POST"])
def parse():
    d = request.json or {}
    lang = d.get("lang") or "zh"
    url = extract_url(d.get("url", ""))
    if not url or not safe_url(url):
        return jsonify(error=no_link_error(lang)), 400
    try:
        with yt_dlp.YoutubeDL(ydl_opts()) as y:
            info = y.extract_info(url, download=False)
    except Exception as e:
        if "douyin.com" in url:
            if lang == "en":
                return jsonify(error="Douyin may require login for this video, so the server "
                                     "could not parse it. Try Share → Copy link in the Douyin "
                                     "app and paste that instead, or use the desktop version."), 400
            return jsonify(error="这个抖音视频可能需要登录才能看，服务器解析不到。"
                                 "可以到抖音 App 点「分享」→「复制链接」再粘贴试试，"
                                 "还不行就用桌面版下载。"), 400
        head = "Parse failed: " if lang == "en" else "解析失败："
        return jsonify(error=f"{head}{str(e)[:300]}"), 400
    if info.get("_type") == "playlist" and info.get("entries"):
        info = info["entries"][0]
    heights = {}
    for f in info.get("formats", []):
        h = f.get("height")
        if not h or f.get("vcodec") in (None, "none"): continue
        if "download_addr" in (f.get("format_id") or ""): continue  # 带水印流
        cur = heights.get(h)
        score = (2 if str(f.get("vcodec","")).startswith("avc1") else 0) + (f.get("tbr") or 0) / 10000
        if not cur or score > cur[0]:
            heights[h] = (score, f)
    qualities = [{"height": h, "label": f"{h}p",
                  "size_mb": round((f.get("filesize") or f.get("filesize_approx") or 0) / 1048576, 1) or None}
                 for h, (_, f) in sorted(heights.items(), reverse=True)]
    return jsonify(url=url, title=info.get("title"), uploader=info.get("uploader"),
                   duration=info.get("duration"), thumbnail=info.get("thumbnail"),
                   qualities=qualities)

@app.route("/api/download", methods=["POST"])
def download():
    d = request.json or {}
    lang = d.get("lang") or "zh"
    url = extract_url(d.get("url", ""))
    if not url or not safe_url(url):
        return jsonify(error=no_link_error(lang)), 400
    audio = d.get("audio")  # "mp3" / "m4a" / None
    height = d.get("height")
    try:
        start = parse_time(d.get("start")) or 0
        end = parse_time(d.get("end"))
    except Exception:
        return jsonify(error="Bad time format" if lang=="en" else "时间格式不对"), 400
    if end is not None and end <= start:
        return jsonify(error="End must be after start" if lang=="en" else "结束时间必须大于开始"), 400
    tmp = tempfile.mkdtemp(prefix="udw-")
    try:
        if audio:
            fmt = "bestaudio/best"
            pp = [{"key": "FFmpegExtractAudio", "preferredcodec": audio, "preferredquality": "192"}]
        else:
            h = int(height) if height else 2160
            fmt = (f"bv*[height<={h}][vcodec^=avc1]+ba[acodec^=mp4a]/"
                   f"bv*[height<={h}][vcodec^=avc1]+ba/bv*[height<={h}]+ba/b[height<={h}]/b")
            pp = []
        opts = ydl_opts({"format": fmt, "outtmpl": os.path.join(tmp, "%(title).80s.%(ext)s"),
                         "merge_output_format": "mp4", "postprocessors": pp,
                         "max_filesize": MAX_MB * 1048576, "noprogress": True})
        segmented = bool(start or end)
        if segmented:
            opts["download_ranges"] = download_range_func(None, [(start, end)])
            opts["force_keyframes_at_cuts"] = True
        try:
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(url, download=True)
        except Exception:
            if not segmented:
                raise
            # B站等 DASH 流片段直下会让 ffmpeg 报错：整段下载后本地裁剪
            for f in os.listdir(tmp):
                os.remove(os.path.join(tmp, f))
            opts.pop("download_ranges", None); opts.pop("force_keyframes_at_cuts", None)
            with yt_dlp.YoutubeDL(opts) as y:
                info = y.extract_info(url, download=True)
            full = [os.path.join(tmp, f) for f in os.listdir(tmp)
                    if not f.endswith((".part", ".ytdl"))]
            src = max(full, key=os.path.getsize)
            ext = os.path.splitext(src)[1] or ".mp4"
            dst = os.path.join(tmp, "clip" + ext)
            cmd = ["ffmpeg", "-y", "-ss", str(start), "-i", src]
            if end is not None:
                cmd += ["-t", str(end - start)]
            if audio:
                cmd += ["-c", "copy", dst]
            else:
                cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
                        "-crf", "20", "-c:a", "aac", dst]
            subprocess.run(cmd, capture_output=True, timeout=1800, check=True)
            os.remove(src)
        # 后处理后扩展名可能变化，找实际文件
        files = [os.path.join(tmp, f) for f in os.listdir(tmp)
                 if not f.endswith((".part", ".ytdl"))]
        if not files:
            return jsonify(error="Download failed or file too large" if lang=="en" else "下载失败或文件超过上限"), 400
        path = max(files, key=os.path.getsize)
        if not audio:
            path = ensure_h264(path, tmp)
        name = os.path.basename(path)
        resp = send_file(path, as_attachment=True, download_name=name)
        resp.call_on_close(lambda: shutil.rmtree(tmp, ignore_errors=True))
        return resp
    except Exception as e:
        shutil.rmtree(tmp, ignore_errors=True)
        head="Download failed: " if lang=="en" else "下载失败："
        return jsonify(error=f"{head}{str(e)[:300]}"), 400

def ensure_h264(path, tmp):
    """非 H.264 自动转码为通用 MP4，下载即播。"""
    try:
        out = subprocess.run(["ffprobe", "-v", "quiet", "-select_streams", "v:0",
                              "-show_entries", "stream=codec_name", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        if out == "h264" and path.lower().endswith(".mp4"):
            return path
        dst = os.path.join(tmp, os.path.splitext(os.path.basename(path))[0] + ".mp4")
        if os.path.abspath(dst) == os.path.abspath(path):
            dst = os.path.join(tmp, "converted.mp4")
        cmd = ["ffmpeg", "-y", "-i", path]
        if out == "h264":
            cmd += ["-c:v", "copy"]
        else:
            cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20"]
        cmd += ["-c:a", "aac", "-movflags", "+faststart", dst]
        subprocess.run(cmd, capture_output=True, timeout=1800, check=True)
        if os.path.exists(dst) and os.path.getsize(dst) > 0:
            if dst != path: os.remove(path)
            return dst
    except Exception:
        pass
    return path

INDEX_HTML = r"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>万能视频下载器</title><style>
*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,"PingFang SC","Microsoft YaHei",sans-serif;
background:linear-gradient(135deg,#0f0c29,#302b63,#24243e);color:#fff;min-height:100vh}
.wrap{max-width:760px;margin:0 auto;padding:28px 18px 60px}
.bar{height:6px;border-radius:3px;background:linear-gradient(90deg,#ff416c,#ff4b2b,#8e2de2)}
h1{font-size:30px;margin:18px 0 6px}.sub{opacity:.75;margin-bottom:22px}
.top{display:flex;justify-content:space-between;align-items:center}
select,input{background:rgba(255,255,255,.1);color:#fff;border:1px solid rgba(255,255,255,.25);
border-radius:10px;padding:12px;font-size:16px;outline:none}input:focus,select:focus{border-color:#ff416c}
#url{width:100%}button{background:linear-gradient(90deg,#ff416c,#ff4b2b);color:#fff;border:0;
border-radius:10px;padding:12px 22px;font-size:16px;cursor:pointer}button:hover{filter:brightness(1.15)}
button:disabled{opacity:.5}.row{display:flex;gap:10px;margin-top:14px;flex-wrap:wrap;align-items:center}
.card{background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.15);border-radius:16px;
padding:18px;margin-top:20px;display:none}img{max-width:100%;border-radius:12px}
.q{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}.q button{background:rgba(255,255,255,.12)}
.q button.on{background:linear-gradient(90deg,#8e2de2,#ff416c)}
#msg{margin-top:16px;white-space:pre-wrap;opacity:.9}.small{font-size:13px;opacity:.65;margin-top:24px}
label{opacity:.85}.time{width:110px}</style></head><body><div class="wrap">
<div class="bar"></div><div class="top"><h1 data-zh="万能视频下载器" data-en="Universal Video Downloader">万能视频下载器</h1>
<select id="lang"><option value="zh">中文</option><option value="en">English</option></select></div>
<div class="sub" data-zh="1000+ 网站 · 无水印 · 清晰度多档 · 自定义时段 · 下载即播" data-en="1000+ sites · No watermark · Multi-quality · Custom clips · Plays instantly">1000+ 网站 · 无水印 · 清晰度多档 · 自定义时段 · 下载即播</div>
<input id="url" placeholder="贴视频链接 / Paste video link">
<div class="row"><button id="parse" data-zh="解析视频" data-en="Parse">解析视频</button></div>
<div class="card" id="card"><img id="thumb" referrerpolicy="no-referrer" alt=""><h3 id="title"></h3><div id="meta"></div>
<div class="q" id="qualities"></div>
<div class="row"><label data-zh="时段：从" data-en="Clip: from">时段：从</label>
<input class="time" id="start" placeholder="0"><label data-zh="到" data-en="to">到</label>
<input class="time" id="end" placeholder="59">
<span class="small" data-zh="纯数字=分钟，留空=到结尾" data-en="Number = minutes, blank = to end">纯数字=分钟，留空=到结尾</span></div>
<div class="row"><button id="dl" data-zh="开始下载" data-en="Download">开始下载</button></div></div>
<div id="msg"></div>
<div class="small" data-zh="仅供个人学习，请只下载自己有权保存的内容。免费服务器单文件上限 400MB，首次打开可能要等约1分钟唤醒。" data-en="For personal learning only; download only content you have rights to. Free server limit 400MB; first load may take ~1 min to wake.">仅供个人学习，请只下载自己有权保存的内容。免费服务器单文件上限 400MB，首次打开可能要等约1分钟唤醒。</div>
</div><script>
let lang=localStorage.getItem('lang')||'zh',sel=null,info=null;
const $=id=>document.getElementById(id);
function applyLang(){document.querySelectorAll('[data-zh]').forEach(e=>e.textContent=e.dataset[lang]);
$('lang').value=lang;localStorage.setItem('lang',lang);document.title=lang=='zh'?'万能视频下载器':'Universal Video Downloader';
$('url').placeholder=lang=='zh'?'贴视频链接，或抖音分享复制的整段文字':'Paste a video link, or the whole copied share text';}
$('lang').onchange=e=>{lang=e.target.value;applyLang();renderQ();};applyLang();
function msg(t){$('msg').textContent=t;}
$('parse').onclick=async()=>{msg(lang=='zh'?'解析中…':'Parsing…');$('parse').disabled=true;
 try{let r=await fetch('/api/parse',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({url:$('url').value,lang:lang})});info=await r.json();
 if(info.error)throw info.error;
 if(info.url)$('url').value=info.url;
 $('card').style.display='block';
 let th=$('thumb');
 if(info.thumbnail){th.style.display='';th.onerror=()=>{th.style.display='none';};
  th.src='/api/thumb?u='+encodeURIComponent(info.thumbnail);}
 else th.style.display='none';
 $('title').textContent=info.title||'';
 $('meta').textContent=(info.uploader||'')+' · '+Math.round((info.duration||0)/60)+' min';
 sel=info.qualities[0]?{height:info.qualities[0].height}:null;renderQ();msg('');
 }catch(e){msg(''+e);} $('parse').disabled=false;};
function renderQ(){if(!info)return;let q=$('qualities');q.innerHTML='';
 info.qualities.forEach(x=>{let b=document.createElement('button');
  b.textContent=x.label+(x.size_mb?' · '+x.size_mb+'MB':'');
  if(sel&&sel.height==x.height)b.className='on';
  b.onclick=()=>{sel={height:x.height};renderQ();};q.appendChild(b);});
 ['mp3','m4a'].forEach(a=>{let b=document.createElement('button');
  b.textContent=(lang=='zh'?'仅音频 ':'Audio only ')+a.toUpperCase();
  if(sel&&sel.audio==a)b.className='on';
  b.onclick=()=>{sel={audio:a};renderQ();};q.appendChild(b);});}
$('dl').onclick=async()=>{msg(lang=='zh'?'下载中，大文件请耐心等…':'Downloading, please wait…');$('dl').disabled=true;
 try{let r=await fetch('/api/download',{method:'POST',headers:{'Content-Type':'application/json'},
 body:JSON.stringify({url:$('url').value,lang:lang,height:sel&&sel.height,audio:sel&&sel.audio,
 start:$('start').value,end:$('end').value})});
 if(!r.ok){let j=await r.json().catch(()=>({}));throw j.error||r.status;}
 let blob=await r.blob();let a=document.createElement('a');
 let cd=r.headers.get('Content-Disposition')||'';
 let m=cd.match(/filename\*=UTF-8''([^;]+)/)||cd.match(/filename="?([^";]+)/);
 a.download=m?decodeURIComponent(m[1]):'video.mp4';
 a.href=URL.createObjectURL(blob);a.click();
 msg(lang=='zh'?'下载完成，苹果手机在「文件」App 里查看，可存到相册。':'Done. On iPhone, find it in Files app.');
 }catch(e){msg(''+e);} $('dl').disabled=false;};
</script></body></html>"""

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")))
