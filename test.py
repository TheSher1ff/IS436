import os,tempfile,threading;os.environ.setdefault("DATA_DIR",tempfile.mkdtemp());os.environ["DASHBOARD_PASSWORD"]="pw"
import app as m
c=m.app.test_client()
_d=m.db()
for t in ('applications','leads','events'): _d.execute('DELETE FROM '+t)
_d.reset_ids();_d.close()
def sub(pid,h="Alex Rivera",loc="Demo Area A",t="Single-family",v="Under $150,000",cond="Good",tl="Flexible"):
    return c.post("/api/apply",json=dict(homeowner=h,property_id=pid,location=loc,type=t,value=v,condition=cond,timeline=tl)).get_json()
assert c.get("/").status_code==200 and c.get("/dashboard").status_code==302 and c.get("/api/state").status_code==401
assert c.post("/api/apply",json={}).status_code==400
a=sub("GN-1001");b=sub("GN-1002","Jordan Blake","Demo Area B","Multi-family","$400,000+")
d=sub("GN-1001")                                              # ID + owner + area -> duplicate
w=sub("GN-1002","Casey Morgan","Demo Area C","Townhouse","$150,000–$250,000","Excellent")   # ID only -> warning
e=sub("GN-1003","Riley Chen","Demo Area D","Condominium","$250,000–$400,000","Major repairs")
f=sub("GN-1004","Sam Delgado","Demo Area D","Condominium","$250,000–$400,000")
x=sub("GN-1005","Avery Quinn","Demo Area A","Single-family","Under $150,000")              # weak fields only -> new
print(a["status"],d["status"],w["status"],e["agent"],f["agent"],x["status"])
assert (a["status"],d["status"],w["status"],x["status"])==("New lead","Potential duplicate","Duplicate warning","New lead")
assert d["original"]=="APP-001" and d["agent"]=="Agent 01" and b["agent"]=="Agent 03" and e["agent"]=="Agent 02" and f["agent"]=="Agent 04" and "ALERT" in w["explanation"]
c.post("/login",data={"password":"pw"})
s=c.get("/api/state").get_json()["stats"];print(s);assert s["total"]==7 and s["unique"]==6 and s["duplicates"]==1 and s["warnings"]==1
assert c.get("/api/export.csv").data.count(b"\n")==8
c.post("/api/reset");assert c.get("/api/state").get_json()["stats"]["total"]==0
c.post("/api/sample");s=c.get("/api/state").get_json()["stats"];print(s);assert s["duplicates"]==3 and s["warnings"]==2 and s["unique"]==17
c.delete("/api/sample");assert c.get("/api/state").get_json()["stats"]["total"]==0
assert c.get("/qr.png").data[:4]==b"\x89PNG"
ts=[threading.Thread(target=lambda:sub("GN-1010")) for _ in range(10)];[t.start() for t in ts];[t.join() for t in ts]
s=c.get("/api/state").get_json()["stats"];assert s["unique"]==1 and s["duplicates"]==9,s
c.post("/api/reset");print("ALL OK")
