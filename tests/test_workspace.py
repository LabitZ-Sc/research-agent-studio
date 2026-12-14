import json
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import store as db, engine, documents
from app.workspace import summarize

client=TestClient(app)

def fixture_report():
    pid=client.post('/api/projects',json={'name':'版本回归测试'}).json()['id']
    for n in range(2):
        assert client.post(f'/api/projects/{pid}/papers',json={'filename':f'{n}.md','content':f'合成研究资料{n}：记忆检索方法。','encoded':False}).status_code==200
    papers=client.get(f'/api/projects/{pid}/papers').json()
    tid=engine.create_task(pid,'比较记忆检索方法',paper_ids=[papers[0]['id']])
    cp=json.loads(db.one('SELECT checkpoint FROM tasks WHERE id=?',(tid,))['checkpoint'])
    cp['issue_review']={'issues':[{'id':'R0-01','severity':'high','claim':'范围不清','reason':'遗漏条件','requested_fix':'明确范围'}]}
    db.execute('UPDATE tasks SET checkpoint=? WHERE id=?',(db.dumps(cp),tid))
    engine.finish(tid,'needs_review',report='合成研究结论。[S1]')
    return pid,tid,papers

def test_selection_freezes_only_selected_and_validates():
    pid,tid,papers=fixture_report()
    corpus=json.loads(db.one('SELECT value FROM task_corpus WHERE task_id=?',(tid,))['value'])
    assert {s['paper_id'] for s in corpus}=={papers[0]['id']}
    for ids in ([],[papers[0]['id']]*2,['outside-project']):
        with db.connect() as c,pytest.raises(ValueError):documents.freeze_corpus(pid,c,ids)

def test_versions_preserve_original_and_conflict():
    _,tid,_=fixture_report()
    path=f'/api/tasks/{tid}/reports'
    assert len(client.get(path).json()['versions'])==1
    edit={'base_version':1,'content':'修订研究结论。[S1]','note':'限定适用范围'}
    assert client.post(path,json=edit).json()['version']==2
    assert client.post(path,json=edit).status_code==409
    assert db.one('SELECT report FROM tasks WHERE id=?',(tid,))['report']=='合成研究结论。[S1]'
    v=client.get(path).json()['versions'][0]
    assert v['review_status']=='pending' and v['assessment'] is None and v['decisions']==[]
    assert '修订研究结论' in client.get(f'/api/tasks/{tid}/export?version=2').text

def test_approval_requires_resolved_issues_and_valid_citations():
    _,tid,_=fixture_report()
    path=f'/api/tasks/{tid}/reports'
    score={'status':'approved','correctness':4,'coverage':4,'note':'已核对原文'}
    assert client.put(path+'/1/assessment',json=score).status_code==409
    assert client.put(path+'/1/issues/R0-01',json={'decision':'fixed','note':'原稿已说明范围'}).status_code==200
    assert client.put(path+'/1/assessment',json=score).status_code==200
    assert client.post(path,json={'base_version':1,'content':'错误编号[S99]','note':'测试引用校验'}).status_code==200
    assert client.put(path+'/2/issues/R0-01',json={'decision':'dismissed','note':'已核验'}).status_code==200
    assert client.put(path+'/2/assessment',json=score).status_code==409
    assert client.get(path).json()['versions'][1]['review_status']=='approved'

def test_human_revision_score_does_not_contaminate_experiment():
    _,tid,_=fixture_report()
    path=f'/api/tasks/{tid}/reports'
    assert client.put(f'/api/tasks/{tid}/review',json={'correctness':2,'coverage':3,'note':'模型原稿评分'}).status_code==200
    assert client.get(path).json()['versions'][0]['assessment']['correctness']==2
    client.post(path,json={'base_version':1,'content':'修订报告[S1]','note':'修正'})
    assert client.put(path+'/2/assessment',json={'status':'pending','correctness':5,'coverage':5,'note':'仅对修订稿评分'}).status_code==200
    assert engine.metrics(tid)['human_review']['correctness']==2

def test_memory_experiment_two_groups_share_selection(monkeypatch):
    pid,_,papers=fixture_report()
    monkeypatch.setattr(engine,'schedule',lambda tid:None)
    client.put('/api/settings',json={'api_key':'isolated-test-only'})
    r=client.post(f'/api/projects/{pid}/experiments',json={'name':'记忆对照','questions':['比较方法适用范围'],'comparison':'memory','paper_ids':[papers[1]['id']]})
    assert r.status_code==200,r.text
    assert r.json()['tasks']==2
    e=client.get(f'/api/experiments/{r.json()["id"]}/export').json()
    assert e['expected_runs']==2 and {t['strategy'] for t in e['runs']}=={'multi','memory'}
    for t in e['runs']:
        corpus=json.loads(db.one('SELECT value FROM task_corpus WHERE task_id=?',(t['id'],))['value'])
        assert {s['paper_id'] for s in corpus}=={papers[1]['id']}

def test_summary_counts_failed_cost_and_only_finished_quality():
    m={'human_review':{'correctness':4,'coverage':3},'calls':2,'input_tokens':100,'output_tokens':50,'unknown_usage_calls':1,'api_seconds':3,'memory_count':0}
    rows=[{'strategy':'multi','status':s,'metrics':m} for s in ('completed','failed','running')]
    r=summarize(rows)[0]
    assert (r['finished'],r['failed'],r['rated'],r['total_calls'],r['total_tokens'])==(1,1,1,6,450)
    assert r['mean_correctness']==4 and r['unknown_usage_calls']==3

def test_workbench_uses_latest_version():
    pid,tid,_=fixture_report()
    result=client.get(f'/api/projects/{pid}/workbench').json()
    assert result['pending_reports']==1 and result['reports'][0]['version']==1
    assert client.put(f'/api/projects/{pid}',json={'name':'更新研究项目','description':'纳入标准'}).status_code==200

def test_migration_backfills_once():
    _,tid,_=fixture_report()
    db.execute('DELETE FROM report_versions WHERE task_id=?',(tid,))
    with db.connect() as c:db._migrate(c)
    with db.connect() as c:db._migrate(c)
    v=client.get(f'/api/tasks/{tid}/reports').json()['versions']
    assert len(v)==1 and v[0]['content']=='合成研究结论。[S1]'
