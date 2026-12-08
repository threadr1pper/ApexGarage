from __future__ import annotations
import hashlib, json, os, re, secrets, sqlite3, zipfile, io
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request, Form, UploadFile, File, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware
from itsdangerous import URLSafeSerializer, BadSignature
from PIL import Image, ImageDraw, ImageFont, ImageFilter

BASE = Path(__file__).resolve().parent
DB = BASE / 'mods.db'
UPLOADS = BASE / 'uploads'
IMAGES = UPLOADS / 'images'
MODFILES = UPLOADS / 'mods'
for folder in (IMAGES, MODFILES): folder.mkdir(parents=True, exist_ok=True)
SECRET = os.environ.get('BEAMNG_SECRET_KEY', 'change-this-secret-key-before-public-deployment-' + secrets.token_hex(12))
ADMIN_LOGIN = 'unknown'
DEFAULT_PASSWORD = '11212279aa@'
CATEGORIES = ['Автомобили', 'Карты', 'Скрипты и оптимизация', 'Графика', 'Тюнинг и детали', 'Звуки']
MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_MOD_BYTES = 512 * 1024 * 1024
ALLOWED_IMAGE = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/webp': '.webp'}

app = FastAPI(title='Apex Garage — BeamNG Mods')
app.add_middleware(SessionMiddleware, secret_key=SECRET, session_cookie='apex_session', max_age=60*60*24*14, same_site='lax', https_only=os.environ.get('COOKIE_SECURE', '0') == '1')
app.mount('/static', StaticFiles(directory=BASE / 'static'), name='static')
app.mount('/uploads', StaticFiles(directory=UPLOADS), name='uploads')
templates = Jinja2Templates(directory=BASE / 'templates')


def now(): return datetime.now(timezone.utc).isoformat(timespec='seconds')
def db_conn():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    return conn

def sha(password: str) -> str: return hashlib.sha256(password.encode('utf-8')).hexdigest()
def is_admin(request: Request) -> bool: return request.session.get('user') == ADMIN_LOGIN

def create_cover(title: str, subtitle: str, path: Path, palette: tuple):
    w,h=1200,720
    im=Image.new('RGB',(w,h),palette[0]); px=im.load()
    for y in range(h):
        for x in range(w):
            glow=max(0,1-(((x-w*.76)/(w*.9))**2+((y-h*.25)/(h*.8))**2)**.5)
            px[x,y]=tuple(min(255,int(palette[0][i]*(1-glow*.65)+palette[1][i]*glow*.65)) for i in range(3))
    draw=ImageDraw.Draw(im,'RGBA')
    # speed-line geometry, road and subtle technical texture
    for i in range(12):
        y=70+i*58
        draw.line((0,y,520,y-90), fill=(255,255,255,14), width=2)
    draw.polygon([(480,720),(775,360),(1010,360),(1200,565),(1200,720)], fill=(6,8,12,150))
    draw.line((630,720,845,360),fill=(255,102,0,175),width=5)
    draw.line((680,720,885,360),fill=(255,255,255,40),width=2)
    # angular abstract vehicle silhouette
    draw.polygon([(610,500),(700,445),(785,430),(850,380),(965,383),(1035,430),(1120,450),(1160,490),(1140,515),(650,525)], fill=(15,18,24,235), outline=(255,118,25,230))
    draw.polygon([(810,435),(865,395),(955,398),(1005,435)], fill=(90,120,138,130))
    for cx in (760,1060):
        draw.ellipse((cx-40,490,cx+40,570),fill=(5,6,9,255),outline=(255,102,0,240),width=5)
        draw.ellipse((cx-16,514,cx+16,546),fill=(115,124,132,255))
    # grid overlay and title
    for x in range(0,w,80): draw.line((x,0,x,h),fill=(255,255,255,7),width=1)
    for y in range(0,h,80): draw.line((0,y,w,y),fill=(255,255,255,7),width=1)
    try: font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',58); small=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',22)
    except OSError: font=ImageFont.load_default(); small=ImageFont.load_default()
    draw.rounded_rectangle((64,65,240,108),radius=8,fill=(255,102,0,235))
    draw.text((82,75),'APEX  /  MODS',font=small,fill=(255,255,255,255))
    # wrap title safely
    words=title.upper().split(); lines=[]; line=''
    for word in words:
        trial=(line+' '+word).strip()
        if draw.textbbox((0,0),trial,font=font)[2] > 690 and line: lines.append(line); line=word
        else: line=trial
    if line: lines.append(line)
    y=280
    for text in lines[:2]: draw.text((64,y),text,font=font,fill=(248,249,251,255),stroke_width=1,stroke_fill=(0,0,0,100)); y+=72
    draw.text((68,y+14),subtitle[:60],font=small,fill=(197,203,213,255))
    im.save(path, quality=91)

def init_db():
    with db_conn() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS admins (username TEXT PRIMARY KEY, password_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS mods (
          id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL, category TEXT NOT NULL,
          game_version TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '', description TEXT NOT NULL,
          cover TEXT NOT NULL, gallery TEXT NOT NULL DEFAULT '[]', source TEXT NOT NULL,
          file_path TEXT, external_url TEXT, size_mb REAL NOT NULL DEFAULT 0,
          downloads INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ratings (id INTEGER PRIMARY KEY AUTOINCREMENT, mod_id INTEGER NOT NULL REFERENCES mods(id) ON DELETE CASCADE, visitor_hash TEXT NOT NULL, score INTEGER NOT NULL CHECK(score BETWEEN 1 AND 5), UNIQUE(mod_id,visitor_hash));
        CREATE TABLE IF NOT EXISTS comments (id INTEGER PRIMARY KEY AUTOINCREMENT, mod_id INTEGER NOT NULL REFERENCES mods(id) ON DELETE CASCADE, author TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, contact TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new', reply TEXT, created_at TEXT NOT NULL);
        ''')
        c.execute('INSERT OR IGNORE INTO admins(username,password_hash) VALUES(?,?)',(ADMIN_LOGIN,sha(DEFAULT_PASSWORD)))
        if c.execute('SELECT COUNT(*) FROM mods').fetchone()[0] == 0:
            demos=[
                ('Kestrel XR-9','Автомобили','0.38+','спорткар, дрифт, реалистичная физика','Точный заднеприводный спорткар для скоростных заездов и контролируемого дрифта. Детализированный салон, рабочая приборная панель и несколько конфигураций подвески.\n\nОсобенности:\n• Адаптивная подвеска и 6 конфигураций\n• Детализированный интерьер\n• Поддержка актуальной версии игры', 'ZIP', 'kestrel_demo.zip', None, 86.4, (20,35,48)),
                ('Alpine Pass — Rally Edition','Карты','0.37+','карта, ралли, горы, асфальт','Трасса высокогорного ралли с серпантинами, быстрыми связками поворотов и грунтовыми ответвлениями. Идеальна для теста подвески и длинных заездов.\n\nВключает несколько погодных сценариев и точки старта для свободного режима.', 'ModsFire', None, 'https://modsfire.com/alpine-pass-demo', 742.0, (28,42,37)),
                ('Apex Visuals: Night Run','Графика','0.38+','графика, ночь, освещение, пресет','Кинематографичный пресет ночного освещения: глубокие тени, выразительные блики и сбалансированная цветовая температура. Создан для скриншотов и ночных поездок.', 'ModsFire', None, 'https://modsfire.com/apex-visuals-demo', 24.8, (47,27,39)),
            ]
            for title,cat,ver,tags,desc,source,file_name,url,size,palette in demos:
                slug=re.sub(r'[^a-z0-9]+','-',title.lower()).strip('-')
                cover_path=IMAGES/f'demo-{slug}.jpg'
                create_cover(title, 'BEAMNG.DRIVE  •  COMMUNITY GARAGE', cover_path, (palette,(255,102,0)))
                rel=f'images/{cover_path.name}'
                file_rel=None
                if file_name:
                    zpath=MODFILES/file_name
                    with zipfile.ZipFile(zpath,'w',zipfile.ZIP_DEFLATED) as z:
                        z.writestr('README.txt',f'{title}\nДемонстрационный архив портала. Замените этот файл на настоящий мод перед публикацией.\n')
                    file_rel=f'mods/{file_name}'
                    size=round(zpath.stat().st_size/1024/1024,2)
                c.execute('INSERT INTO mods(title,category,game_version,tags,description,cover,gallery,source,file_path,external_url,size_mb,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                  (title,cat,ver,tags,desc,rel,json.dumps([rel]),source,file_rel,url,size,now()))
        c.commit()

init_db()


def render(request: Request, name: str, **ctx):
    unread = 0
    if is_admin(request):
        with db_conn() as c: unread = c.execute("SELECT COUNT(*) FROM messages WHERE status='new'").fetchone()[0]
    return templates.TemplateResponse(request=request, name=name, context={'request':request,'is_admin':is_admin(request),'unread_count':unread,'categories':CATEGORIES,**ctx})
def mod_dict(row, conn=None):
    d=dict(row); d['gallery_list']=json.loads(d.get('gallery') or '[]')
    if conn:
        r=conn.execute('SELECT AVG(score) avg,COUNT(*) count FROM ratings WHERE mod_id=?',(d['id'],)).fetchone()
        d['rating']=round(r['avg'] or 0,1); d['rating_count']=r['count']
    else: d['rating']=0; d['rating_count']=0
    return d
def get_mod_or_404(mid):
    with db_conn() as c: row=c.execute('SELECT * FROM mods WHERE id=?',(mid,)).fetchone()
    if not row: raise HTTPException(404,'Мод не найден')
    return dict(row)
def valid_modsfire(url):
    try:
        p=urlparse(url.strip())
        return p.scheme=='https' and (p.hostname or '').lower() in {'modsfire.com','www.modsfire.com'} and bool(p.path and p.path != '/')
    except Exception: return False

def safe_filename(name):
    ext=Path(name or '').suffix.lower()
    if ext not in {'.zip'}: raise HTTPException(400,'Разрешены только ZIP-файлы')
    return secrets.token_hex(12)+ext
async def save_upload(upload: UploadFile, folder: Path, max_bytes: int, image=False):
    if not upload or not upload.filename: return None
    if image and upload.content_type not in ALLOWED_IMAGE: raise HTTPException(400,'Изображение должно быть JPG, PNG или WebP')
    name=safe_filename(upload.filename) if not image else secrets.token_hex(12)+ALLOWED_IMAGE[upload.content_type]
    path=folder/name
    size=0
    with path.open('wb') as f:
        while True:
            chunk=await upload.read(1024*1024)
            if not chunk: break
            size+=len(chunk)
            if size>max_bytes:
                f.close(); path.unlink(missing_ok=True); raise HTTPException(413,'Файл слишком большой')
            f.write(chunk)
    if size==0: path.unlink(missing_ok=True); raise HTTPException(400,'Пустой файл')
    if image:
        try:
            with Image.open(path) as im: im.verify()
        except Exception: path.unlink(missing_ok=True); raise HTTPException(400,'Файл не является корректным изображением')
    return (path, size)

def require_admin(request):
    if not is_admin(request): raise HTTPException(403,'Требуется вход администратора')

@app.get('/', response_class=HTMLResponse)
def home(request: Request, q: str='', category: str='', sort: str='fresh'):
    with db_conn() as c:
        rows=c.execute('''SELECT m.*,COALESCE(AVG(r.score),0) rating,COUNT(r.id) rating_count FROM mods m LEFT JOIN ratings r ON r.mod_id=m.id
          WHERE (?='' OR m.title LIKE ? OR m.tags LIKE ?) AND (?='' OR m.category=?) GROUP BY m.id
          ORDER BY CASE WHEN ?='downloads' THEN m.downloads END DESC, CASE WHEN ?='rating' THEN rating END DESC, m.created_at DESC''',
          (q,f'%{q}%',f'%{q}%',category,category,sort,sort)).fetchall()
        mods=[]
        for row in rows:
            x=dict(row); x['gallery_list']=json.loads(x['gallery'] or '[]'); x['rating']=round(x['rating'] or 0,1); mods.append(x)
        total=c.execute('SELECT COUNT(*) FROM mods').fetchone()[0]
        downloads=c.execute('SELECT COALESCE(SUM(downloads),0) FROM mods').fetchone()[0]
        popular=c.execute('SELECT category,COUNT(*) n FROM mods GROUP BY category ORDER BY n DESC,category LIMIT 1').fetchone()
    return render(request,'index.html',mods=mods,total=total,downloads=downloads,popular=popular['category'] if popular else '—',q=q,active_category=category,sort=sort)

@app.get('/api/mods')
def api_mods(q: str='', category: str='', sort: str='fresh'):
    if sort not in {'fresh','downloads','rating'}: sort='fresh'
    with db_conn() as c:
        rows=c.execute('''SELECT m.*,COALESCE(AVG(r.score),0) rating,COUNT(r.id) rating_count FROM mods m LEFT JOIN ratings r ON r.mod_id=m.id WHERE (?='' OR m.title LIKE ? OR m.tags LIKE ?) AND (?='' OR m.category=?) GROUP BY m.id ORDER BY CASE WHEN ?='downloads' THEN m.downloads END DESC,CASE WHEN ?='rating' THEN rating END DESC,m.created_at DESC''',(q,f'%{q}%',f'%{q}%',category,category,sort,sort)).fetchall()
        return [dict(r) for r in rows]

@app.get('/login',response_class=HTMLResponse)
def login_page(request:Request, next: str='/admin'):
    if is_admin(request): return RedirectResponse('/admin',303)
    return render(request,'login.html',error=None,next=next)
@app.post('/login')
async def login(request:Request, username:str=Form(...), password:str=Form(...), next:str=Form('/admin')):
    with db_conn() as c: row=c.execute('SELECT password_hash FROM admins WHERE username=?',(username.strip(),)).fetchone()
    if not row or not secrets.compare_digest(row['password_hash'],sha(password)):
        return render(request,'login.html',error='Неверный логин или пароль',next=next)
    request.session.clear(); request.session['user']=ADMIN_LOGIN
    return RedirectResponse(next if next.startswith('/') and not next.startswith('//') else '/admin',303)
@app.post('/logout')
def logout(request:Request):
    request.session.clear(); return RedirectResponse('/',303)

@app.get('/mod/{mid}',response_class=HTMLResponse)
def mod_page(request:Request,mid:int):
    with db_conn() as c:
        row=c.execute('SELECT m.*,COALESCE(AVG(r.score),0) rating,COUNT(r.id) rating_count FROM mods m LEFT JOIN ratings r ON r.mod_id=m.id WHERE m.id=? GROUP BY m.id',(mid,)).fetchone()
        if not row: raise HTTPException(404,'Мод не найден')
        mod=dict(row); mod['gallery_list']=json.loads(mod['gallery'] or '[]'); mod['rating']=round(mod['rating'] or 0,1)
        comments=c.execute('SELECT * FROM comments WHERE mod_id=? ORDER BY id DESC',(mid,)).fetchall()
    return render(request,'detail.html',mod=mod,comments=comments)
@app.get('/download/{mid}')
def download(mid:int):
    with db_conn() as c:
        row=c.execute('SELECT * FROM mods WHERE id=?',(mid,)).fetchone()
        if not row: raise HTTPException(404,'Мод не найден')
        c.execute('UPDATE mods SET downloads=downloads+1 WHERE id=?',(mid,)); c.commit()
    if row['source']=='ModsFire': return RedirectResponse(row['external_url'],302)
    file=UPLOADS/row['file_path']
    if not file.is_file() or not file.resolve().is_relative_to(MODFILES.resolve()): raise HTTPException(404,'Файл недоступен')
    return FileResponse(file,filename=file.name,media_type='application/zip')
@app.post('/mod/{mid}/rate')
def rate(mid:int,request:Request,score:int=Form(...)):
    if score<1 or score>5: raise HTTPException(400,'Оценка должна быть от 1 до 5')
    raw=request.cookies.get('apex_visitor')
    signer=URLSafeSerializer(SECRET,salt='rating-visitor')
    try: visitor=signer.loads(raw) if raw else None
    except BadSignature: visitor=None
    if not visitor: visitor=secrets.token_urlsafe(24)
    with db_conn() as c:
        if not c.execute('SELECT 1 FROM mods WHERE id=?',(mid,)).fetchone(): raise HTTPException(404,'Мод не найден')
        c.execute('INSERT INTO ratings(mod_id,visitor_hash,score) VALUES(?,?,?) ON CONFLICT(mod_id,visitor_hash) DO UPDATE SET score=excluded.score',(mid,hashlib.sha256(visitor.encode()).hexdigest(),score)); c.commit()
    response=RedirectResponse(f'/mod/{mid}#rating',303); response.set_cookie('apex_visitor',signer.dumps(visitor),httponly=True,samesite='lax',max_age=31536000,secure=os.environ.get('COOKIE_SECURE','0')=='1'); return response
@app.post('/mod/{mid}/comment')
def comment(mid:int,author:str=Form(...),body:str=Form(...)):
    author=author.strip()[:48]; body=body.strip()[:2000]
    if not author or not body: raise HTTPException(400,'Заполните имя и комментарий')
    with db_conn() as c:
        if not c.execute('SELECT 1 FROM mods WHERE id=?',(mid,)).fetchone(): raise HTTPException(404,'Мод не найден')
        c.execute('INSERT INTO comments(mod_id,author,body,created_at) VALUES(?,?,?,?)',(mid,author,body,now())); c.commit()
    return RedirectResponse(f'/mod/{mid}#comments',303)

@app.post('/contact')
def contact(name:str=Form(...),contact:str=Form(...),subject:str=Form(...),body:str=Form(...)):
    vals=[name.strip()[:80],contact.strip()[:160],subject.strip()[:140],body.strip()[:4000]]
    if not all(vals): raise HTTPException(400,'Заполните все поля')
    with db_conn() as c: c.execute('INSERT INTO messages(name,contact,subject,body,created_at) VALUES(?,?,?,?,?)',(*vals,now())); c.commit()
    return RedirectResponse('/?message_sent=1',303)

@app.get('/admin',response_class=HTMLResponse)
def admin_page(request:Request,tab:str='overview',filter:str='all'):
    require_admin(request)
    with db_conn() as c:
        mods=[dict(x) for x in c.execute('SELECT * FROM mods ORDER BY created_at DESC').fetchall()]
        total=c.execute('SELECT COUNT(*) FROM mods').fetchone()[0]; dls=c.execute('SELECT COALESCE(SUM(downloads),0) FROM mods').fetchone()[0]
        new_count=c.execute("SELECT COUNT(*) FROM messages WHERE status='new'").fetchone()[0]
        where="WHERE status='new'" if filter=='new' else "WHERE status='read'" if filter=='read' else ''
        messages=[dict(x) for x in c.execute(f'SELECT * FROM messages {where} ORDER BY id DESC').fetchall()]
    return render(request,'admin.html',mods=mods,messages=messages,total=total,dls=dls,new_count=new_count,tab=tab,filter=filter)
@app.post('/admin/mods')
async def create_mod(request:Request,title:str=Form(...),category:str=Form(...),game_version:str=Form(...),tags:str=Form(''),description:str=Form(...),source:str=Form(...),external_url:str=Form(''),external_size:float=Form(0),cover:UploadFile=File(...),gallery:list[UploadFile]=File(default=[]),modfile:UploadFile|None=File(default=None)):
    require_admin(request)
    title=title.strip()[:120]; description=description.strip()[:12000]
    if not title or category not in CATEGORIES or source not in {'ZIP','ModsFire'} or not game_version.strip() or not description: raise HTTPException(400,'Проверьте обязательные поля')
    cover_saved=await save_upload(cover,IMAGES,MAX_IMAGE_BYTES,True)
    imgs=[cover_saved[0].relative_to(UPLOADS).as_posix()]
    if len(gallery)>5: raise HTTPException(400,'Можно загрузить не более пяти дополнительных изображений')
    for f in gallery:
        if f.filename:
            saved=await save_upload(f,IMAGES,MAX_IMAGE_BYTES,True); imgs.append(saved[0].relative_to(UPLOADS).as_posix())
    file_rel=None; url=None; size=0
    if source=='ZIP':
        if not modfile or not modfile.filename: raise HTTPException(400,'Добавьте ZIP-файл мода')
        saved=await save_upload(modfile,MODFILES,MAX_MOD_BYTES); file_rel=saved[0].relative_to(UPLOADS).as_posix(); size=round(saved[1]/1024/1024,2)
    else:
        url=external_url.strip()
        if not valid_modsfire(url): raise HTTPException(400,'Укажите корректную HTTPS-ссылку на modsfire.com')
        if external_size<0 or external_size>100000: raise HTTPException(400,'Некорректный размер')
        size=external_size
    with db_conn() as c:
        c.execute('INSERT INTO mods(title,category,game_version,tags,description,cover,gallery,source,file_path,external_url,size_mb,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(title,category,game_version.strip()[:30],tags[:500],description,imgs[0],json.dumps(imgs),source,file_rel,url,size,now())); c.commit()
    return RedirectResponse('/admin?tab=mods&created=1',303)
@app.get('/admin/mod/{mid}/edit',response_class=HTMLResponse)
def edit_page(request:Request,mid:int):
    require_admin(request); mod=get_mod_or_404(mid); return render(request,'edit.html',mod=mod)
@app.post('/admin/mod/{mid}/edit')
async def edit_mod(request:Request,mid:int,title:str=Form(...),category:str=Form(...),game_version:str=Form(...),tags:str=Form(''),description:str=Form(...),source:str=Form(...),external_url:str=Form(''),external_size:float=Form(0),cover:UploadFile|None=File(default=None),gallery:list[UploadFile]=File(default=[]),modfile:UploadFile|None=File(default=None)):
    require_admin(request); old=get_mod_or_404(mid)
    if category not in CATEGORIES or source not in {'ZIP','ModsFire'}: raise HTTPException(400,'Некорректные данные')
    imgs=json.loads(old['gallery'] or '[]')
    if cover and cover.filename:
        saved=await save_upload(cover,IMAGES,MAX_IMAGE_BYTES,True); imgs[0]=saved[0].relative_to(UPLOADS).as_posix()
    for f in gallery:
        if f.filename:
            if len(imgs)>=6: raise HTTPException(400,'Максимум шесть изображений вместе с обложкой')
            saved=await save_upload(f,IMAGES,MAX_IMAGE_BYTES,True); imgs.append(saved[0].relative_to(UPLOADS).as_posix())
    file_rel=old['file_path']; url=old['external_url']; size=old['size_mb']
    if source=='ZIP':
        if modfile and modfile.filename:
            saved=await save_upload(modfile,MODFILES,MAX_MOD_BYTES); file_rel=saved[0].relative_to(UPLOADS).as_posix(); size=round(saved[1]/1024/1024,2)
        if not file_rel: raise HTTPException(400,'Для ZIP-источника нужен файл')
        url=None
    else:
        url=external_url.strip()
        if not valid_modsfire(url): raise HTTPException(400,'Укажите корректную HTTPS-ссылку на modsfire.com')
        if external_size<0 or external_size>100000: raise HTTPException(400,'Некорректный размер')
        size=external_size; file_rel=None
    with db_conn() as c:
        c.execute('UPDATE mods SET title=?,category=?,game_version=?,tags=?,description=?,cover=?,gallery=?,source=?,file_path=?,external_url=?,size_mb=? WHERE id=?',(title.strip()[:120],category,game_version.strip()[:30],tags[:500],description.strip()[:12000],imgs[0],json.dumps(imgs),source,file_rel,url,size,mid)); c.commit()
    if old['file_path'] and old['file_path'] != file_rel:
        stale=(UPLOADS/old['file_path']).resolve()
        if stale.is_relative_to(MODFILES.resolve()): stale.unlink(missing_ok=True)
    return RedirectResponse(f'/mod/{mid}',303)
@app.post('/admin/mod/{mid}/delete')
def delete_mod(request:Request,mid:int):
    require_admin(request)
    with db_conn() as c:
        row=c.execute('SELECT * FROM mods WHERE id=?',(mid,)).fetchone()
        if not row: raise HTTPException(404,'Мод не найден')
        # Uploaded assets are removed only if no other mod references them.
        paths=set(json.loads(row['gallery'] or '[]'))
        if row['file_path']: paths.add(row['file_path'])
        c.execute('DELETE FROM mods WHERE id=?',(mid,)); c.commit()
        for rel in paths:
            refs=c.execute('SELECT COUNT(*) FROM mods WHERE cover=? OR gallery LIKE ? OR file_path=?',(rel,f'%{rel}%',rel)).fetchone()[0]
            if not refs:
                p=(UPLOADS/rel).resolve()
                if p.is_relative_to(UPLOADS.resolve()): p.unlink(missing_ok=True)
    return RedirectResponse('/admin?tab=mods',303)
@app.post('/admin/comment/{cid}/delete')
def delete_comment(request:Request,cid:int):
    require_admin(request)
    with db_conn() as c: c.execute('DELETE FROM comments WHERE id=?',(cid,)); c.commit()
    return RedirectResponse(request.headers.get('referer','/admin'),303)
@app.post('/admin/message/{mid}/status')
def message_status(request:Request,mid:int,status:str=Form(...)):
    require_admin(request)
    if status not in {'new','read'}: raise HTTPException(400,'Некорректный статус')
    with db_conn() as c: c.execute('UPDATE messages SET status=? WHERE id=?',(status,mid)); c.commit()
    return RedirectResponse('/admin?tab=messages',303)
@app.post('/admin/message/{mid}/reply')
def message_reply(request:Request,mid:int,reply:str=Form(...)):
    require_admin(request); reply=reply.strip()[:4000]
    with db_conn() as c: c.execute("UPDATE messages SET reply=?,status='read' WHERE id=?",(reply,mid)); c.commit()
    return RedirectResponse('/admin?tab=messages',303)
@app.post('/admin/message/{mid}/delete')
def delete_message(request:Request,mid:int):
    require_admin(request)
    with db_conn() as c: c.execute('DELETE FROM messages WHERE id=?',(mid,)); c.commit()
    return RedirectResponse('/admin?tab=messages',303)
@app.post('/admin/password')
def change_password(request:Request,current:str=Form(...),new_password:str=Form(...),confirm:str=Form(...)):
    require_admin(request)
    if len(new_password)<10 or new_password!=confirm: raise HTTPException(400,'Новый пароль должен быть не короче 10 символов и совпадать с подтверждением')
    with db_conn() as c:
        row=c.execute('SELECT password_hash FROM admins WHERE username=?',(ADMIN_LOGIN,)).fetchone()
        if not secrets.compare_digest(row['password_hash'],sha(current)): raise HTTPException(400,'Текущий пароль неверен')
        c.execute('UPDATE admins SET password_hash=? WHERE username=?',(sha(new_password),ADMIN_LOGIN)); c.commit()
    return RedirectResponse('/admin?password_changed=1',303)
