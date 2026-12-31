import http.cookiejar, json, os, re, signal, subprocess, sys, threading, time, urllib.request as u
WIN = os.name == "nt"
cj = http.cookiejar.CookieJar(); op = u.build_opener(u.ProxyHandler({}), u.HTTPCookieProcessor(cj)); B = "http://localhost:8090"
def start(first):
    env = {**os.environ, **({"PORT": "8090"} if first else {})}
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if WIN else {"start_new_session": True}
    p = subprocess.Popen(["cmd", "/c", "start-windows.bat"] if WIN else ["bash", "run-local.sh"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    out = []; threading.Thread(target=lambda: [(out.append(l), print(l.decode("utf8", "replace"), end="", flush=True)) for l in p.stdout], daemon=True).start()
    t = time.time()
    while time.time() - t < 420:
        try: op.open(B + "/api/health", timeout=2); print("UP after", round(time.time() - t), flush=True); return p, out
        except OSError:
            if p.poll() is not None: sys.exit("start script ended early")
            time.sleep(1)
    sys.exit("never came up")
def stop(p):
    if WIN: subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)])
    else: os.killpg(p.pid, signal.SIGINT)
    p.wait(20); time.sleep(2)
def call(path, body=None):
    r = u.Request(B + "/api/" + path, json.dumps(body).encode() if body is not None else None, {"Content-Type": "application/json"}); return json.load(op.open(r, timeout=15))
p, _ = start(True)
call("auth/setup", {"password": "ci-password-1"}); time.sleep(3)
r = call("buttons/CALL_ATM/fire", {"id": "1"}); print(r["message"]); assert r["ok"]
html = op.open(B + "/").read().decode(); js = re.search(r'src="(/_next/[^"]+\.js)"', html)[1]
ct = op.open(B + js).headers["content-type"]; print(ct); assert "javascript" in ct
stop(p)
p, out = start(False)                      # second start: remembered port, no rebuild, same data
assert not any(b"Building the screens" in l for l in out)
call("auth/login", {"password": "ci-password-1"}); assert len(call("frame")["positions"]) == 1
assert not any(b"Logging error" in l or b"Traceback" in l for l in out)
stop(p); print("ALL OK")
