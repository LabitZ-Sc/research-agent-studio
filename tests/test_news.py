import asyncio
import json
from datetime import datetime
import pytest
from fastapi.testclient import TestClient
from app import news,store as db
from app.main import app

client=TestClient(app)

@pytest.fixture(autouse=True)
def clean_news():
    with db.connect() as c:
        c.execute('DELETE FROM news_changes');c.execute('DELETE FROM news_runs');c.execute('DELETE FROM news_papers');c.execute('DELETE FROM news_settings')
    yield

def stamp(hour=9,minute=0):
    return datetime(2026,11,16,hour,minute,tzinfo=news.BEIJING).timestamp()

def paper(version=1):
    return {'id':'2611.12345','version':version,'title':'Agent memory research','abstract':'Long-term memory for agents','authors':['Test Author'],'published':'2026-11-10T00:00:00Z','updated':'2026-11-16T00:00:00Z','topics':['agent memory'],'url':'https://arxiv.org/abs/2611.12345','pdf_url':'https://arxiv.org/pdf/2611.12345','categories':['cs.AI']}

def test_beijing_schedule_catchup_and_once_per_day():
    assert news.claim('scheduled',stamp(8,59)) is None
    rid=news.claim('scheduled',stamp(9))
    assert rid and news.claim('scheduled',stamp(9,1)) is None
    db.execute("UPDATE news_runs SET status='completed' WHERE id=?",(rid,))
    assert news.claim('scheduled',stamp(22)) is None
    assert news.next_run(news.DEFAULT,stamp(9)).startswith('2026-11-17T09:00:00+08:00')

def test_failure_retry_hourly_bounded_and_pause():
    for hour in (9,10,11):
        rid=news.claim('scheduled',stamp(hour));assert rid
        db.execute("UPDATE news_runs SET status='failed' WHERE id=?",(rid,))
        assert news.claim('scheduled',stamp(hour,30)) is None
    assert news.claim('scheduled',stamp(12)) is None
    db.execute('INSERT INTO news_settings VALUES(1,?)',(db.dumps(news.DEFAULT|{'enabled':False}),))
    assert news.claim('scheduled',stamp(23)+86400) is None

def test_stale_run_released_and_manual_cooldown():
    rid=news.claim('manual',stamp());assert rid
    assert news.claim('manual',stamp()+30) is None
    assert news.claim('manual',stamp()+1300)
    assert db.one('SELECT status FROM news_runs WHERE id=?',(rid,))['status']=='interrupted'

def test_dedupe_revision_keeps_user_state():
    rid=news.claim('manual')
    assert news.persist(rid,[paper()])[0]['change']=='new'
    assert news.persist(rid,[paper()])==[]
    assert client.put('/api/news/papers/2611.12345',json={'starred':True,'is_read':True}).status_code==200
    db.execute("UPDATE news_runs SET status='completed',started=started-61 WHERE id=?",(rid,))
    second=news.claim('manual')
    assert news.persist(second,[paper(2)])[0]['change']=='updated'
    row=db.one('SELECT * FROM news_papers WHERE id=?',('2611.12345',))
    assert row['version']==2 and row['starred']==1 and row['is_read']==1
    assert news.persist(second,[paper(1)])==[]

def test_feed_validation_and_normalization():
    xml='''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:o="http://a9.com/-/spec/opensearch/1.1/"><o:totalResults>1</o:totalResults><entry><id>http://arxiv.org/abs/2611.12345v2</id><title>Agent memory</title><summary>Research abstract</summary><published>2026-11-10T00:00:00Z</published><updated>2026-11-16T00:00:00Z</updated><author><name>Author</name></author></entry></feed>'''
    papers,total=news.parse_feed(xml)
    assert total==1 and papers[0]['version']==2 and papers[0]['url'].startswith('https://arxiv.org/')
    with pytest.raises(ValueError):news.parse_feed(xml.replace('http://arxiv.org/abs/2611.12345v2','http://arxiv.org/api/errors'))
    assert news.relevance({'title':'Multi agent research','abstract':''},['multi-agent'])==['multi-agent']

def test_failed_source_is_not_empty_success(monkeypatch):
    async def bad(_):raise ValueError('source unavailable')
    monkeypatch.setattr(news,'fetch_papers',bad)
    rid=news.claim();asyncio.run(news.execute(rid))
    row=db.one('SELECT * FROM news_runs WHERE id=?',(rid,))
    assert row['status']=='failed' and 'unavailable' in row['error']

def test_model_failure_preserves_real_papers(monkeypatch):
    async def fetch(_):return [paper()],{'fetched':1,'source_total':1,'truncated':False}
    async def bad(*_):raise news.engine.OutputError('truncated','truncated',{'prompt_tokens':123,'completion_tokens':456})
    monkeypatch.setattr(news,'fetch_papers',fetch)
    monkeypatch.setattr(news.engine,'provider',bad)
    monkeypatch.setattr(db,'settings',lambda:{'api_key':'test','model':'mock'})
    rid=news.claim();asyncio.run(news.execute(rid))
    row=db.one('SELECT * FROM news_runs WHERE id=?',(rid,));r=json.loads(row['result'])
    assert row['status']=='completed' and r['digest']['status']=='truncated'
    assert r['digest']['input_tokens']==123 and r['digest']['calls']==1
    assert client.get('/api/news').json()['total']==1

def test_digest_persists_and_filter(monkeypatch):
    async def fetch(_):return [paper()],{'fetched':1}
    async def model(*_):return json.dumps({'items':[{'id':'2611.12345','title_zh':'智能体记忆','summary':'摘要','reason':'主题相关'}]}),{'prompt_tokens':10,'completion_tokens':20}
    monkeypatch.setattr(news,'fetch_papers',fetch);monkeypatch.setattr(news.engine,'provider',model)
    monkeypatch.setattr(db,'settings',lambda:{'api_key':'test','model':'mock'})
    rid=news.claim();asyncio.run(news.execute(rid))
    data=client.get('/api/news?q=Agent').json()
    assert data['papers'][0]['paper']['digest']['version']==1
    assert client.get('/api/news?starred=true').json()['total']==0

def test_settings_reject_query_injection():
    assert client.put('/api/news/settings',json={'topics':['agent" OR all:*']}).status_code==400
    r=client.put('/api/news/settings',json={'topics':['agent memory'],'hour':9})
    assert r.status_code==200 and r.json()['timezone']=='Asia/Shanghai'

def test_tick_uses_same_lock(monkeypatch):
    monkeypatch.setattr(news,'launch',lambda rid:None)
    monkeypatch.setattr(news,'local_now',lambda now=None:datetime(2026,11,16,10,tzinfo=news.BEIJING))
    assert client.post('/api/news/tick').json()['status']=='running'
    assert client.post('/api/news/tick').json()['status']=='not_due'
