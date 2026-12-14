import asyncio
import pytest
from app import engine,store as db
from app.evidence import validate_table,FIELDS

def test_quotes_must_belong_to_paper():
    sources=[{'ref':'S1','paper_id':'p','paper_title':'测试','content':'真实原句'}]
    table={'papers':[{'paper_id':'p',**{k:{'value':'结论','evidence':[{'ref':'S1','quote':'伪造原句'}]} for k in FIELDS}}]}
    with pytest.raises(ValueError,match='原句'):validate_table(table,sources)

@pytest.mark.parametrize('status',['empty','truncated'])
def test_failed_output_usage_preserved(monkeypatch,status):
    p=db.ident();db.execute('INSERT INTO projects VALUES(?,?,?,?,?,?)',(p,'local','用量测试','',0,0))
    tid=engine.create_task(p,'验证失败调用的统计','single')
    original=db.settings();configured={**original,'api_key':'fake'}
    monkeypatch.setattr(db,'settings',lambda:configured)
    async def failed(*args):raise engine.OutputError('模拟输出异常',status,{'prompt_tokens':123,'completion_tokens':456})
    monkeypatch.setattr(engine,'provider',failed)
    with pytest.raises(engine.OutputError):asyncio.run(engine.call(tid,'test','s','u'))
    calls=db.rows('SELECT * FROM calls WHERE task_id=?',(tid,))
    assert len(calls)==1 and calls[0]['status']==status
    assert calls[0]['usage_known']==1 and calls[0]['completion_tokens']==456

def test_unknown_failure_is_not_known_zero(monkeypatch):
    p=db.ident();db.execute('INSERT INTO projects VALUES(?,?,?,?,?,?)',(p,'local','未知用量','',0,0))
    tid=engine.create_task(p,'验证未知失败调用','single')
    configured={**db.settings(),'api_key':'fake'};monkeypatch.setattr(db,'settings',lambda:configured)
    async def failed(*args):raise ValueError('格式错误')
    monkeypatch.setattr(engine,'provider',failed)
    with pytest.raises(ValueError):asyncio.run(engine.call(tid,'test','s','u'))
    row=db.one('SELECT * FROM calls WHERE task_id=?',(tid,))
    assert row['status']=='failed' and row['usage_known']==0
