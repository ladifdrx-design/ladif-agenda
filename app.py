
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, g, send_file
import sqlite3, os, uuid, json, io
from datetime import datetime, date, timedelta
from email.message import EmailMessage
import smtplib
from urllib.parse import quote

APP_DB = 'agenda.db'
SECRET_KEY = os.environ.get('AG_SECRET_KEY','dev_secret_change')
SMTP_HOST = os.environ.get('AG_SMTP_HOST','smtp.gmail.com')
SMTP_PORT = int(os.environ.get('AG_SMTP_PORT','587'))
SMTP_USER = os.environ.get('AG_SMTP_USER','')
SMTP_PASS = os.environ.get('AG_SMTP_PASS','')

START_DATE = date(2026,3,2)
CODE_VALID_DAYS = 5
DEFAULT_HOUR_START = 13
DEFAULT_HOUR_END = 17
DEFAULT_AVAIL_DAYS = ['wed','thu','fri']

MODULES = {
    'filme_fino': {'label':'Módulo Filmes Finos', 'months':3},
    'analise_comum': {'label':'Análise Comum', 'months':4},
    'analise_forno': {'label':'Análise com Forno', 'months':3}
}

app = Flask(__name__)
app.config['SECRET_KEY'] = SECRET_KEY

def get_db():
    db = getattr(g, '_database', None)
    if db is None:
        first = not os.path.exists(APP_DB)
        db = g._database = sqlite3.connect(APP_DB)
        db.row_factory = sqlite3.Row
        if first:
            init_db()
    return db

@app.teardown_appcontext
def close_db(exc):
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    db = sqlite3.connect(APP_DB)
    cur = db.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT, start TEXT, end TEXT,
        name TEXT, surname TEXT, email TEXT, origin TEXT,
        advisor TEXT, samples_info TEXT, module TEXT,
        token_id INTEGER, created_at TEXT
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS tokens (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        code TEXT UNIQUE, email TEXT, created_at TEXT, expires_at TEXT,
        module TEXT, origin_allowed TEXT, used INTEGER DEFAULT 0
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS availability_exceptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT, type TEXT, note TEXT
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT)""")
    cur.execute('INSERT OR IGNORE INTO config(key,value) VALUES (?,?)', ('avail_days', json.dumps(DEFAULT_AVAIL_DAYS)))
    cur.execute('INSERT OR IGNORE INTO config(key,value) VALUES (?,?)', ('hours_start', str(DEFAULT_HOUR_START)))
    cur.execute('INSERT OR IGNORE INTO config(key,value) VALUES (?,?)', ('hours_end', str(DEFAULT_HOUR_END)))
    cur.execute('INSERT OR IGNORE INTO config(key,value) VALUES (?,?)', ('active_module', 'filme_fino'))
    cur.execute('INSERT OR IGNORE INTO config(key,value) VALUES (?,?)', ('module_start_date', START_DATE.isoformat()))
    db.commit(); db.close()

def get_config(key, default=None):
    db = get_db()
    cur = db.cursor()
    cur.execute('SELECT value FROM config WHERE key=?', (key,))
    r = cur.fetchone()
    if not r: return default
    try: return json.loads(r['value'])
    except: return r['value']

def set_config(key, value):
    db = get_db(); cur = db.cursor()
    if isinstance(value,(dict,list)): value = json.dumps(value)
    cur.execute('INSERT OR REPLACE INTO config(key,value) VALUES (?,?)', (key, str(value)))
    db.commit()

def weekday(d: date): return ['mon','tue','wed','thu','fri','sat','sun'][d.weekday()]

def is_blocked(d: date):
    db = get_db(); cur = db.cursor()
    cur.execute('SELECT 1 FROM availability_exceptions WHERE date=? AND type=?', (d.isoformat(),'blocked'))
    return cur.fetchone() is not None

def is_allowed_day(d: date, origin: str):
    w = weekday(d)
    avail = get_config('avail_days', DEFAULT_AVAIL_DAYS)
    if w not in avail: return False
    if w in ('wed','thu'):
        return (origin or '').strip().upper() == 'FEG'
    return True

def send_email(to_email, subject, html_body, plain='Veja em HTML'):
    if not SMTP_USER or not SMTP_PASS:
        return False, 'SMTP não configurado'
    msg = EmailMessage(); msg['Subject']=subject; msg['From']=SMTP_USER; msg['To']=to_email
    msg.set_content(plain); msg.add_alternative(html_body, subtype='html')
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as s:
            s.ehlo(); s.starttls(); s.login(SMTP_USER, SMTP_PASS); s.send_message(msg)
        return True, None
    except Exception as e:
        return False, str(e)

def gcal_link(title, start_dt, end_dt, details='', location='LADIF'):
    def to_utc_str(dt): return (dt + timedelta(hours=3)).strftime('%Y%m%dT%H%M%SZ')
    base = 'https://www.google.com/calendar/render?action=TEMPLATE'
    q = [('text', title), ('dates', f'{to_utc_str(start_dt)}/{to_utc_str(end_dt)}'), ('details', details), ('location', location), ('sprop','name:LADIF')]
    return base + '&' + '&'.join(f'{k}={quote(v)}' for k,v in q)

@app.route('/')
def public_index():
    mod_key = get_config('active_module','filme_fino')
    mod = MODULES.get(mod_key,MODULES['filme_fino'])
    return render_template('public.html', title='Agenda LADIF',
        start_date=get_config('module_start_date', START_DATE.isoformat()),
        module_label=mod['label'], module_months=mod['months'])

@app.route('/api/events')
def api_events():
    db = get_db(); cur = db.cursor(); cur.execute('SELECT * FROM events')
    events = [ {'id': r['id'], 'title': f"{r['title']} — {r['name']} ({r['origin']})", 'start': r['start'], 'end': r['end']} for r in cur.fetchall() ]
    return jsonify(events)

@app.route('/book')
def book_redirect():
    code = request.args.get('code','').strip()
    if not code: 
        flash('Informe um código válido.'); return redirect(url_for('public_index'))
    return redirect(url_for('book_with_code', code=code))

@app.route('/book/<code>', methods=['GET','POST'])
def book_with_code(code):
    db = get_db(); cur = db.cursor()
    cur.execute('SELECT * FROM tokens WHERE code=?', (code,))
    token = cur.fetchone()
    if not token: flash('Código não encontrado.'); return redirect(url_for('public_index'))
    if datetime.utcnow() > datetime.fromisoformat(token['expires_at']):
        flash('Código expirado.'); return redirect(url_for('public_index'))
    if request.method == 'POST':
        name = request.form.get('name'); surname = request.form.get('surname')
        email = request.form.get('email'); origin = request.form.get('origin')
        title = request.form.get('title'); advisor = request.form.get('advisor'); samples = request.form.get('samples')
        try:
            start_dt = datetime.fromisoformat(request.form.get('start')); end_dt = datetime.fromisoformat(request.form.get('end'))
        except: flash('Datas inválidas.'); return redirect(request.url)
        if start_dt.date() < START_DATE: flash('Agenda ainda não iniciou.'); return redirect(request.url)
        if is_blocked(start_dt.date()): flash('Data bloqueada.'); return redirect(request.url)
        if not is_allowed_day(start_dt.date(), origin):
            flash('Dia não permitido para sua origem. (Qua/Qui apenas FEG; Sex outras origens)'); return redirect(request.url)
        hs = int(get_config('hours_start', DEFAULT_HOUR_START)); he = int(get_config('hours_end', DEFAULT_HOUR_END))
        if not (hs <= start_dt.hour < he and hs < end_dt.hour <= he): flash('Horário permitido: 13:00 a 17:00.'); return redirect(request.url)
        cur.execute('SELECT COUNT(*) as c FROM events WHERE token_id=?', (token['id'],)); count = cur.fetchone()['c']
        if count >= 2: flash('Este código já foi usado em 2 agendamentos.'); return redirect(request.url)
        cur.execute('SELECT start FROM events WHERE token_id=? ORDER BY start DESC LIMIT 1', (token['id'],)); last = cur.fetchone()
        if last and datetime.fromisoformat(last['start']).date() == start_dt.date():
            flash('Não é permitido agendar dois horários no mesmo dia com o mesmo código.'); return redirect(request.url)
        cur.execute('INSERT INTO events (title,start,end,name,surname,email,origin,advisor,samples_info,module,token_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
            (title, start_dt.isoformat(), end_dt.isoformat(), name, surname, email, origin, advisor, samples, token['module'], token['id'], datetime.utcnow().isoformat()))
        cur.execute('UPDATE tokens SET used = used + 1 WHERE id=?', (token['id'],)); db.commit()
        gcal = gcal_link(title, start_dt, end_dt, details=f"Origem: {origin} | Orientador: {advisor}")
        ev = {'name':name,'surname':surname,'origin':origin,'title':title,'start':start_dt.strftime('%d/%m/%Y %H:%M'),'end':end_dt.strftime('%d/%m/%Y %H:%M'),'module':token['module']}
        if email: send_email(email, 'LADIF - Confirmação de Agendamento', f"<p>Olá {name}, seu agendamento foi confirmado.</p><p><a href='{gcal}'>Adicionar ao Google Calendar</a></p>")
        return render_template('confirm.html', ev=ev, gcal_link=gcal, start_date=get_config('module_start_date', START_DATE.isoformat()))
    return render_template('book.html', token=token, start_date=get_config('module_start_date', START_DATE.isoformat()))

@app.route('/admin', methods=['GET'])
def admin_index():
    db = get_db(); cur = db.cursor()
    cur.execute('SELECT * FROM tokens ORDER BY created_at DESC'); tokens = cur.fetchall()
    cur.execute('SELECT * FROM availability_exceptions ORDER BY date DESC'); exceptions = cur.fetchall()
    return render_template('admin.html', tokens=tokens, exceptions=exceptions, start_date=get_config('module_start_date', START_DATE.isoformat()))

@app.route('/admin/token/create', methods=['POST'])
def admin_create_token():
    email = request.form.get('email'); origin_allowed = request.form.get('origin_allowed') or 'ANY'
    module = get_config('active_module','filme_fino')
    code = uuid.uuid4().hex[:8]; now = datetime.utcnow(); expires = now + timedelta(days=CODE_VALID_DAYS)
    db = get_db(); cur = db.cursor()
    cur.execute('INSERT INTO tokens (code,email,created_at,expires_at,module,origin_allowed,used) VALUES (?,?,?,?,?,?,0)',
        (code, email, now.isoformat(), expires.isoformat(), module, origin_allowed))
    db.commit(); flash(f'Código gerado: {code}')
    return redirect(url_for('admin_index'))

@app.route('/admin/exception/add', methods=['POST'])
def admin_add_exception():
    d = request.form.get('date'); t = request.form.get('type'); note = request.form.get('note')
    if not d or not t: flash('Informe data e tipo.'); return redirect(url_for('admin_index'))
    db = get_db(); cur = db.cursor(); cur.execute('INSERT INTO availability_exceptions(date,type,note) VALUES (?,?,?)',(d,t,note)); db.commit()
    flash('Exceção registrada.'); return redirect(url_for('admin_index'))

@app.route('/export')
def export_events():
    db = get_db(); cur = db.cursor(); cur.execute('SELECT * FROM events'); rows = [dict(r) for r in cur.fetchall()]
    b = json.dumps(rows, ensure_ascii=False, indent=2).encode('utf-8')
    return send_file(io.BytesIO(b), mimetype='application/json', as_attachment=True, download_name='events.json')

if __name__ == '__main__':
    print('Iniciando LADIF Agenda em http://127.0.0.1:5000')
    app.run(debug=True)
