import itertools

import pytest

from json_advisor.comparison import (
    B, CAT, METHODS, N, OUT, PROFILES, analyze, choose, feasible,
    load, payback, ranks, score
)


def test_cutoffs_and_ties():
    data = {'c':[N,2], 'b':[N,200], 'a':[N,201],
            'd':[1199,250], 'e':[1200,201]}
    assert ranks('sinew',data) == ['a','e']
    assert ranks('density',data) == ['a','b','c','e','d']


@pytest.mark.parametrize('extra,saving,expected',[
    (9,3,3),(10,3,4),(1,0,None),(10,-1,None),(-1,5,0)])
def test_payback(extra,saving,expected):
    assert payback(extra,saving)==expected


def test_published_selection():
    profiles = load(OUT,'design')['profiles']
    for p,k in itertools.product(PROFILES,range(1,4)):
        assert choose('sinew',p,k,profiles)[0]=='source'
        assert choose('density',p,k,profiles)[0]==['citations','citations,kind','citations,kind,oa'][k-1]
        name,seen = choose('oracle',p,k,profiles)
        assert len(seen)==[9,37,93][k-1]
        possible = [r for r in CAT.values() if feasible(r,dict(B,k=k),CAT[''])]
        assert score(CAT[name],PROFILES[p])==min(score(r,PROFILES[p]) for r in possible)


def test_all_shifts_and_replay():
    result = analyze(OUT)
    assert result==load(OUT,'summary')
    assert len(result['scenarios'])==12
    shifts = result['transitions']
    assert len(shifts)==36*len(METHODS)
    assert len({(r['source'],r['target'],r['method'],r['k']) for r in shifts})==len(shifts)
    for r in shifts:
        assert r['source']!=r['target']
        if r['method'] in ('sinew','density','manual'):
            assert r['ratio']==1
