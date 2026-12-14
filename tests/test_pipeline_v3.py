import asyncio
import copy
import itertools
import json
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from app import store as db,engine,documents,credentials
from app.main import app
from app.pipeline import enrich_v3,read_checkpoint,structured,VERSION
from app.evidence import FIELDS

client=TestClient(app)

def project(count=1,long=False):
    pid=db.ident()
    db.execute('INSERT INTO projects VALUES(?,?,?,?,?,?)',(pid,'local','V3 tests','',0,time.time()))
    for n in range(count):
        paper=db.ident()
        db.execute('INSERT INTO papers VALUES(?,?,?,?,?,?,?)',(paper,pid,'Paper '+str(n),'paper.txt',str(n),0,time.time()+n))
        chunks=['研究问题 方法 主题 检索 记忆。','研究问题 方法 主题 检索 记忆。'] if long else ['研究问题 方法 主题 检索 记忆 数据集 模型 指标 结果 局限。']
        if long:chunks+=['无关背景。']*8+['数据集 benchmark 样本：120个测试任务。','模型 model：模型M。','指标 metric：准确率。','结果 results：70%。','局限 limitations：仅单一模型。']
        for i,text in enumerate(chunks):db.execute('INSERT INTO chunks VALUES(?,?,?,?,?)',(db.ident(),paper,i,i+1,text))
    client.put('/api/settings',json={'api_key':'mock-v3','base_url':'https://api.deepseek.com','model':'mock'})
    return pid

def extract(sources):
    p={'paper_id':sources[0]['paper_id']}
    keywords={'question':'研究问题','method':'方法','dataset':'数据集','model':'模型','metric':'指标','results':'结果','limitations':'局限'}
    for key in FIELDS:
        found=next((s for s in sources if keywords[key] in s['content']),None)
        p[key]={'value':'已记录' if found else '未报告','evidence':[{'ref':found['ref'],'quote':keywords[key]}] if found else []}
    return {'papers':[p]}

async def provider(settings,messages):
    prompt=messages[0]['content'];payload=json.loads(messages[1]['content'].split('\n上次无效输出：')[0])
    if '输出结构化证据表JSON' in prompt:result=extract(payload)
    else:
        result={'pairs':[{'left':p['left'],'right':p['right'],'judgment':'信息不足','dimensions':dict.fromkeys(('dataset','model','metric'),'信息不足'),'reason':'需核对协议','source_refs':[next(s['ref'] for s in payload['available_refs'] if s['paper_id']==pid) for pid in (p['left'],p['right'])]} for p in payload['requested_pairs']]}
    return json.dumps(result),{'prompt_tokens':100,'completion_tokens':100}

def test_missing_fields_retrieved_from_frozen_long_paper(monkeypatch):
    pid=project(long=True);tid=engine.create_task(pid,'研究问题 方法 主题 检索 记忆','multi')
    original=read_checkpoint(tid)['sources']
    assert not any('120个' in s['content'] for s in original)
    # Delete the live paper. Supplementation must still use the frozen corpus.
    db.execute('DELETE FROM papers WHERE project_id=?',(pid,))
    monkeypatch.setattr(engine,'provider',provider)
    table,matrix,sources=asyncio.run(enrich_v3(tid))
    p=table['papers'][0]
    assert p['dataset']['status']=='found'
    assert p['coverage']['supplement_rounds']==1
    assert 2<p['coverage']['checked_chunks']<=8
    assert p['coverage']['total_chunks']==15
    assert matrix['pairs']==[]
    count=engine.metrics(tid)['calls']
    asyncio.run(enrich_v3(tid))
    assert engine.metrics(tid)['calls']==count==2
    assert any('120个' in s['content'] for s in sources)

def test_failed_paper_does_not_discard_other_papers(monkeypatch):
    pid=project(3);tid=engine.create_task(pid,'研究问题 方法 主题 检索 记忆','multi')
    corpus=json.loads(db.one('SELECT value FROM task_corpus WHERE task_id=?',(tid,))['value'])
    bad=corpus[1]['paper_id']
    async def flaky(settings,messages):
        if '输出结构化证据表JSON' in messages[0]['content'] and bad in messages[1]['content']:return 'bad json',{}
        return await provider(settings,messages)
    monkeypatch.setattr(engine,'provider',flaky)
    with pytest.raises(ValueError,match='1 篇'):asyncio.run(enrich_v3(tid))
    cp=read_checkpoint(tid)
    assert cp['evidence_progress']['completed']==2
    assert cp['evidence_progress']['papers'][bad]['status']=='failed'
    assert 'paper_initial_'+bad not in cp
    assert len(cp['validation_failures'])==2
    monkeypatch.setattr(engine,'provider',provider)
    table,matrix,_=asyncio.run(enrich_v3(tid))
    assert len(table['papers'])==3 and len(matrix['pairs'])==3
    for p in corpus:
        if p['paper_id']!=bad:
            assert db.one('SELECT count(*) n FROM calls WHERE task_id=? AND stage=?',(tid,'evidence_extract_'+p['paper_id']))['n']==1

def test_batches_validate_before_checkpoint_and_resume(monkeypatch):
    pid=project(5);tid=engine.create_task(pid,'研究问题 方法 主题','multi')
    original=provider
    async def wrong(settings,messages):
        if '可比性矩阵' in messages[0]['content']:
            payload=json.loads(messages[1]['content'].split('\n上次无效输出：')[0])
            if len(payload['requested_pairs'])==2:return '{"pairs":[]}',{}
        return await original(settings,messages)
    monkeypatch.setattr(engine,'provider',wrong)
    with pytest.raises(ValueError,match='一次修复'):asyncio.run(enrich_v3(tid))
    cp=read_checkpoint(tid)
    assert cp['comparison_progress']['completed_pairs']==8
    assert 'comparison_batch_3' not in cp
    monkeypatch.setattr(engine,'provider',original)
    _,matrix,_=asyncio.run(enrich_v3(tid))
    assert len(matrix['pairs'])==10
    assert db.one("SELECT count(*) n FROM calls WHERE task_id=? AND stage='comparability_batch_1'",(tid,))['n']==1

def test_budget_is_not_json_repair_or_paper_failure(monkeypatch):
    pid=project(2);tid=engine.create_task(pid,'研究问题 方法 主题','multi',max_calls=1)
    monkeypatch.setattr(engine,'provider',provider)
    with pytest.raises(engine.BudgetExceeded):asyncio.run(enrich_v3(tid))
    assert engine.metrics(tid)['calls']==1
    assert not read_checkpoint(tid).get('validation_failures')
    db.execute("UPDATE tasks SET status='failed' WHERE id=?",(tid,))
    assert client.put('/api/tasks/'+tid+'/budget',json={'max_calls':20,'max_tokens':200000}).status_code==200
    asyncio.run(enrich_v3(tid))
    assert engine.metrics(tid)['calls']==3

def test_unknown_field_is_not_full_text_claim(monkeypatch):
    pid=project();tid=engine.create_task(pid,'研究问题 方法 主题','multi')
    async def missing(settings,messages):
        data=extract(json.loads(messages[1]['content']))
        data['papers'][0]['limitations']={'value':'未报告','evidence':[]}
        return json.dumps(data),{}
    monkeypatch.setattr(engine,'provider',missing)
    table,_,_=asyncio.run(enrich_v3(tid))
    assert table['papers'][0]['limitations']['status']=='not_found_checked'
    assert '不代表' in table['papers'][0]['coverage']['note']

def test_key_encrypted_and_backup_restorable(tmp_path):
    client.put('/api/settings',json={'api_key':'private-test-value'})
    stored=db.one('SELECT value FROM settings WHERE id=1')['value']
    assert 'private-test-value' not in stored
    assert b'private-test-value' not in (db.DATA/'api-key.dpapi').read_bytes()
    assert db.settings()['api_key']=='private-test-value'
    name=db.backup(True)
    with sqlite3.connect(db.DATA/'backups'/name) as c:
        assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        assert json.loads(c.execute('SELECT value FROM settings').fetchone()[0])['api_key']==''
    assert 'private-test-value' not in client.get('/api/settings').text
    client.put('/api/settings',json={'model':'another'})
    assert db.settings()['api_key']=='private-test-value'
    client.put('/api/settings',json={'api_key':''})
    assert not db.settings()['api_key']

def test_version_mismatch_stops_before_call(monkeypatch):
    pid=project();tid=engine.create_task(pid,'研究问题 方法 主题','multi')
    config=json.loads(db.one('SELECT config FROM tasks WHERE id=?',(tid,))['config']);config['evidence_version']='future'
    db.execute('UPDATE tasks SET config=? WHERE id=?',(db.dumps(config),tid))
    with pytest.raises(ValueError,match='版本'):asyncio.run(enrich_v3(tid))
    assert engine.metrics(tid)['calls']==0
