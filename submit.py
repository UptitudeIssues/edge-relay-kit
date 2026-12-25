#!/usr/bin/env python3
"""Submit jobs to the GitHub Actions HTTP relay and fetch results.
usage: submit.py JOBS_FILE [--wait 420] [--batch NAME] [--no-wait]
Jobs file: JSON list or {"jobs":[...]} of {seq,url,method,headers,body_b64,follow,timeout,sleep_ms,max_body}
"""
import urllib.request, json, base64, sys, time, os, argparse
HERE=os.path.dirname(os.path.abspath(__file__))
tok=open(os.path.join(HERE,'tok.txt')).read().strip()
repo=open(os.path.join(HERE,'repo.txt')).read().strip()
H={'Authorization':'Bearer '+tok,'Accept':'application/vnd.github+json','User-Agent':'relay-cli','Content-Type':'application/json'}
def call(url, method='GET', data=None, raw=False):
    r=urllib.request.Request(url, method=method, data=(json.dumps(data).encode() if data is not None else None), headers=H)
    try:
        with urllib.request.urlopen(r, timeout=30) as resp:
            b=resp.read(); return resp.status, (b if raw else json.loads(b.decode() or '{}'))
    except urllib.error.HTTPError as e:
        b=e.read()
        try: return e.code, json.loads(b.decode() or '{}')
        except Exception: return e.code, {'raw':b[:300].decode('utf-8','replace')}
def put_file(path, content_bytes, msg):
    s,d=call(f'https://api.github.com/repos/{repo}/contents/{path}')
    sha=d.get('sha') if s==200 else None
    body={"message":msg,"content":base64.b64encode(content_bytes).decode()}
    if sha: body["sha"]=sha
    s,d=call(f'https://api.github.com/repos/{repo}/contents/{path}','PUT',body)
    if s not in (200,201): raise SystemExit(f'put {path} failed {s} {d}')
    return d
def get_file(path):
    s,d=call(f'https://api.github.com/repos/{repo}/contents/{path}?t='+str(int(time.time())), raw=False)
    if s!=200: return None, s
    return base64.b64decode(d.get('content','')), d.get('sha')
def main():
    ap=argparse.ArgumentParser(); ap.add_argument('jobs'); ap.add_argument('--wait',type=int,default=420)
    ap.add_argument('--batch'); ap.add_argument('--no-wait',action='store_true'); ap.add_argument('--out')
    a=ap.parse_args()
    jobs=json.load(open(a.jobs))
    jl=jobs.get('jobs',jobs) if isinstance(jobs,dict) else jobs
    batch=a.batch or ('b'+time.strftime('%H%M%S'))
    if isinstance(jobs,dict):
        payload=dict(jobs); payload['batch']=payload.get('batch') or batch
        d=put_file(f'jobs_{batch}.json', json.dumps(payload).encode(), f'jobs {batch}')
    else:
        d=put_file(f'jobs_{batch}.json', json.dumps({"jobs":jl}).encode(), f'jobs {batch} ({len(jl)})')
    s,r=call(f'https://api.github.com/repos/{repo}/actions/workflows/relay.yml/dispatches','POST',{"ref":"main","inputs":{"batch":batch}})
    print(f'dispatch {s} batch={batch} jobs={len(jl)}', '' if s==204 else r)
    if s!=204: raise SystemExit(2)
    if a.no_wait: return
    end=time.time()+a.wait; last=None
    while time.time()<end:
        time.sleep(8)
        cont,sha=get_file('results/'+batch+'.json')
        if cont is None:
            cont,sha=get_file('result.json')
        if cont is not None:
            try: res=json.loads(cont.decode())
            except Exception: res={}
            if res.get('batch')==batch:
                outp=a.out or os.path.join(HERE,'results',batch+'.json')
                os.makedirs(os.path.dirname(outp),exist_ok=True)
                open(outp,'wb').write(cont)
                print('RESULT batch=%s runner_ip=%s count=%s' % (batch,res.get('runner_ip'),res.get('count')))
                for rr in res.get('results',[]):
                    if 'http_code' in rr:
                        print(' seq=%s code=%s ip=%s t=%s err=%s body_len=%s' % (rr.get('seq'),rr.get('http_code'),rr.get('remote_ip'),rr.get('time_total'),(rr.get('err') or '')[:60],rr.get('body_len')))
                    else:
                        print(' user=%s n=%s hit=%s' % (rr.get('user'),rr.get('n'),bool(rr.get('hit'))))
                return
        # check run state
        s2,r2=call(f'https://api.github.com/repos/{repo}/actions/runs?event=workflow_dispatch&per_page=3')
        if s2==200 and r2.get('workflow_runs'):
            w=r2['workflow_runs'][0]
            st=(w.get('status'),w.get('conclusion'))
            if st!=last: print('run', st, w.get('html_url','')); last=st
    print('TIMEOUT waiting for batch', batch)
if __name__=='__main__': main()
