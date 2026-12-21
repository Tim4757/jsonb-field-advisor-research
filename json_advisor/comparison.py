"""Compare projection policies on a frozen candidate catalogue and new validation runs."""
import argparse
import itertools
import json
import math
import random
import statistics
import time
from pathlib import Path
from .extended import (ROOT, REGISTRY, read, key, score, feasible, make, measure,
                       connection, ensure_owned, reference, PROFILES, BUDGETS)

OUT = ROOT / 'results' / 'comparison'
CAT = read('catalog.json')
PROTOCOL = read('protocol.json')
assert PROTOCOL['profiles'] == PROFILES and len(CAT) == 93
N = PROTOCOL['search_rows']
B = BUDGETS[2]

def write(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf8')
    tmp.replace(path)

def profile(c, mode):
    parts = []
    for field in REGISTRY.values():
        parts.append(f'count({field.expression})')
        if mode == 'sinew':
            parts.append(f'count(distinct {field.expression})')
    row = c.execute('SELECT '+','.join(parts)+' FROM research.documents WHERE id<=%s',(N,)).fetchone()
    stride = 2 if mode == 'sinew' else 1
    return {f:list(row[i*stride:(i+1)*stride]) for i,f in enumerate(REGISTRY)}

def ranks(mode, data):
    order = sorted(data, key=lambda x:(-data[x][0],x))
    if mode == 'sinew':
        order = [x for x in order if data[x][0] >= N*.6 and data[x][1]>200]
    return order

def choose(method, p, k, profiles):
    opts = PROFILES[p]
    seen = set()
    selected = []
    def valid(fields):
        name = key(fields)
        seen.add(name)
        return feasible(CAT[name],dict(B,k=k),CAT[''])
    def cost(name):
        return score(CAT[name],opts),name
    if method == 'oracle':
        names = [name for name,r in CAT.items() if len(r['fields'])<=k and valid(r['fields'])]
        return min(names,key=cost),seen
    if method == 'greedy':
        for _ in range(k):
            candidates = [key(selected+[f]) for f in REGISTRY if f not in selected and valid(selected+[f])]
            if not candidates: break
            best = min(candidates,key=cost)
            if cost(best)[0] > .95*cost(key(selected))[0]: break
            selected = CAT[best]['fields']
    else:
        if method == 'frequency':
            w = {f:sum(opts['weights'][q['name']] for q in PROTOCOL['training_queries']
                       if f in q['fields']) for f in REGISTRY}
            order = sorted(w,key=lambda f:(-w[f],f))
        elif method == 'manual':
            order = ['citations','year','field']
        else:
            order = ranks(method,profiles[method])
        for f in order:
            if len(selected)==k: break
            if valid(selected+[f]): selected = selected+[f]
    return key(selected),seen

METHODS = ['sinew','density','frequency','greedy','oracle','manual']
def collect(out):
    out.mkdir(parents=True,exist_ok=False)
    c = connection()
    ensure_owned(c)
    assert c.execute('select count(*) from research.documents where id<=%s',(N,)).fetchone()[0]==N
    profiles, times = {}, {'density':[], 'sinew':[]}
    for i in range(4):
        for m in (['density','sinew'] if i%2 else ['sinew','density']):
            start = time.perf_counter()
            profiles[m] = profile(c,m)
            if i: times[m].append(time.perf_counter()-start)
            print(m,i,profiles[m],times[m],flush=True)
    names = {''}
    for p,k,m in itertools.product(PROFILES,range(1,4),METHODS):
        names.add(choose(m,p,k,profiles)[0])
    names.update(f for f,x in profiles['density'].items() if x[0]==N)
    order = sorted(names)
    random.Random(7319).shuffle(order)
    write(out/'design.json',dict(profiles=profiles,seconds=times,order=order,
          server=c.execute('show server_version').fetchone()[0],n=N,repeats=10))
    queries = PROTOCOL['heldout_queries']
    make(c,'compare_ref',N)
    expected = reference(c,'compare_ref',queries)
    records = {}
    for i,name in enumerate(order):
        fields = CAT[name]['fields']
        migration,_ = make(c,'compare_trial',N,fields)
        r = measure(c,'compare_trial',fields,queries,10,expected,seed=9000+i)
        r['migration_ms'] = migration
        records[name] = r
        write(out/'validation.json',records)
        print(i+1,len(order),name,round(migration),flush=True)
    c.close()


def load(out,name):
    return json.loads((out/(name+'.json')).read_text(encoding='utf8'))

def checks(out):
    """Time the size/write checks alone for policies not requiring read probes."""
    from .extended import size,writes
    d = load(out,'design')
    profiles = d['profiles']
    required = set()
    for p,k,m in itertools.product(PROFILES,range(1,4),METHODS):
        if m not in ('greedy','oracle'):
            required.update(choose(m,p,k,profiles)[1])
    c = connection()
    ensure_owned(c)
    data = {}
    order = sorted(required)
    random.Random(102).shuffle(order)
    for name in order:
        t = time.perf_counter()
        migration,_ = make(c,'compare_resource',N,CAT[name]['fields'])
        info = size(c,'compare_resource')
        samples = writes(c,'compare_resource',N)
        data[name] = dict(seconds=time.perf_counter()-t,migration_ms=migration,
                          size=info,writes=samples)
        write(out/'resources.json',data)
        print(name,round(data[name]['seconds'],3),flush=True)
    c.close()
    # Microbenchmark online selection when all measurement tables are already loaded.
    warm = []
    for p,k,m in itertools.product(PROFILES,range(1,4),METHODS):
        runs = []
        for _ in range(7):
            t = time.perf_counter_ns()
            for _ in range(50):
                choose(m,p,k,profiles)
            runs.append((time.perf_counter_ns()-t)/50000)
        warm.append(dict(profile=p,k=k,method=m,microseconds=runs))
    write(out/'warm.json',warm)

def payback(extra,saved):
    return max(0,math.ceil(extra/saved)) if saved>0 else None

def analyze(out):
    d = load(out,'design')
    tests = load(out,'validation')
    resources = load(out,'resources')
    warm = {(r['profile'],r['k'],r['method']):statistics.median(r['microseconds'])
            for r in load(out,'warm')}
    assert list(tests)==d['order'] and set(d['profiles']['density'])==set(REGISTRY)
    for name,r in tests.items():
        assert r['checks']==11 and len(r['raw'])==110 and r['repeats']==10
        for q,median in r['medians'].items():
            values=[x['ms'] for x in r['raw'] if x['query']==q]
            assert len(values)==10 and statistics.median(values)==median
    def seconds(name,p):
        return score(tests[name],PROFILES[p])/1000
    original = {(s['profile'],s['budget']['k']):s['methods'] for s in read('scenarios.json')
                if s['budget']['name'] in ('K1','K2','K3')}
    scenarios = []
    for p,k in itertools.product(PROFILES,range(1,4)):
        methods = {}
        for m in METHODS:
            name,seen = choose(m,p,k,d['profiles'])
            if m in original[p,k]:
                assert name==key(original[p,k][m]['fields'])
            assert feasible(CAT[name],dict(B,k=k),CAT[''])
            # J0 is shared and omitted for all methods. No held-out times used in selection.
            seen = sorted(seen-{''})
            stat_s = statistics.median(d['seconds'][m]) if m in d['seconds'] else 0
            probe_s = sum(CAT[x]['elapsed_seconds'] if m in ('greedy','oracle')
                          else resources[x]['seconds'] for x in seen)
            us = warm[p,k,m]
            methods[m] = dict(fields=name,probes=seen,statistics_s=stat_s,probes_s=probe_s,
                cached_us=us,estimated_s=probe_s+stat_s+us/1e6,
                read_s=seconds(name,p),speedup=seconds('',p)/seconds(name,p),
                build_s=tests[name]['migration_ms']/1000)
        g = methods['greedy']
        for m,r in methods.items():
            r['gap_vs_train_winner_pct']=100*(r['read_s']/methods['oracle']['read_s']-1)
            r['greedy_saving_s']=r['read_s']-g['read_s']
            extra = g['estimated_s']-r['estimated_s']
            r['greedy_payback_runs']=payback(extra,r['greedy_saving_s'])
            r['with_test_build_runs']=payback(extra+g['build_s']-r['build_s'],r['greedy_saving_s'])
        scenarios.append(dict(profile=p,k=k,base_s=seconds('',p),methods=methods))
    shifts = []
    for s in scenarios:
        for target in PROFILES:
            if target == s['profile']: continue
            current = next(x for x in scenarios if x['profile']==target and x['k']==s['k'])
            for m,r in s['methods'].items():
                actual = seconds(r['fields'],target)
                adapted = current['methods'][m]['read_s']
                shifts.append(dict(k=s['k'],source=s['profile'],target=target,method=m,
                    frozen_read_s=actual,reselected_read_s=adapted,
                    frozen_speedup=seconds('',target)/actual,ratio=actual/adapted,
                    greedy_saving_s=actual-seconds(s['methods']['greedy']['fields'],target)))
    # Sensitivity to the arbitrary ordering of equally populated fields.
    tied = sorted(x for x,v in d['profiles']['density'].items() if v[0]==N)
    ties = []
    for p,k in itertools.product(PROFILES,range(1,4)):
        speeds = {key(t):score(CAT[''],PROFILES[p])/score(CAT[key(t)],PROFILES[p])
                  for t in itertools.combinations(tied,k) if feasible(CAT[key(t)],B,CAT[''])}
        ties.append(dict(profile=p,k=k,train_speedups=speeds,
                         test_k1={x:seconds('',p)/seconds(x,p) for x in tied} if k==1 else {}))
    return dict(scenarios=scenarios,transitions=shifts,ties=ties)

if __name__ == '__main__':
    a = argparse.ArgumentParser()
    a.add_argument('--collect',action='store_true')
    a.add_argument('--folder',default='comparison', type=str)
    a.add_argument('--resources',action='store_true')
    a.add_argument('--summarize',action='store_true')
    args = a.parse_args()
    if not args.folder.replace('_','').isalnum(): a.error('Use a new simple folder name')
    out = OUT.parent / args.folder
    if args.collect: collect(out)
    if args.resources or args.collect:
        if (out/'warm.json').exists(): raise FileExistsError('Use a new folder')
        checks(out)
    result = analyze(out)
    if args.summarize or args.collect or args.resources:
        write(out/'summary.json',result)
    else:
        assert result==load(out,'summary')
        print('OK: 17 configurations, 1870 timings, 12 scenarios, 216 transfer comparisons')
