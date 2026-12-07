import os, sqlite3, csv, io, random, time
from functools import wraps
from flask import Flask, request, jsonify, render_template, session, redirect, Response, send_file
import qrcode

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "change-me-demo-secret")
PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "presenter")
NAMES = ["Alex Rivera","Jordan Blake","Casey Morgan","Taylor Brooks","Riley Chen","Morgan Hayes","Jamie Foster","Avery Quinn","Drew Sullivan","Parker Reed","Sam Delgado","Logan Pierce","Harper Wells","Quinn Navarro","Rowan Ellis","Skyler Dunn","Emerson Cole","Finley Marsh","Reese Alvarez","Sage Whitman"]
PROPS = [f"GN-{1001+i}" for i in range(20)]
OPT = {"homeowner":NAMES,"property_id":PROPS,
 "location":["Demo Area A","Demo Area B","Demo Area C","Demo Area D"],
 "type":["Single-family","Townhouse","Condominium","Multi-family"],
 "value":["Under $150,000","$150,000–$250,000","$250,000–$400,000","$400,000+"],
 "condition":["Excellent","Good","Needs repairs","Major repairs"],
 "timeline":["Immediately","Within 30 days","Within 3 months","Flexible"]}
AGENTS = {1:("Agent 01","Single-family homes and townhouses"),2:("Agent 02","Properties needing repairs and major renovations"),
          3:("Agent 03","Multi-family and investment properties"),4:("Agent 04","General acquisition and overflow")}
DATA_DIR = os.environ.get("DATA_DIR", os.path.dirname(os.path.abspath(__file__)))
try: os.makedirs(DATA_DIR, exist_ok=True)
except OSError:
    DATA_DIR = os.path.dirname(os.path.abspath(__file__)); print("WARNING: DATA_DIR unavailable; data will not persist")
DB = os.path.join(DATA_DIR, "acqdis.db")
DATABASE_URL = os.environ.get("DATABASE_URL")  # if set, use Postgres (e.g. free Neon); otherwise SQLite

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
        ret = sql.strip().upper().startswith("INSERT INTO APPLICATIONS")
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
            for t in ("applications", "events"): s.execute(f"ALTER SEQUENCE {t}_id_seq RESTART")
        else: s.execute("DELETE FROM sqlite_sequence")
    def close(s): s.c.close()

def db(): return Conn()

def init():
    c = db(); pk = "SERIAL PRIMARY KEY" if c.pg else "INTEGER PRIMARY KEY AUTOINCREMENT"
    if c.pg: c.execute("SELECT pg_advisory_lock(437)").fetchall()
    for q in ["CREATE TABLE IF NOT EXISTS leads(app_id INT PRIMARY KEY, agent_id INT, explanation TEXT, sample INT DEFAULT 0)",
      f"CREATE TABLE IF NOT EXISTS applications(id {pk}, homeowner TEXT, property_id TEXT, type TEXT, condition TEXT, occupancy TEXT, timeline TEXT, reason TEXT, location TEXT, value TEXT, status TEXT, agent_id INT, explanation TEXT, duplicate_of INT, sample INT DEFAULT 0, created DOUBLE PRECISION)",
      f"CREATE TABLE IF NOT EXISTS events(id {pk}, ts DOUBLE PRECISION, text TEXT, kind TEXT, sample INT DEFAULT 0)"]: c.execute(q)
    if c.pg: c.execute("SELECT pg_advisory_unlock(437)").fetchall()
    c.close()
init()

def aid(i): return f"APP-{i:03d}"

def choose(a, counts):
    t, cond = a["type"], a["condition"]
    q = []; why = {}
    if t in ("Single-family","Townhouse"): q.append(1); why[1] = f"the property is a {t.lower()} and the agent specializes in single-family homes and townhouses"
    if cond in ("Needs repairs","Major repairs"): q.append(2); why[2] = f"the property condition is '{cond.lower()}' and the agent specializes in renovation opportunities"
    if t == "Multi-family": q.append(3); why[3] = "the property is multi-family and the agent specializes in multi-family and investment properties"
    if not q: return 4, "Assigned to Agent 04 because no qualified specialist was available (property type: %s, condition: %s)." % (t, cond)
    best = min(q, key=lambda x: (counts[x], x))
    msg = f"Assigned to {AGENTS[best][0]} because {why[best]}."
    if len(q) > 1:
        msg += " Qualified specialists: " + ", ".join(f"{AGENTS[x][0]} ({counts[x]} active)" for x in q) + f". {AGENTS[best][0]} had the lowest active lead count" + (" (tie broken by lowest agent number)." if sum(counts[x]==counts[best] for x in q)>1 else ".")
    return best, msg

LBL = {"property_id":"Property ID","homeowner":"homeowner","location":"area","type":"property type","value":"estimated value"}
def compare(d, L):
    m = [k for k in LBL if L[k] == d[k]]; ip = "property_id" in m
    if (ip and len(m) >= 2) or ("homeowner" in m and len(m) >= 3): return "dup", m   # strong ID + any support, or name + 2 others
    return ("warn" if ip else None), m                                              # Property ID alone = warning only

def process(d, sample=0):
    c = db(); now = time.time()
    def ev(t, k): c.execute("INSERT INTO events(ts,text,kind,sample) VALUES(?,?,?,?)", (now, t, k, sample))
    try:
        c.begin()
        cur = c.execute("INSERT INTO applications(homeowner,property_id,type,condition,occupancy,timeline,reason,location,value,status,sample,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (d["homeowner"],d["property_id"],d["type"],d["condition"],"",d["timeline"],"",d["location"],d["value"],"Received",sample,now))
        i = cur.lastrowid
        ev(f"New homeowner application received: {aid(i)} from {d['homeowner']}", "received")
        best = None
        for L in c.execute("SELECT a.*, l.agent_id AS lagent FROM leads l JOIN applications a ON a.id=l.app_id ORDER BY a.id"):
            kind, m = compare(d, L)
            if kind and (best is None or (kind == "dup", len(m)) > best[0]): best = ((kind == "dup", len(m)), kind, m, L)
        if best and best[1] == "dup":
            _, _, m, L = best; ag = AGENTS[L["lagent"]][0]; orig = aid(L["id"])
            exp = f"Confirmed duplicate of {orig} (assigned to {ag}): {len(m)} fields match — " + ", ".join(f"{LBL[k]} ({d[k]})" for k in m) + f". Saved and linked to the existing record; no new lead was created and {ag}'s workload is unchanged."
            c.execute("UPDATE applications SET status='Potential duplicate',agent_id=?,explanation=?,duplicate_of=? WHERE id=?", (L["lagent"], exp, L["id"], i))
            ev(f"Potential duplicate detected: {aid(i)} matches {orig} on {len(m)} fields", "duplicate")
            out = dict(status="Potential duplicate", agent=ag, original=orig, explanation=exp)
        else:
            counts = {r[0]: r[1] for r in c.execute("SELECT agent_id,COUNT(*) FROM leads GROUP BY agent_id")}
            counts = {k: counts.get(k, 0) for k in AGENTS}
            a, exp = choose(d, counts); status = "New lead"; dup_of = None
            if best:
                L = best[3]; ag0 = AGENTS[L["lagent"]][0]; status = "Duplicate warning"; dup_of = L["id"]
                exp += f" ⚠ AGENT ALERT: Property ID {d['property_id']} was also submitted in {aid(L['id'])} (assigned to {ag0}), but only the Property ID matches, so this is kept as a separate lead. Please review for a possible duplicate."
            c.execute("INSERT INTO leads VALUES(?,?,?,?)", (i, a, exp, sample))
            c.execute("UPDATE applications SET status=?,agent_id=?,explanation=?,duplicate_of=? WHERE id=?", (status, a, exp, dup_of, i))
            ev(f"New property identified: {d['property_id']}", "property")
            if best: ev(f"Duplicate warning: {aid(i)} shares Property ID {d['property_id']} with {aid(dup_of)}", "warning")
            ev(f"Lead assigned to {AGENTS[a][0]}", "assigned"); ev("Assignment reason recorded", "reason")
            out = dict(status=status, agent=AGENTS[a][0], explanation=exp)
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
def index(): return render_template("index.html", names=NAMES, props=PROPS, opt=OPT)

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
    apps = [dict(r, app_id=aid(r["id"]), original=aid(r["duplicate_of"]) if r["duplicate_of"] else None, agent=AGENTS[r["agent_id"]][0] if r["agent_id"] else "") for r in c.execute("SELECT * FROM applications ORDER BY id DESC")]
    counts = {r[0]: r[1] for r in c.execute("SELECT agent_id,COUNT(*) FROM leads GROUP BY agent_id")}
    tot = sum(counts.values())
    agents = [dict(id=k, name=v[0], specialty=v[1], active=counts.get(k,0), pct=round(100*counts.get(k,0)/tot) if tot else 0,
        properties=[r[0] for r in c.execute("SELECT a.property_id FROM leads l JOIN applications a ON a.id=l.app_id WHERE l.agent_id=?", (k,))]) for k,v in AGENTS.items()]
    ev = [dict(r) for r in c.execute("SELECT * FROM events ORDER BY id DESC LIMIT 40")]
    dups = [a for a in apps if a["status"] == "Potential duplicate"]; warns = [a for a in apps if a["status"] == "Duplicate warning"]
    c.close()
    return jsonify(apps=apps, agents=agents, events=ev, dups=dups, warns=warns, stats=dict(total=len(apps), unique=tot, duplicates=len(dups), warnings=len(warns), assigned=tot, agents=4))

@app.get("/api/export.csv")
@auth
def export():
    c = db(); o = io.StringIO(); w = csv.writer(o)
    w.writerow(["Application ID","Homeowner","Property ID","Area","Type","Value","Condition","Timeline","Status","Agent","Explanation","Sample"])
    for r in c.execute("SELECT * FROM applications ORDER BY id"):
        w.writerow([aid(r["id"]),r["homeowner"],r["property_id"],r["location"],r["type"],r["value"],r["condition"],r["timeline"],r["status"],AGENTS[r["agent_id"]][0] if r["agent_id"] else "",r["explanation"],"sample" if r["sample"] else "live"])
    return Response(o.getvalue(), mimetype="text/csv", headers={"Content-Disposition":"attachment; filename=applications.csv"})

@app.post("/api/reset")
@auth
def reset():
    c = db()
    for t in ("applications","leads","events"): c.execute(f"DELETE FROM {t}")
    c.reset_ids(); c.close(); return jsonify(ok=True)

@app.post("/api/sample")
@auth
def sample():
    r = random.Random(); ids = r.sample(PROPS, 20); names = r.sample(NAMES, 20); rows = []
    for n in range(20):
        d = {k: r.choice(v) for k, v in OPT.items()}; d["property_id"] = ids[n]; d["homeowner"] = names[n]
        if n in (5, 11, 16):   # confirmed duplicates: same property ID + owner + area as an earlier application
            b = rows[n-3]; d.update(property_id=b["property_id"], homeowner=b["homeowner"], location=b["location"])
        elif n in (8, 14):     # warnings: same Property ID only, everything else different
            b = rows[n-4]; d["property_id"] = b["property_id"]
            for k in ("location","type","value"): d[k] = r.choice([x for x in OPT[k] if x != b[k]])
        rows.append(d); process(d, sample=1)
    return jsonify(ok=True)

@app.delete("/api/sample")
@auth
def clear_sample():
    c = db(); c.begin()
    for t in ("applications","leads","events"): c.execute(f"DELETE FROM {t} WHERE sample=1")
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

if __name__ == "__main__": app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
