import asyncio
import json
import httpx
import pytest
from fastapi.testclient import TestClient
from app import publications as pub, news, library, store as db
from app.main import app

client=TestClient(app)


def work(key='acl'):
    sid,label=pub.VENUES[key]
    loc={'source':{'id':'https://openalex.org/'+sid,'display_name':label},
         'is_published':True,'version':'publishedVersion',
         'landing_page_url':'https://aclanthology.org/2024.acl-long.747/',
         'pdf_url':'https://aclanthology.org/2024.acl-long.747.pdf'}
    return {'id':'https://openalex.org/W99999','title':'Agent memory evaluation',
            'publication_date':'2024-08-01','publication_year':2024,
            'abstract_inverted_index':{'Agent':[0],'memory':[1]},
            'primary_location':loc,'locations':[loc],
            'authorships':[{'author':{'display_name':'Researcher'}}]}


def test_formal_evidence_and_missing_abstract():
    w=work();p=pub.parse_work(w,['agent memory'],news.relevance)
    assert p['venue_key']=='acl' and p['publication_kind']=='conference'
    assert p['pdf_url'].endswith('.pdf') and p['provenance']['source_id']=='S4393915740'
    w['abstract_inverted_index']=None
    p=pub.parse_work(w,['agent memory'],news.relevance)
    assert p['abstract']=='' and p['abstract_status']=='missing'
    w['primary_location']['is_published']=False
    w['primary_location']['version']='submittedVersion'
    assert pub.parse_work(w,['agent memory'],news.relevance) is None


@pytest.mark.parametrize('index,status',[({'a':[0],'b':[0]},'invalid'),({'a':[1]},'incomplete'),({},'missing')])
def test_broken_abstract_is_not_invented(index,status):
    assert pub.abstract_text(index)==('',status)


def test_formal_does_not_use_preprint_pdf_or_unsafe_link():
    w=work();w['primary_location']['pdf_url']='https://arxiv.org/pdf/1234.12345'
    w['primary_location']['landing_page_url']='javascript:alert(1)'
    p=pub.parse_work(w,['agent memory'],news.relevance)
    assert p['pdf_url'] is None and p['url']=='https://openalex.org/W99999'
    w['is_retracted']=True
    assert pub.parse_work(w,['agent memory'],news.relevance) is None


def test_venue_query_filters_before_paging_and_records_coverage():
    seen=[]
    def handler(request):
        seen.append(dict(request.url.params))
        return httpx.Response(200,json={'meta':{'count':301},'results':[work()]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await pub.fetch_venue(c,news.DEFAULT,'acl',news.relevance)
    papers,meta=asyncio.run(run())
    assert len(papers)==1 and meta['fetched']==2 and meta['truncated']
    assert [q['page'] for q in seen]==['1','2']
    assert 'primary_location.source.id:S4393915740' in seen[0]['filter']
    assert 'type:article' not in seen[0]['filter']


def test_source_failure_isolated_and_all_failed_visible(monkeypatch):
    async def bad(*args):raise httpx.ConnectError('unavailable')
    p=pub.parse_work(work(),['agent memory'],news.relevance)
    async def venue(c,s,key,match):
        if key=='neurips':raise ValueError('failed')
        return [p],{'source':'ACL','status':'completed','fetched':1,'matched':1,'source_total':1}
    monkeypatch.setattr(news,'fetch_arxiv',bad)
    monkeypatch.setattr(pub,'fetch_venue',venue)
    papers,meta=asyncio.run(news.fetch_papers(news.DEFAULT))
    assert len(papers)==1 and not meta['all_sources_failed']
    assert len(meta['source_errors'])==2 and meta['fetched']==1
    monkeypatch.setattr(pub,'fetch_venue',bad)
    papers,meta=asyncio.run(news.fetch_papers(news.DEFAULT))
    assert not papers and meta['all_sources_failed']


def test_partial_run_persists_and_filters_and_updates_metadata(monkeypatch):
    with db.connect() as c:
        c.execute('DELETE FROM news_changes');c.execute('DELETE FROM news_runs');c.execute('DELETE FROM news_papers')
    p=pub.parse_work(work(),['agent memory'],news.relevance)
    async def fetch(_):return [p],{'source_errors':[{'source':'arXiv','error':'HTTP 429'}]}
    monkeypatch.setattr(news,'fetch_papers',fetch)
    monkeypatch.setattr(news,'settings',lambda:news.DEFAULT|{'ai_summary':False})
    rid=news.claim();asyncio.run(news.execute(rid))
    assert db.one('SELECT status FROM news_runs WHERE id=?',(rid,))['status']=='partial'
    assert client.get('/api/news?source=acl').json()['total']==1
    assert client.get('/api/news?source=arxiv').json()['total']==0
    assert client.get('/api/news?source=unknown').status_code==400
    assert client.put('/api/news/papers/'+p['id'],json={'starred':True}).status_code==200
    p['pdf_url']='https://aclanthology.org/changed.pdf'
    assert news.persist(rid,[p])==[]
    row=client.get('/api/news?source=acl&starred=true').json()['papers'][0]
    assert row['paper']['pdf_url'].endswith('changed.pdf') and row['starred']==1


@pytest.mark.parametrize('host',['aclanthology.org','papers.nips.cc','papers.neurips.cc','proceedings.neurips.cc'])
def test_official_pdf_stream_and_redirect_limits(monkeypatch,host):
    original=httpx.AsyncClient
    for response,success in [(httpx.Response(200,content=b'%PDF-official'),True),
                             (httpx.Response(200,content=b'<html>Missing PDF</html>'),False),
                             (httpx.Response(302,headers={'location':'https://evil.example/p.pdf'}),False)]:
        monkeypatch.setattr(library.httpx,'AsyncClient',lambda **kw:original(transport=httpx.MockTransport(lambda _:response),**kw))
        source={'source':'OpenAlex','pdf_url':f'https://{host}/p.pdf'}
        if success:assert asyncio.run(library.download_pdf(source))==b'%PDF-official'
        else:
            with pytest.raises(ValueError):asyncio.run(library.download_pdf(source))
    assert not library.allowed_url(f'https://{host}.evil.example/p.pdf')


def test_empty_sources_rejected():
    assert client.put('/api/news/settings',json={'topics':['memory'],'sources':[]}).status_code==422
