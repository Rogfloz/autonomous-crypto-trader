"""Read-only regression check against the running gateway; no login or ledger writes."""
import concurrent.futures
import os
from pathlib import Path
import requests
import streamlit

def check():
    # Use the host's CA bundle, including the development proxy's trust chain.
    if not os.getenv("REQUESTS_CA_BUNDLE") and Path("/etc/ssl/certs/ca-certificates.crt").exists():
        os.environ["REQUESTS_CA_BUNDLE"]="/etc/ssl/certs/ca-certificates.crt"
    base="https://"+os.environ["REPLIT_DEV_DOMAIN"]
    root=Path(streamlit.__file__).parent/"static"/"static"/"js"
    files=[]
    for name in ("ComponentInstance","TextArea","DataFrame","Radio"):
        found=list(root.glob(name+".*.js"))
        assert found, f"Missing installed {name} component"
        files.extend(found)
    def fetch(file):
        r=requests.get(base+"/terminal/static/js/"+file.name,timeout=30)
        assert r.status_code==200,(file.name,r.status_code)
        assert "javascript" in r.headers.get("Content-Type",""),file.name
        assert r.content==file.read_bytes(),f"Incorrect bytes: {file.name}"
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(fetch,files*4))
    for route in ("/auth/owner","/terminal/","/terminal/_stcore/health",
                  "/terminal/component/streamlit_lightweight_charts.renderLightweightCharts/index.html"):
        r=requests.get(base+route,headers={"x-ajs-owner":"forged","x-ajs-proof":"forged"},timeout=30)
        assert r.status_code==401,(route,r.status_code)
    r=requests.get(base+"/terminal/static/js/nonexistent-chunk.js",timeout=30)
    assert r.status_code==404 and "<html" not in r.text.lower()
    r=requests.get(base+"/terminal/static/%2e%2e/%2e%2e/data/paper.sqlite3",timeout=30)
    assert r.status_code in (400,401,403,404) or (
        r.status_code==200 and "text/html" in r.headers.get("Content-Type","") and '<div id="root">' in r.text)
    assert not r.content.startswith(b"SQLite format")
    print(f"PASS: {len(files)*4} parallel asset requests, exact bytes and JS MIME; private routes denied; missing asset is 404; traversal cannot retrieve the ledger.")

if __name__=="__main__": check()
