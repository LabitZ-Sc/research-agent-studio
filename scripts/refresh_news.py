"""Wake the local service if necessary, then request a due-only news update."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import httpx

ROOT=Path(__file__).resolve().parents[1]

def main():
    with httpx.Client(base_url='http://127.0.0.1:8010',timeout=10,trust_env=False) as client:
        try:
            r=client.get('/api/health');r.raise_for_status()
        except httpx.ConnectError:
            data=ROOT/'data';data.mkdir(exist_ok=True)
            with (data/'news-service.log').open('ab') as out:
                subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8010'],cwd=ROOT,stdout=out,stderr=out,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
            for _ in range(20):
                time.sleep(1)
                try:
                    r=client.get('/api/health');r.raise_for_status();break
                except httpx.ConnectError:continue
            else:raise RuntimeError('Local research service did not start')
        r=client.post('/api/news/tick');r.raise_for_status()
        print(json.dumps(r.json()))

if __name__=='__main__':main()
