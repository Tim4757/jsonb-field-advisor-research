import itertools
import pytest
from json_advisor import extended as e

def synthetic():
    records={}
    for k in range(4):
        for selected in itertools.combinations(sorted(e.REGISTRY),k):
            fields=set(selected)
            ms=100-20*('field' in fields)-10*('citations' in fields)-10*('year' in fields)
            if {'citations','year'}<=fields: ms-=70
            records[e.key(selected)]=dict(fields=list(selected),medians={'q':max(ms,1)},
                total_bytes=100+len(fields),writes={'op':{'median_ms':1}})
    return records

@pytest.mark.parametrize('k,expected',[(1,9),(2,37),(3,93)])
def test_exhaustive_counts_and_optimum(monkeypatch,k,expected):
    monkeypatch.setattr(e,'save',lambda *args:None)
    monkeypatch.setattr(e,'PROFILES',{'p':{'title':'test','weights':{'q':1}}})
    monkeypatch.setattr(e,'BUDGETS',[dict(name='K',k=k,storage=1.5,write=2)])
    cat=synthetic();s=e.choose(cat,[{'name':'q','fields':['field','citations','year']}])[0]
    assert s['exhaustive_evaluations']==expected
    oracle=s['methods']['oracle']
    assert oracle['train_gap_to_oracle_pct']==0
    assert oracle['train_weighted_ms']==min(r['medians']['q'] for r in cat.values() if len(r['fields'])<=k)
    assert len(s['methods']['greedy']['fields'])<=k

def test_greedy_can_miss_interacting_pair(monkeypatch):
    monkeypatch.setattr(e,'save',lambda *args:None)
    monkeypatch.setattr(e,'PROFILES',{'p':{'title':'test','weights':{'q':1}}})
    monkeypatch.setattr(e,'BUDGETS',[dict(name='K2',k=2,storage=1.5,write=2)])
    s=e.choose(synthetic(),[{'name':'q','fields':['field','citations','year']}])[0]
    assert s['methods']['oracle']['fields']==['citations','year']
    assert 'field' in s['methods']['greedy']['fields']
    assert s['methods']['greedy']['train_gap_to_oracle_pct']>0

def test_strict_budget_and_empty_feasible(monkeypatch):
    monkeypatch.setattr(e,'save',lambda *args:None)
    monkeypatch.setattr(e,'PROFILES',{'p':{'title':'test','weights':{'q':1}}})
    monkeypatch.setattr(e,'BUDGETS',[dict(name='tight',k=3,storage=1,write=1)])
    s=e.choose(synthetic(),[{'name':'q','fields':['field','citations','year']}])[0]
    assert s['methods']['frequency']['fields']==[]
    assert s['methods']['greedy']['fields']==[]
    assert s['methods']['oracle']['fields']==[]
    assert not s['methods']['manual']['feasible']

def test_budget_boundaries():
    base=synthetic()[''];record=dict(base,total_bytes=110)
    assert e.feasible(record,dict(k=0,storage=1.1,write=1),base)
    assert not e.feasible(record,dict(k=0,storage=1.09,write=1),base)
