#!/usr/bin/env bash
# Entry: if jobs.json has mode=kc_spray -> run kc_spray.py; else run generic curl jobs.
set -u
BATCH="${BATCH:-default}"
mkdir -p results
JOBS_FILE="jobs.json"
[ -f "jobs_${BATCH}.json" ] && JOBS_FILE="jobs_${BATCH}.json"
export JOBS_FILE
if python3 -c "import json,sys; d=json.load(open('$JOBS_FILE')); sys.exit(0 if isinstance(d,dict) and d.get('mode')=='kc_spray' else 1)" 2>/dev/null; then
  python3 kc_spray.py
  exit 0
fi
python3 - "$BATCH" <<'PY'
import json, base64, subprocess, os, sys, time, tempfile
batch = sys.argv[1]
def run(cmd, t=15):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=t)
        return p.stdout.decode("utf-8","replace").strip()
    except Exception as e:
        return ""
ip = run(["curl","-sS","-m","10","https://api.ipify.org"], 15) or "unknown"
try:
    raw = json.load(open(os.environ.get("JOBS_FILE","jobs.json")))
except Exception as e:
    raw = []
jobs = raw.get("jobs", []) if isinstance(raw, dict) else raw
res = {"batch": batch, "runner_ip": ip, "ts": int(time.time()), "count": len(jobs), "results": []}
jars = {}
for j in jobs:
    seq = j.get("seq"); url = j["url"]; method = j.get("method","GET").upper()
    hdrs = j.get("headers") or {}; body_b64 = j.get("body_b64")
    timeout = int(j.get("timeout", 20)); slp = int(j.get("sleep_ms", 0))
    if slp: time.sleep(slp/1000.0)
    max_body = int(j.get("max_body", 400000))
    base = tempfile.mktemp(prefix="r_", dir="/tmp")
    hpath, bpath, ipath = base+".hdr", base+".body", base+".in"
    cmd = ["curl","-sS","-k","-m",str(timeout),"-X",method,"-D",hpath,"-o",bpath,
           "-w","%{http_code}|%{url_effective}|%{remote_ip}|%{time_total}"]
    if j.get("follow", True): cmd.append("-L")
    if j.get("compressed", True): cmd.append("--compressed")
    if j.get("jar"):
        jf = "/tmp/.jar_" + "".join(c if c.isalnum() else "_" for c in j["jar"])
        cmd += ["-b", jf, "-c", jf]
    if j.get("csrf_from_jar"):
        try:
            jf = "/tmp/.jar_" + "".join(c if c.isalnum() else "_" for c in j["jar"])
            cv = ""
            for ln in open(jf, encoding="utf-8", errors="replace"):
                pp = ln.rstrip("\n").split("\t")
                if len(pp) >= 7 and pp[5] == j["csrf_from_jar"]:
                    cv = pp[6]
            if cv: cmd += ["-H", "X-CSRFToken: " + cv]
        except Exception: pass
    for k,v in hdrs.items(): cmd += ["-H", f"{k}: {v}"]
    if body_b64 is not None:
        data = base64.b64decode(body_b64); open(ipath,"wb").write(data)
        cmd += ["--data-binary", "@"+ipath]
    cmd.append(url)
    t0 = time.time(); err = ""; out = ""
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout+15)
        out = p.stdout.decode("utf-8","replace").strip(); err = p.stderr.decode("utf-8","replace").strip()[-300:]
    except Exception as e:
        err = "EXC " + str(e)
    parts = (out.split("|") + ["","","",""])[:4]
    code,eff,rpip,tt = parts
    hdr = open(hpath,"rb").read(20000).decode("utf-8","replace") if os.path.exists(hpath) else ""
    body = open(bpath,"rb").read() if os.path.exists(bpath) else b""
    r = {"seq": seq, "http_code": code, "effective_url": eff, "remote_ip": rpip,
         "time_total": tt, "elapsed": round(time.time()-t0,2), "err": err,
         "hdr": hdr, "body_len": len(body)}
    if len(body) > max_body:
        r["body_truncated"] = True; body = body[:max_body]
    r["body_b64"] = base64.b64encode(body).decode()
    res["results"].append(r)
    for f in (hpath,bpath,ipath):
        try: os.remove(f)
        except Exception: pass
open("result.json","w").write(json.dumps(res, ensure_ascii=False))
open(os.path.join("results", batch + ".json"),"w").write(json.dumps(res, ensure_ascii=False))
open("latest_done.json","w").write(json.dumps({"batch":batch,"ts":res["ts"],"runner_ip":ip,"count":len(jobs)}))
print("DONE batch=%s ip=%s jobs=%d" % (batch, ip, len(jobs)))
PY
