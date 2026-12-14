import asyncio
import json
import os
import tempfile
import time
from fastapi.testclient import TestClient
from app.main import app
from app import store as db, engine, documents

client=TestClient(app)

def setup_project():
    p=client.post('/api/projects',json={'name':'测试项目'}).json()['id']
    r=client.post(f'/api/projects/{p}/papers',json={'filename':'a.md','content':'# 合成研究资料\n记忆检索方法使用关键词提取任务经验。实验仅供演示。','encoded':False})
    assert r.status_code==200,r.text
    return p

async def fake_provider(s,messages):
    system=messages[0]['content']
    if '输出结构化证据表JSON' in system:
        sources=json.loads(messages[1]['content']);papers=[]
        from app.evidence import FIELDS
        for source in sources:
            papers.append({'paper_id':source['paper_id'],**{k:{'value':'示例','evidence':[{'ref':source['ref'],'quote':source['content']}]} for k in FIELDS}})
        text=json.dumps({'papers':papers})
    elif '可比性矩阵' in system:
        text=json.dumps({'pairs':[]})
    elif 'subtasks' in system:
        text=json.dumps({'objective':'比较方法','subtasks':[{'focus':'方法分析','source_refs':['S1']},{'focus':'局限分析','source_refs':['S1']}],'success_criteria':['引用']})
    elif '仅输出JSON' in system or '复核报告内部一致性' in system:
        text=json.dumps({'issues':[],'summary':'模拟复核通过'})
    else:text='## 合成演示研究综述\n记忆检索方法使用关键词提取任务经验。[S1]\n该资料不能作为真实研究证据。'
    return text,{'prompt_tokens':120,'completion_tokens':80}

def test_demo_and_ingestion():
    p=client.post('/api/demo').json()['id']
    assert client.post('/api/demo').json()['id']==p
    papers=client.get(f'/api/projects/{p}/papers').json()
    assert len(papers)==5 and all(x['synthetic'] for x in papers)
    assert all(x['chunks'] for x in papers)
    assert client.post(f'/api/projects/{p}/papers',json={'filename':'bad.exe','content':'abc','encoded':False}).status_code==400

def test_multi_memory_resume_and_export(monkeypatch):
    monkeypatch.setattr(engine,'provider',fake_provider)
    client.put('/api/settings',json={'api_key':'local-test-secret','model':'mock'})
    assert 'local-test-secret' not in client.get('/api/settings').text
    p=setup_project()
    tid=engine.create_task(p,'比较记忆检索方法与局限','memory')
    asyncio.run(engine.run(tid))
    t=client.get('/api/tasks/'+tid).json()
    assert t['status']=='completed',t['error']
    assert len(t['steps'])==6
    assert t['metrics']['calls']==6
    assert t['metrics']['citation_check']['valid_number_rate']==1
    assert client.get('/api/tasks/'+tid+'/export').status_code==200
    memories=client.get(f'/api/projects/{p}/memories').json()
    assert memories[0]['status']=='pending'
    assert engine.choose_memories(p,'比较记忆检索方法与局限')==[]
    mid=memories[0]['id']
    assert client.put('/api/memories/'+mid,json={'status':'approved'}).status_code==200
    second=engine.create_task(p,'比较记忆检索方法与局限','memory')
    assert len(client.get('/api/tasks/'+second).json()['checkpoint']['memory_snapshot'])==1
    count=t['metrics']['calls']
    asyncio.run(engine.run(tid))
    assert engine.metrics(tid)['calls']==count
    assert client.put('/api/tasks/'+tid+'/review',json={'correctness':4,'coverage':3,'note':'检查过原文'}).status_code==200
    assert engine.metrics(tid)['human_review']['correctness']==4

def test_failure_checkpoint_and_recovery(monkeypatch):
    p=setup_project()
    client.put('/api/settings',json={'api_key':'test','model':'mock'})
    calls=0
    async def flaky(s,messages):
        nonlocal calls
        calls+=1
        if calls==2:raise ValueError('模拟分析失败')
        return await fake_provider(s,messages)
    monkeypatch.setattr(engine,'provider',flaky)
    tid=engine.create_task(p,'比较记忆检索的方法','multi')
    asyncio.run(engine.run(tid))
    t=client.get('/api/tasks/'+tid).json()
    assert t['status']=='failed' and 'evidence_table' in t['checkpoint']
    monkeypatch.setattr(engine,'provider',fake_provider)
    asyncio.run(engine.run(tid))
    t=client.get('/api/tasks/'+tid).json()
    assert t['status']=='completed'
    assert sum(x['stage']=='plan' and x['status']=='completed' for x in t['steps'])==1
    assert sum(x['stage'].startswith('paper_initial_') for x in t['steps'])==1

def test_budget_isolation_and_citations(monkeypatch):
    monkeypatch.setattr(engine,'provider',fake_provider)
    p=setup_project();other=setup_project()
    assert not engine.choose_memories(other,'比较记忆检索')
    tid=engine.create_task(p,'比较记忆检索的方法','multi',max_calls=1)
    asyncio.run(engine.run(tid))
    t=client.get('/api/tasks/'+tid).json()
    assert t['status']=='failed' and '上限' in t['error']
    assert t['metrics']['calls']==1
    check=engine.validate_citations('结论[S1]与[S9]',[{'ref':'S1'}])
    assert check['valid_number_rate']==.5 and check['invalid_refs']==['S9']
    tid2=engine.create_task(p,'比较记忆检索的方法','single',experiment=True)
    asyncio.run(engine.run(tid2))
    assert not db.one('SELECT id FROM memories WHERE task_id=?',(tid2,))

def test_cancel_and_frozen_evidence(monkeypatch):
    monkeypatch.setattr(engine,'provider',fake_provider)
    p=setup_project();tid=engine.create_task(p,'比较记忆检索方法','single')
    paper=client.get(f'/api/projects/{p}/papers').json()[0]['id']
    client.delete('/api/papers/'+paper)
    assert client.get('/api/tasks/'+tid).json()['checkpoint']['sources']
    db.execute('UPDATE tasks SET cancel=1 WHERE id=?',(tid,))
    asyncio.run(engine.run(tid))
    assert client.get('/api/tasks/'+tid).json()['status']=='cancelled'

def test_revision_requires_final_review(monkeypatch):
    p=setup_project()
    async def reviewer(s,messages):
        system=messages[0]['content']
        if '复核报告内部一致性' in system:
            return json.dumps({'issues':[{'severity':'high','claim':'证据不足','reason':'需人工审查','requested_fix':'补充依据','source_refs':['S1']}],'summary':'仍有问题'}),{'prompt_tokens':100,'completion_tokens':50}
        if '对每个原问题逐项验收' in system:
            return json.dumps({'checks':[{'issue_id':'R0-01','status':'unresolved','reason':'未解决','quote':''}],'new_issues':[],'summary':'仍有问题'}),{'prompt_tokens':100,'completion_tokens':50}
        return await fake_provider(s,messages)
    monkeypatch.setattr(engine,'provider',reviewer)
    tid=engine.create_task(p,'比较记忆检索方法的实验局限','multi')
    asyncio.run(engine.run(tid))
    t=client.get('/api/tasks/'+tid).json()
    assert t['status']=='needs_review'
    assert 'final_review' in t['checkpoint']
    assert t['metrics']['calls']==10
    assert db.one('SELECT status FROM memories WHERE task_id=?',(tid,))['status']=='pending'

def test_file_formats():
    import io
    import fitz
    from docx import Document
    pdf=fitz.open();page=pdf.new_page();page.insert_text((72,72),'Research evidence test')
    pages=documents.parse('test.pdf',pdf.tobytes());pdf.close()
    assert pages[0][0]==1 and 'Research evidence' in pages[0][1]
    doc=Document();doc.add_paragraph('Research paragraph');table=doc.add_table(rows=1,cols=2);table.cell(0,0).text='Method';table.cell(0,1).text='Result'
    out=io.BytesIO();doc.save(out)
    text=documents.parse('test.docx',out.getvalue())[0][1]
    assert 'Research paragraph' in text and 'Method | Result' in text

def test_experiment_freezes_all_variants(monkeypatch):
    p=setup_project();client.put('/api/settings',json={'api_key':'mock','model':'mock'})
    scheduled=[];monkeypatch.setattr(engine,'schedule',lambda tid:scheduled.append(tid))
    r=client.post(f'/api/projects/{p}/experiments',json={'name':'对照测试','questions':['比较记忆检索方法的局限'],'repetitions':1})
    assert r.status_code==200,r.text
    assert len(scheduled)==3
    runs=[client.get('/api/tasks/'+tid).json() for tid in scheduled]
    assert {r['strategy'] for r in runs}=={'single','multi','memory'}
    assert all(r['checkpoint']['sources']==runs[0]['checkpoint']['sources'] for r in runs)
    assert all(r['config']['experiment'] for r in runs)
    assert client.get('/api/experiments/'+r.json()['id']+'/export').status_code==200

def test_settings_partial_update_and_clear():
    client.put('/api/settings',json={'base_url':'https://example.test/v1','model':'m1','api_key':'secret-1'})
    client.put('/api/settings',json={'model':'m2'})
    s=client.get('/api/settings').json()
    assert s['model']=='m2' and s['base_url']=='https://example.test/v1' and s['has_key'] is True
    assert client.put('/api/settings',json={'base_url':'ftp://bad'}).status_code==400
    assert client.put('/api/settings',json={'api_key':''}).status_code==200
    assert client.get('/api/settings').json()['has_key'] is False
    client.put('/api/settings',json={'base_url':'https://api.deepseek.com','model':'deepseek-chat'})

def test_cancel_is_not_overwritten_by_late_finish():
    p=setup_project()
    tid=engine.create_task(p,'比较记忆检索方法的收尾竞态','single')
    db.execute('UPDATE tasks SET cancel=1 WHERE id=?',(tid,))
    assert engine.finish(tid,'completed',report='迟到的报告') is False
    t=client.get('/api/tasks/'+tid).json()
    assert t['status']=='queued' and t['report']==''

def test_resume_respects_budget():
    p=setup_project()
    tid=engine.create_task(p,'比较记忆检索方法的恢复预算','single',max_calls=1)
    db.execute('INSERT INTO calls(id,task_id,stage,model,prompt_tokens,completion_tokens,elapsed,estimated_cost,created,status,error,usage_known) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(db.ident(),tid,'x','m',10,10,0.1,0,time.time(),'success','',1))
    r=client.post('/api/tasks/'+tid+'/resume')
    assert r.status_code==409 and '上限' in r.json()['detail']

def test_health_reports_checks():
    h=client.get('/api/health').json()
    assert h['status']=='ok'
    assert h['database'] is True and h['data_writable'] is True
    assert 'model_configured' in h and 'proxy' in h

def test_delete_task_cascades():
    p=setup_project()
    tid=engine.create_task(p,'比较记忆检索方法的删除流程','single')
    db.execute("UPDATE tasks SET status='cancelled',cancel=1 WHERE id=?",(tid,))
    db.execute('INSERT INTO events(task_id,kind,message,created) VALUES(?,?,?,?)',(tid,'info','x',time.time()))
    assert client.delete('/api/tasks/'+tid).status_code==200
    assert client.get('/api/tasks/'+tid).status_code==404
    assert db.one('SELECT id FROM events WHERE task_id=?',(tid,)) is None

def test_delete_running_task_is_rejected():
    p=setup_project()
    tid=engine.create_task(p,'比较记忆检索方法的删除保护','single')
    db.execute("UPDATE tasks SET status='running' WHERE id=?",(tid,))
    assert client.delete('/api/tasks/'+tid).status_code==409
    db.execute("UPDATE tasks SET status='failed' WHERE id=?",(tid,))

def test_proxy_setting_roundtrip():
    client.put('/api/settings',json={'proxy':'http://127.0.0.1:7890'})
    assert client.get('/api/settings').json()['proxy']=='http://127.0.0.1:7890'
    client.put('/api/settings',json={'proxy':''})
    assert client.get('/api/settings').json()['proxy']==''
