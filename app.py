import os, sqlite3, csv, io, random, time
from functools import wraps
from flask import Flask, request, jsonify, render_template, session, redirect, Response, send_file
import qrcode

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-demo-secret")
PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "presenter")
NAMES = ["Devin Dvorak","Christine Kelly","Han Yu","Paula Eliaz","Stephen Garrison","Rebecca Gomez","Kevin Banks","Dev Patel","Samuel Dalembert","Tetairoa McMillan",
         "Priya Sharma","Rajesh Kumar","Amit Patel","Sneha Reddy","Vikram Singh","Anjali Verma","Rahul Mehta","Deepak Joshi","Jaden Thompson","Marcus Reed"]
PERSONAS = [(n, f"(410) 555-{101+i:04d}", n.lower().replace(" ", ".") + "@example.com") for i, n in enumerate(NAMES)]
LOCS = ["Columbia, MD","Baltimore, MD","Rockville, MD","Austin, TX","Mesa, AZ","Phoenix, AZ","Boulder, CO","League City, TX"]
SRC = ["Facebook","Google","Website","Referral"]
TL = ["Immediately","Within 30 days","Within 3 months","Flexible"]
OPT = {"name":NAMES,"phone":[p[1] for p in PERSONAS],"email":[p[2] for p in PERSONAS],"location":LOCS,"source":SRC,"timeline":TL}
REPS = {1:("Josh Galindo","(410) 555-0141"),2:("Ethan Butler","(410) 555-0142"),3:("Parrish Lyonn","(410) 555-0143"),4:("Trevor Miedema","(410) 555-0144")}

DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
try: os.makedirs(DATA_DIR, exist_ok=True)
except OSError:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__)); print("WARNING: DATA_DIR unavailable; data will not persist")
DB = os.path.join(DATA_DIR, "acqdis.db")
DATABASE_URL = os.environ.get("DATABASE_URL")  # set -> Postgres (e.g. free Neon); unset -> SQLite

class R(dict):
    def __getitem__(s, k): return list(s.values())[k] if isinstance(k, int) else dict.__getitem__(s, k)
class Cur:
    def __init__(s, cur): s.c = cur; s.lastrowid = None
    def _rows(s, rows):
        cols = [d[0] for d in s.c.description] if s.c.description else []
        return [R(zip(cols, r)) for r in rows]
    def fetchone(s):
        r = s.c.fetchone(); return s._rows([r])[0] if r is not None else None
    def fetchall(s): return s._rows(s.c.fetchall())
    def __iter__(s): return iter(s.fetchall())
class Conn:
    def __init__(s):
        s.pg = bool(DATABASE_URL); s.tx = False
        if s.pg:
            import pg8000.dbapi as p; from urllib.parse import urlparse, unquote
            u = urlparse(DATABASE_URL); local = u.hostname in ("localhost", "127.0.0.1")
            s.c = p.connect(user=unquote(u.username), password=unquote(u.password or ""), host=u.hostname, port=u.port or 5432,
                            database=u.path.lstrip("/"), ssl_context=None if local else True)
            s.c.autocommit = True
        else:
            s.c = sqlite3.connect(DB, timeout=30, isolation_level=None); s.c.row_factory = sqlite3.Row
            s.c.execute("PRAGMA journal_mode=WAL")
    def execute(s, sql, a=()):
        if not s.pg: return s.c.execute(sql, a)
        ret = sql.strip().upper().startswith("INSERT INTO G_SUBS")
        cur = s.c.cursor(); cur.execute(sql.replace("?", "%s") + (" RETURNING id" if ret else ""), a)
        w = Cur(cur)
        if ret: w.lastrowid = cur.fetchone()[0]
        return w
    def begin(s):
        s.execute("BEGIN" if s.pg else "BEGIN IMMEDIATE"); s.tx = True
        if s.pg: s.execute("SELECT pg_advisory_xact_lock(436)").fetchall()  # serialises writers
    def commit(s): s.execute("COMMIT"); s.tx = False
    def rollback(s):
        if s.tx: s.execute("ROLLBACK"); s.tx = False
    def reset_ids(s):
        if s.pg:
            for t in ("g_subs", "g_tl", "g_events"): s.execute(f"ALTER SEQUENCE {t}_id_seq RESTART")
        else: s.execute("DELETE FROM sqlite_sequence")
    def close(s): s.c.close()

def db(): return Conn()

def init():
    c = db(); pk = "SERIAL PRIMARY KEY" if c.pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    if c.pg: c.execute("SELECT pg_advisory_lock(437)").fetchall()
    for q in [f"CREATE TABLE IF NOT EXISTS g_subs(id {pk}, name TEXT, phone TEXT, email TEXT, location TEXT, source TEXT, timeline TEXT, status TEXT, rep_id INT, explanation TEXT, dup_of INT, sample INT DEFAULT 0, created DOUBLE PRECISION)",
      "CREATE TABLE IF NOT EXISTS g_leads(sub_id INT PRIMARY KEY, rep_id INT, sample INT DEFAULT 0)",
      f"CREATE TABLE IF NOT EXISTS g_tl(id {pk}, sub_id INT, ts DOUBLE PRECISION, kind TEXT, text TEXT, rep TEXT, ms INT, sample INT DEFAULT 0)",
      f"CREATE TABLE IF NOT EXISTS g_events(id {pk}, ts DOUBLE PRECISION, text TEXT, kind TEXT, sample INT DEFAULT 0)"]: c.execute(q)
    if c.pg: c.execute("SELECT pg_advisory_unlock(437)").fetchall()
    c.close()
init()

def aid(i): return f"APP-{i:03d}"

def process(d, sample=0):
    c = db(); now = time.time()
    def ev(t, k): c.execute("INSERT INTO g_events(ts,text,kind,sample) VALUES(?,?,?,?)", (now, t, k, sample))
    def tl(sid, kind, text, rep=""): c.execute("INSERT INTO g_tl(sub_id,ts,kind,text,rep,ms,sample) VALUES(?,?,?,?,?,?,?)", (sid, time.time(), kind, text, rep, 0, sample))
    try:
        c.begin()
        i = c.execute("INSERT INTO g_subs(name,phone,email,location,source,timeline,status,sample,created) VALUES(?,?,?,?,?,?,?,?,?)",
                      (d["name"], d["phone"], d["email"], d["location"], d["source"], d["timeline"], "Received", sample, now)).lastrowid
        ev(f"New homeowner application received: {aid(i)} from {d['name']}", "received")
        best = None
        for L in c.execute("SELECT s.*, l.rep_id AS lrep FROM g_leads l JOIN g_subs s ON s.id=l.sub_id ORDER BY s.id"):
            m = [k for k in ("name", "phone", "email") if L[k] == d[k]]
            kind = "dup" if len(m) >= 2 else ("warn" if m and m[0] != "name" else None)  # 2+ fields = duplicate; phone or email alone = warning; name alone ignored
            if kind and (best is None or (kind == "dup", len(m)) > best[0]): best = ((kind == "dup", len(m)), kind, m, L)
        if best and best[1] == "dup":
            _, _, m, L = best; rep = REPS[L["lrep"]][0]; orig = aid(L["id"])
            exp = f"Caught before saving as a new lead: matches {orig} on {' and '.join(m)}. Linked to the existing record (owner: {rep}); history kept, no new lead created, {rep}'s workload unchanged."
            c.execute("UPDATE g_subs SET status='Duplicate caught',rep_id=?,explanation=?,dup_of=? WHERE id=?", (L["lrep"], exp, L["id"], i))
            tl(L["id"], "merge", f"{aid(i)} from {d['name']} matched this lead on {' and '.join(m)}. Linked to this record; history kept.")
            ev(f"Duplicate caught: {aid(i)} matches {orig} on {' and '.join(m)}", "duplicate")
            out = dict(status="Duplicate caught", rep=rep, original=orig, explanation=exp)
        else:
            counts = {r[0]: r[1] for r in c.execute("SELECT rep_id,COUNT(*) FROM g_leads GROUP BY rep_id")}
            counts = {k: counts.get(k, 0) for k in REPS}
            r = min(REPS, key=lambda k: (counts[k], k)); tie = sum(counts[k] == counts[r] for k in REPS) > 1
            exp = f"Assigned to {REPS[r][0]}: lowest active lead count ({counts[r]})" + (", tie broken by rep order." if tie else "."); status = "New lead"; dup_of = None
            c.execute("INSERT INTO g_leads VALUES(?,?,?)", (i, r, sample))
            tl(i, "created", f"Lead created from the Good Neighbor form (source: {d['source']}, location: {d['location']}).")
            tl(i, "assigned", exp, REPS[r][0])
            if best:
                L = best[3]; status = "Duplicate warning"; dup_of = L["id"]
                exp += f" ⚠ AGENT ALERT: {best[2][0]} also matches {aid(L['id'])} (owner: {REPS[L['lrep']][0]}). Only one field matches, so it is kept as a separate lead. Please review."
                tl(i, "warning", f"Alert: {best[2][0]} matches {aid(L['id'])}. Review for a possible duplicate.", REPS[r][0])
                ev(f"Duplicate warning: {aid(i)} shares {best[2][0]} with {aid(L['id'])}", "warning")
            c.execute("UPDATE g_subs SET status=?,rep_id=?,explanation=?,dup_of=? WHERE id=?", (status, r, exp, dup_of, i))
            ev(f"Lead {aid(i)} assigned to {REPS[r][0]}", "assigned")
            out = dict(status=status, rep=REPS[r][0], explanation=exp)
        c.commit(); out["application_id"] = aid(i); return out
    except Exception:
        c.rollback(); raise
    finally: c.close()

def validate(d): return all(d.get(k) in OPT[k] for k in OPT)

def auth(f):
    @wraps(f)
    def w(*a, **k):
        if not session.get("ok"): return (jsonify(error="auth"), 401) if request.path.startswith("/api") else redirect("/login")
        return f(*a, **k)
    return w

@app.route("/")
def index(): return render_template("index.html", opt=OPT)

@app.post("/api/apply")
def apply():
    d = request.get_json(silent=True) or {}
    if not validate(d): return jsonify(error="Please complete all required fields."), 400
    return jsonify(process(d))

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        if request.form.get("password") == PASSWORD: session["ok"] = True; return redirect("/dashboard")
        return render_template("login.html", err=True)
    return render_template("login.html", err=False)

@app.route("/dashboard")
@auth
def dashboard(): return render_template("dashboard.html")

@app.get("/api/state")
@auth
def state():
    c = db()
    subs = [dict(r) for r in c.execute("SELECT * FROM g_subs ORDER BY id DESC")]
    own = {r[0]: r[1] for r in c.execute("SELECT sub_id,rep_id FROM g_leads")}
    ev = [dict(r) for r in c.execute("SELECT * FROM g_events ORDER BY id DESC LIMIT 40")]; c.close()
    counts = {}
    for v in own.values(): counts[v] = counts.get(v, 0) + 1
    apps = []
    for r in subs:
        key = r["dup_of"] or r["id"]; o = own.get(key)
        apps.append(dict(r, app_id=aid(r["id"]), original=aid(r["dup_of"]) if r["dup_of"] else None, lead_id=key, owner_id=o, owner=REPS[o][0] if o else ""))
    tot = len(own)
    reps = [dict(id=k, name=v[0], phone=v[1], active=counts.get(k, 0), pct=round(100 * counts.get(k, 0) / tot) if tot else 0,
                 leads=[a["name"] for a in apps if a["status"] != "Duplicate caught" and a["owner_id"] == k]) for k, v in REPS.items()]
    dups = sum(a["status"] == "Duplicate caught" for a in apps); warns = sum(a["status"] == "Duplicate warning" for a in apps)
    return jsonify(apps=apps, reps=reps, events=ev, stats=dict(total=len(apps), unique=tot, duplicates=dups, warnings=warns))

@app.get("/api/lead/<int:sid>")
@auth
def lead(sid):
    c = db(); rows = [dict(r) for r in c.execute("SELECT * FROM g_tl WHERE sub_id=? ORDER BY ts DESC, id DESC", (sid,))]; c.close()
    return jsonify(rows)

@app.post("/api/claim")
@auth
def claim():
    d = request.get_json(silent=True) or {}; sid, rid = d.get("sub_id"), d.get("rep_id")
    c = db()
    try:
        c.begin(); L = c.execute("SELECT rep_id FROM g_leads WHERE sub_id=?", (sid,)).fetchone()
        if not L or rid not in REPS: c.rollback(); return jsonify(error="bad request"), 400
        if L["rep_id"] != rid:
            old = REPS[L["rep_id"]][0]; new = REPS[rid][0]; now = time.time()
            c.execute("UPDATE g_leads SET rep_id=? WHERE sub_id=?", (rid, sid)); c.execute("UPDATE g_subs SET rep_id=? WHERE id=?", (rid, sid))
            c.execute("INSERT INTO g_tl(sub_id,ts,kind,text,rep,ms,sample) VALUES(?,?,?,?,?,?,?)", (sid, now, "claim", f"Claimed by {new} (previously {old}).", new, 0, 0))
            c.execute("INSERT INTO g_events(ts,text,kind,sample) VALUES(?,?,?,?)", (now, f"{aid(sid)} claimed by {new}", "claim", 0))
        c.commit(); return jsonify(ok=True)
    except Exception:
        c.rollback(); raise
    finally: c.close()

@app.post("/api/call")
@auth
def call():
    t0 = time.perf_counter(); sid = (request.get_json(silent=True) or {}).get("sub_id"); c = db()
    try:
        c.begin(); L = c.execute("SELECT rep_id FROM g_leads WHERE sub_id=?", (sid,)).fetchone()
        if not L: c.rollback(); return jsonify(error="bad request"), 400
        name, num = REPS[L["rep_id"]]; now = time.time()
        c.execute("INSERT INTO g_tl(sub_id,ts,kind,text,rep,ms,sample) VALUES(?,?,?,?,?,?,?)", (sid, now, "call", f"Simulated outbound call from {name}'s business line {num}. Logged to the lead and the rep automatically.", name, 0, 0))
        c.execute("INSERT INTO g_events(ts,text,kind,sample) VALUES(?,?,?,?)", (now, f"Call logged: {name} → {aid(sid)}", "call", 0)); c.commit()
        ms = int((time.perf_counter() - t0) * 1000)
        c = db(); c.execute("UPDATE g_tl SET ms=? WHERE sub_id=? AND kind='call' AND ts=?", (ms, sid, now)); c.close()
        return jsonify(ok=True, ms=ms, rep=name)
    except Exception:
        c.rollback(); raise

@app.get("/api/search")
@auth
def search():
    q = "%" + (request.args.get("q", "").lower()) + "%"; c = db()
    rows = [dict(r) for r in c.execute("SELECT id,name,email,phone,status FROM g_subs WHERE lower(name) LIKE ? OR lower(email) LIKE ? OR phone LIKE ? ORDER BY id DESC LIMIT 50", (q, q, q))]; c.close()
    return jsonify(rows)

@app.post("/api/stress/one")
@auth
def stress_one():
    r = random.Random(); return jsonify(process({k: r.choice(v) for k, v in OPT.items()}, sample=1))

@app.get("/api/export.csv")
@auth
def export():
    c = db(); o = io.StringIO(); w = csv.writer(o)
    w.writerow(["Application ID","Name","Phone","Email","Location","Source","Timeline","Status","Explanation","Sample"])
    for r in c.execute("SELECT * FROM g_subs ORDER BY id"):
        w.writerow([aid(r["id"]),r["name"],r["phone"],r["email"],r["location"],r["source"],r["timeline"],r["status"],r["explanation"],"sample" if r["sample"] else "live"])
    c.close(); return Response(o.getvalue(), mimetype="text/csv", headers={"Content-Disposition":"attachment; filename=applications.csv"})

@app.post("/api/reset")
@auth
def reset():
    c = db()
    for t in ("g_subs","g_leads","g_tl","g_events"): c.execute(f"DELETE FROM {t}")
    c.reset_ids(); c.close(); return jsonify(ok=True)

@app.post("/api/sample")
@auth
def sample():
    r = random.Random(); idx = r.sample(range(20), 20); rows = []
    for n in range(20):
        p = PERSONAS[idx[n]]; d = dict(name=p[0], phone=p[1], email=p[2], location=r.choice(LOCS), source=r.choice(SRC), timeline=r.choice(TL))
        if n in (5, 11, 16): b = rows[n-3]; d.update(name=b["name"], phone=b["phone"], email=b["email"])   # same person again -> duplicate
        elif n in (8, 14): d["phone"] = rows[n-4]["phone"]                                             # one shared field -> warning
        rows.append(d); process(d, sample=1)
    return jsonify(ok=True)

@app.delete("/api/sample")
@auth
def clear_sample():
    c = db(); c.begin()
    for t in ("g_subs","g_leads","g_tl","g_events"): c.execute(f"DELETE FROM {t} WHERE sample=1")
    c.commit(); c.close(); return jsonify(ok=True)

def public_url(): return os.environ.get("PUBLIC_URL") or request.host_url.rstrip("/") + "/"

@app.get("/qr.png")
def qr_png():
    img = qrcode.make(request.args.get("url") or public_url(), box_size=14, border=3)
    b = io.BytesIO(); img.save(b, "PNG"); b.seek(0)
    return send_file(b, mimetype="image/png", download_name="goodneighbor-qr.png", as_attachment=bool(request.args.get("dl")))

@app.get("/qr")
def qr_page():
    return f'<body style="font-family:sans-serif;text-align:center;padding:30px"><h2>Scan to apply</h2><img src="/qr.png" width="320"><p>{public_url()}</p><a href="/qr.png?dl=1">Download PNG</a></body>'

@app.get("/cards")
def cards():
    h = "".join(f'<div style="border:2px solid #333;border-radius:10px;padding:14px;margin:8px;width:260px;display:inline-block;font-family:sans-serif"><small>PERSONA #{i+1}</small><h3 style="margin:4px 0">{n}</h3>{p}<br>{e}</div>' for i, (n, p, e) in enumerate(PERSONAS))
    return f"<body><h2 style='font-family:sans-serif'>Persona cards (print and hand out)</h2>{h}</body>"

if __name__ == "__main__": app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
