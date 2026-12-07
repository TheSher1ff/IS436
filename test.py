import os,tempfile;os.environ["DATA_DIR"]=tempfile.mkdtemp();os.environ["DASHBOARD_PASSWORD"]="pw"
import app as m
c=m.app.test_client()
def sub(pid,t="Single-family",cond="Good"):
    return c.post("/api/apply",json=dict(homeowner="Alex Rivera",property_id=pid,type=t,condition=cond,occupancy="Vacant",timeline="Flexible",reason="Other",location="Demo Area A",value="Under $150,000")).get_json()
assert c.get("/").status_code==200 and c.get("/dashboard").status_code==302 and c.get("/api/state").status_code==401
assert c.post("/api/apply",json={}).status_code==400
a=sub("GN-1001");b=sub("GN-1002","Multi-family");d=sub("GN-1001");e=sub("GN-1003","Condominium","Major repairs");f=sub("GN-1004","Condominium")
print(a["status"],a["agent"],b["agent"],d["status"],d["agent"],e["agent"],f["agent"])
assert d["status"]=="Potential duplicate" and d["original"]=="APP-001" and b["agent"]=="Agent 03" and e["agent"]=="Agent 02" and f["agent"]=="Agent 04"
c.post("/login",data={"password":"pw"})
s=c.get("/api/state").get_json();print(s["stats"],[x["active"] for x in s["agents"]]);assert s["stats"]["total"]==5 and s["stats"]["unique"]==4 and s["stats"]["duplicates"]==1
assert c.get("/api/export.csv").data.count(b"\n")==6
assert c.post("/api/sample").status_code==200;assert c.get("/api/state").get_json()["stats"]["total"]==25
c.delete("/api/sample");assert c.get("/api/state").get_json()["stats"]["total"]==5
os.environ["PUBLIC_URL"]="https://example.com/";assert c.get("/qr.png").data[:4]==b"\x89PNG"
import threading
def w(): sub("GN-1010")
ts=[threading.Thread(target=w) for _ in range(10)];[t.start() for t in ts];[t.join() for t in ts]
s=c.get("/api/state").get_json();assert s["stats"]["unique"]==5 and s["stats"]["duplicates"]==10,s["stats"]
c.post("/api/reset");assert c.get("/api/state").get_json()["stats"]["total"]==0
print("ALL OK")
