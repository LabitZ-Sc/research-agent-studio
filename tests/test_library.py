import asyncio
import json
import time
import fitz
import httpx
import pytest
from fastapi.testclient import TestClient
from app import library,store as db,documents,engine
from app.main import app

client=TestClient(app)

def setup():
    pid=client.post('/api/projects',json={'name':'全文导入测试'}).json()['id']
    ident='2611.12345'
    p={'id':ident,'version':1,'title':'Long-term Agent Memory','authors':['Test'],'abstract':'Abstract only','published':'2026-11-01T00:00:00Z','updated':'2026-11-01T00:00:00Z','url':'https://arxiv.org/abs/'+ident+'v1','pdf_url':'https://arxiv.org/pdf/'+ident+'v1','categories':['cs.AI']}
    db.execute('INSERT OR REPLACE INTO news_papers VALUES(?,?,?,?,?,?,?)',(ident,1,db.dumps(p),time.time(),time.time(),0,0))
    return pid,p

def pdf():
    with fitz.open() as d:
        d.new_page().insert_text((70,70),'Full paper evidence: memory retrieval methodology.')
        d.new_page().insert_text((70,70),'Evaluation: limitations and benchmark conditions.')
        return d.tobytes()

def test_real_pdf_parse_provenance_and_dedup(monkeypatch):
    pid,p=setup();calls=[]
    async def download(_):calls.append(1);return pdf()
    monkeypatch.setattr(library,'download_pdf',download)
    url=f'/api/projects/{pid}/papers/from-news'
    r=client.post(url,json={'news_id':p['id']});assert r.status_code==200,r.text
    ident=r.json()['id'];detail=client.get('/api/papers/'+ident).json()
    assert detail['title']==p['title'] and detail['synthetic']==0
    assert {c['page'] for c in detail['chunks']}=={1,2}
    assert detail['source']['content_kind']=='pdf_text'
    assert all('Abstract only' not in c['content'] for c in detail['chunks'])
    repeat=client.post(url,json={'news_id':p['id']}).json()
    assert repeat['duplicate'] and repeat['id']==ident and len(calls)==1
    tid=engine.create_task(pid,'Compare memory mechanisms',paper_ids=[ident])
    frozen=json.loads(db.one('SELECT value FROM task_corpus WHERE task_id=?',(tid,))['value'])
    assert frozen[0]['source']['url']==p['url']
    client.delete('/api/papers/'+ident)
    assert not db.one('SELECT * FROM paper_sources WHERE paper_id=?',(ident,))
    assert json.loads(db.one('SELECT value FROM task_corpus WHERE task_id=?',(tid,))['value'])[0]['source']['id']==p['id']

def test_download_failure_does_not_import_abstract(monkeypatch):
    pid,p=setup()
    async def bad(_):raise ValueError('PDF unavailable')
    monkeypatch.setattr(library,'download_pdf',bad)
    r=client.post(f'/api/projects/{pid}/papers/from-news',json={'news_id':p['id']})
    assert r.status_code==400
    assert client.get(f'/api/projects/{pid}/papers').json()==[]

def test_cross_project_and_missing_news(monkeypatch):
    pid,p=setup()
    async def download(_):return pdf()
    monkeypatch.setattr(library,'download_pdf',download)
    assert client.post('/api/projects/missing/papers/from-news',json={'news_id':p['id']}).status_code==404
    assert client.post(f'/api/projects/{pid}/papers/from-news',json={'news_id':'missing'}).status_code==404
    second=client.post('/api/projects',json={'name':'第二项目'}).json()['id']
    a=client.post(f'/api/projects/{pid}/papers/from-news',json={'news_id':p['id']}).json()
    b=client.post(f'/api/projects/{second}/papers/from-news',json={'news_id':p['id']}).json()
    assert a['id']!=b['id']

@pytest.mark.parametrize('url',['http://arxiv.org/pdf/x','https://evil.example/pdf/x','https://arxiv.org.evil.example/x','https://user:password@arxiv.org/x','https://arxiv.org:8000/x','https://127.0.0.1/x'])
def test_download_host_restrictions(url):
    assert not library.allowed_url(url)

def test_download_rejects_html_and_external_redirect(monkeypatch):
    original=httpx.AsyncClient
    for response in (httpx.Response(200,content=b'<html>Error</html>'),httpx.Response(302,headers={'location':'https://example.com/file.pdf'})):
        monkeypatch.setattr(library.httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(lambda request:response),**kw))
        with pytest.raises(ValueError):asyncio.run(library.download_pdf({'id':'2611.12345','version':1}))

def test_scanned_pdf_not_imported(monkeypatch):
    pid,p=setup()
    async def scanned(_):
        with fitz.open() as d:d.new_page();return d.tobytes()
    monkeypatch.setattr(library,'download_pdf',scanned)
    assert client.post(f'/api/projects/{pid}/papers/from-news',json={'news_id':p['id']}).status_code==400
    assert client.get(f'/api/projects/{pid}/papers').json()==[]

def test_official_export_host_retried_on_network_failure(monkeypatch):
    hosts=[]
    async def attempt(source,host):
        hosts.append(host)
        if len(hosts)==1:raise httpx.ConnectError('connection failed')
        return b'%PDF-test'
    async def no_wait(_):pass
    monkeypatch.setattr(library,'_download_pdf',attempt)
    monkeypatch.setattr(library.asyncio,'sleep',no_wait)
    assert asyncio.run(library.download_pdf({'id':'2611.12345','version':1}))==b'%PDF-test'
    assert hosts==['arxiv.org','export.arxiv.org']
