"""Real localhost HTTP with a local deterministic model, no paid API calls."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
from app import store as db
from app.evidence import FIELDS


class ModelHandler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass

    def do_POST(self):
        payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        system=payload['messages'][0]['content']
        user=payload['messages'][-1]['content']
        if '输出结构化证据表JSON' in system:
            sources=json.loads(user)
            result={'papers':[{'paper_id':s['paper_id'],**{k:{'value':'记忆检索','evidence':[{'ref':s['ref'],'quote':'记忆检索'}]} for k in FIELDS}} for s in sources]}
        elif '可比性矩阵' in system:result={'pairs':[]}
        elif 'subtasks' in system:result={'subtasks':[{'focus':'方法','source_refs':['S1']},{'focus':'局限','source_refs':['S1']}]}
        elif '复核报告内部一致性' in system:result={'issues':[],'uncertain':[],'passed_checks':['引用存在']}
        else:result='这是合成演示研究。方法使用记忆检索。[S1]'
        content=json.dumps(result,ensure_ascii=False) if isinstance(result,dict) else result
        body=json.dumps({'choices':[{'message':{'content':content},'finish_reason':'stop'}],'usage':{'prompt_tokens':100,'completion_tokens':50}}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)


def test_real_http_three_strategy_workflow(tmp_path):
    model=ThreadingHTTPServer(('127.0.0.1',0),ModelHandler)
    thread=threading.Thread(target=model.serve_forever,daemon=True);thread.start()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    env={**os.environ,'SCHOLAR_DATA_DIR':str(tmp_path),'SCHOLAR_TEST_ROOT':str(tmp_path)}
    with (tmp_path/'server.log').open('w',encoding='utf-8') as log:
        process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port)],cwd=db.ROOT,env=env,stdout=log,stderr=log)
        try:
            with httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=5) as client:
                deadline=time.monotonic()+20
                while True:
                    try:
                        if client.get('/api/health').status_code==200:break
                    except httpx.RequestError:pass
                    if time.monotonic()>deadline:raise AssertionError('server did not start')
                    time.sleep(.1)
                assert client.get('/').status_code==200
                assert client.get('/static/app.js').status_code==200
                assert client.put('/api/settings',json={'base_url':f'http://127.0.0.1:{model.server_port}','model':'local-mock','api_key':'local-smoke-only'}).status_code==200
                pid=client.post('/api/projects',json={'name':'HTTP冒烟测试'}).json()['id']
                assert client.post(f'/api/projects/{pid}/papers',json={'filename':'demo.md','content':'合成演示资料：记忆检索方法。','encoded':False}).status_code==200
                result=client.post(f'/api/projects/{pid}/experiments',json={'name':'三策略','questions':['分析记忆检索的方法和局限']})
                assert result.status_code==200,result.text
                deadline=time.monotonic()+30
                while True:
                    tasks=client.get(f'/api/projects/{pid}/tasks').json()
                    if len(tasks)==3 and all(t['status'] not in ('running','queued') for t in tasks):break
                    if time.monotonic()>deadline:raise AssertionError('tasks did not finish')
                    time.sleep(.1)
                for task in tasks:
                    detail=client.get('/api/tasks/'+task['id']).json()
                    assert detail['status']=='completed',detail['error']
                    assert detail['metrics']['usage_complete']
                    assert detail['metrics']['calls']==(1 if detail['strategy']=='single' else 6)
                    exported=client.get('/api/tasks/'+task['id']+'/export')
                    assert exported.status_code==200 and '[S1]' in exported.text
                experiment=client.get('/api/experiments/'+result.json()['id']+'/export').json()
                assert experiment['missing_runs']==0 and len(experiment['runs'])==3
                assert client.get(f'/api/projects/{pid}/memories').json()==[]
        finally:
            process.terminate();process.wait(timeout=10)
            model.shutdown();model.server_close();thread.join(timeout=5)
