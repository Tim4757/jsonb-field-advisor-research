from json_advisor import skew as s


def test_queries_are_eligible():
    for test in (False,True):
        for name,query in s.workload(test).items():
            assert s.used_fields(query)=={s.FIELDS[name]}
            assert 'p_'+s.FIELDS[name] in s.rewrite(query,'skew_check',[s.FIELDS[name]])


def test_greedy_can_stay_with_base():
    resources=s.read(s.ROOT/'results/skew','resources')
    result=s.choose(resources,dict(base=100,year=96,source=97,citations=100))
    assert result==dict(frequency='year',greedy='base',oracle='year')


def test_constraints_apply_to_both():
    resources=s.read(s.ROOT/'results/skew','resources')
    resources['year']['total_bytes']=2*resources['base']['total_bytes']
    result=s.choose(resources,dict(base=100,year=20,source=40,citations=50))
    assert set(result.values())=={'source'}


def test_published_results():
    folder=s.ROOT/'results/skew'
    data=s.analyze(folder)
    assert data==s.read(folder,'summary')
    assert data['choice']==dict(frequency='year',greedy='source',oracle='source')
    assert round(data['saving_pct'],2)==60.46 and data['payback']==1
    rows=s.read(folder,'test')
    for i in range(10):
        def cycle(field):
            return sum(r['ms']*s.WEIGHTS[r['query']] for r in rows
                       if r['field']==field and r['round']==i)
        assert cycle('year')>cycle('source')>0
