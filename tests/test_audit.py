"""Regression tests for lifecycle, evidence provenance and evaluation accounting."""
import asyncio
import copy
import json
import os
import subprocess
import sys

import httpx
import pytest
from fastapi.testclient import TestClient
from app import engine, store as db
from app.evidence import FIELDS, validate_table, validate_matrix, repair
from app.main import app
from app.api.tasks import cancel, resume
from app.api.projects import delete_project

client=TestClient(app)


def task(strategy='single'):
    pid=client.post('/api/projects',json={'name':'逻辑审计测试'}).json()['id']
    assert client.post(f'/api/projects/{pid}/papers',json={'filename':'a.txt','content':'研究方法使用记忆检索。评价采用准确率。','encoded':False}).status_code==200
    return pid,engine.create_task(pid,'分析记忆检索研究方法',strategy)


def test_test_path_guard(monkeypatch):
    monkeypatch.setattr(db,'DATA',db.ROOT/'data')
    with pytest.raises(RuntimeError,match='独立'):db.initialize()


def test_new_process_read_does_not_interrupt_task():
    _,tid=task()
    code="from app import store as db; assert db.one('SELECT status FROM tasks WHERE id=?',(%r,))['status']=='queued'" % tid
    subprocess.run([sys.executable,'-c',code],cwd=db.ROOT,env=os.environ.copy(),check=True,capture_output=True)
    assert db.one('SELECT status FROM tasks WHERE id=?',(tid,))['status']=='queued'


def test_cancel_before_coroutine_starts_can_resume(monkeypatch):
    async def scenario():
        _,tid=task()
        engine.schedule(tid)
        await cancel(tid)
        assert tid not in engine.JOBS
        assert db.one('SELECT status FROM tasks WHERE id=?',(tid,))['status']=='cancelled'
        scheduled=[]
        monkeypatch.setattr(engine,'schedule',scheduled.append)
        await resume(tid)
        assert scheduled==[tid]
    asyncio.run(scenario())


def test_project_delete_waits_for_cancel_cleanup():
    async def scenario():
        pid,tid=task()
        db.execute("UPDATE tasks SET status='cancelled' WHERE id=?",(tid,))
        engine.JOBS[tid]=asyncio.current_task()
        try:
            from fastapi import HTTPException
            with pytest.raises(HTTPException) as caught:await delete_project(pid)
            assert caught.value.status_code==409
        finally:engine.JOBS.pop(tid,None)
    asyncio.run(scenario())


def table_sources():
    sources=[{'ref':'S'+str(i),'paper_id':str(i),'paper_title':'论文'+str(i),'content':'模型M，原文证据。'} for i in (1,2,3)]
    table={'papers':[{'paper_id':s['paper_id'],**{k:{'value':'模型M','evidence':[{'ref':s['ref'],'quote':'原文证据'}]} for k in FIELDS}} for s in sources[:2]]}
    return table,sources


def test_table_normalizes_missing_evidence_and_rejects_bad_types():
    table,sources=table_sources()
    table['papers'][0]['results']={'value':'未报告'}
    assert validate_table(table,sources[:2])['papers'][0]['results']['evidence']==[]
    table['papers'][0]['results']={'value':'','evidence':[]}
    with pytest.raises(ValueError):validate_table(table,sources[:2])
    with pytest.raises(ValueError):validate_table({'papers':[None]},sources)


def test_matrix_requires_both_papers_and_keeps_rule_reason():
    table,sources=table_sources()
    pair={'left':'1','right':'2','dimensions':{'dataset':'不同','model':'相同','metric':'相同'},'judgment':'可比较','reason':'比较实验条件','source_refs':['S1','S3']}
    with pytest.raises(ValueError,match='两篇'):validate_matrix({'pairs':[pair]},table,sources)
    pair['source_refs']=['S1','S2']
    result=validate_matrix({'pairs':[pair]},table,sources)['pairs'][0]
    assert result['judgment']=='不可直接比较' and result['rule_adjustment']


def test_missing_condition_cannot_be_declared_equal():
    table,sources=table_sources()
    table['papers'][0]['dataset']={'value':'未报告','evidence':[]}
    pair={'left':'1','right':'2','dimensions':{'dataset':'相同','model':'相同','metric':'相同'},'judgment':'可比较','reason':'模型错误推定相同','source_refs':['S1','S2']}
    result=validate_matrix({'pairs':[pair]},table,sources)['pairs'][0]
    assert result['dimensions']['dataset']=='信息不足' and result['judgment']=='信息不足'


def test_uncertainty_survives_repair_and_resume(monkeypatch):
    _,tid=task('multi')
    sources=json.loads(db.one('SELECT checkpoint FROM tasks WHERE id=?',(tid,))['checkpoint'])['sources']
    calls=[]
    async def model_call(_tid,stage,*args):
        calls.append(stage)
        if stage=='issue_review':return json.dumps({'issues':[{'severity':'high','claim':'原句','reason':'理由','requested_fix':'修正','source_refs':['S1']}],'uncertain':['样本来源未报告']})
        if stage=='targeted_revision_1':return '修订后的报告[S1]'
        if stage=='acceptance_1':return json.dumps({'checks':[{'issue_id':'R0-01','status':'resolved','reason':'已修正','quote':'修订后的报告'}],'new_issues':[]})
        raise AssertionError(stage)
    monkeypatch.setattr(engine,'call',model_call)
    asyncio.run(repair(tid,'原句',sources,'原文',{},{}))
    count=len(calls)
    asyncio.run(repair(tid,'原句',sources,'原文',{},{}))
    cp=json.loads(db.one('SELECT checkpoint FROM tasks WHERE id=?',(tid,))['checkpoint'])
    assert cp['final_review']['uncertain']==['样本来源未报告']
    assert len(cp['repair_rounds'])==1 and len(calls)==count


def test_only_uncertainty_marks_needs_review(monkeypatch):
    from app import evidence
    _,tid=task('multi')
    # Isolate the legacy review logic; V3 evidence is covered separately.
    config=json.loads(db.one('SELECT config FROM tasks WHERE id=?',(tid,))['config'])
    config['pipeline_version']=2
    db.execute('UPDATE tasks SET config=? WHERE id=?',(db.dumps(config),tid))
    monkeypatch.setattr(db,'settings',lambda:{'api_key':'mock'})
    async def enrich(*args):return {},{}
    async def staged(_tid,key,label,fn):
        return {'subtasks':[]} if key=='plan' else '真实研究[S1]'
    async def repaired(*args):
        engine.checkpoint(tid,'final_review',{'issues':[],'uncertain':['待确认']})
        return '真实研究[S1]'
    monkeypatch.setattr(evidence,'enrich',enrich)
    monkeypatch.setattr(evidence,'repair',repaired)
    monkeypatch.setattr(engine,'stage',staged)
    asyncio.run(engine.run(tid))
    assert db.one('SELECT status FROM tasks WHERE id=?',(tid,))['status']=='needs_review'


def test_retry_sleep_excluded_and_failure_logged_before_wait(monkeypatch):
    _,tid=task()
    settings={**db.settings(),'api_key':'mock'}
    monkeypatch.setattr(db,'settings',lambda:settings)
    attempts=[]
    async def provider(*args):
        attempts.append(1)
        if len(attempts)==1:raise httpx.ConnectError('test')
        return '完成',{'prompt_tokens':None,'completion_tokens':3}
    async def sleep(_):
        assert engine.metrics(tid)['call_status_counts']['failed']==1
    monkeypatch.setattr(engine,'provider',provider)
    monkeypatch.setattr(engine.asyncio,'sleep',sleep)
    assert asyncio.run(engine.call(tid,'test','s','u'))=='完成'
    m=engine.metrics(tid)
    assert m['calls']==2 and m['unknown_usage_calls']==2 and m['output_tokens']==3


def test_saved_key_not_sent_to_previous_service(monkeypatch):
    _,tid=task()
    settings={**db.settings(),'api_key':'new-key','base_url':'https://different.example/v1'}
    monkeypatch.setattr(db,'settings',lambda:settings)
    async def provider(*args):raise AssertionError('must not send key')
    monkeypatch.setattr(engine,'provider',provider)
    with pytest.raises(ValueError,match='冻结地址'):asyncio.run(engine.call(tid,'x','s','u'))


def test_experiment_creation_rolls_back_on_partial_failure(monkeypatch):
    pid,_=task()
    client.put('/api/settings',json={'api_key':'mock'})
    before=db.one('SELECT count(*) n FROM tasks WHERE project_id=?',(pid,))['n']
    original=engine.create_task;count=0
    def fail_second(*args,**kwargs):
        nonlocal count
        count+=1
        if count==2:raise RuntimeError('injected failure')
        return original(*args,**kwargs)
    monkeypatch.setattr(engine,'create_task',fail_second)
    with pytest.raises(RuntimeError,match='injected'):client.post(f'/api/projects/{pid}/experiments',json={'name':'测试','questions':['分析记忆检索方法']})
    assert db.one('SELECT count(*) n FROM tasks WHERE project_id=?',(pid,))['n']==before
    assert not db.rows('SELECT * FROM experiments WHERE project_id=?',(pid,))


@pytest.mark.parametrize('patch',[{'base_url':'https://'},{'model':'  '},{'proxy':'socks5://localhost:1234'},{'proxy':'http://user:password@localhost:1234'}])
def test_invalid_settings_rejected(patch):
    assert client.put('/api/settings',json=patch).status_code==400


def test_health_database_failure_returns_degraded(monkeypatch):
    def fail():raise RuntimeError('database unavailable')
    monkeypatch.setattr(db,'settings',fail)
    response=client.get('/api/health')
    assert response.status_code==200 and response.json()['status']=='degraded'
