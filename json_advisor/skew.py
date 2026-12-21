"""Independent K=1 stress test: a frequent lookup and two scans."""
import argparse
import json
import math
import random
import statistics
import time
from .experiment import ROOT, connection, ensure_owned, make, size
from .core import REGISTRY, rewrite, used_fields
from .extended import feasible, writes

N = 2000
BUDGET = dict(k=1, storage=1.5, write=2.0)
WEIGHTS = dict(lookup=1000, grouping=100, ranking=50)
FIELDS = dict(lookup='year', grouping='source', ranking='citations')
SEED = 41037
REPEATS = dict(train=3, test=10)


def workload(test):
    e = {f:'('+REGISTRY[f].expression+')' for f in FIELDS.values()}
    start, lower, top = (1001,201,100) if test else (1,1,50)
    return {
        'lookup': f"SELECT {e['year']} FROM documents WHERE id >= {start} ORDER BY id LIMIT 1",
        'grouping': f"SELECT {e['source']} AS src,count(*) FROM documents WHERE id >= {lower} GROUP BY 1 ORDER BY 1 NULLS FIRST",
        'ranking': f"SELECT id,{e['citations']} AS c FROM documents ORDER BY c DESC NULLS LAST,id LIMIT {top}",
    }


def plan():
    return dict(n=N,budget=BUDGET,weights=WEIGHTS,fields=FIELDS,repeats=REPEATS,
                seed=SEED,threshold=.05,train=workload(False),test=workload(True))


def choose(resources, train):
    base = resources['base']
    valid = [f for f in FIELDS.values() if feasible(resources[f],BUDGET,base)]
    ordered = sorted(FIELDS,key=lambda q:(-WEIGHTS[q],FIELDS[q]))
    frequency = next((FIELDS[q] for q in ordered if FIELDS[q] in valid),'base')
    best = min(['base']+valid,key=lambda f:(train[f],f))
    greedy = best if train[best] <= .95*train['base'] else 'base'
    return dict(frequency=frequency,greedy=greedy,oracle=best)


def summarize(rows,phase):
    assert len(rows)==len(WEIGHTS)*4*REPEATS[phase]
    medians = {}
    for f in ['base',*FIELDS.values()]:
        medians[f] = {}
        for q in WEIGHTS:
            samples = sorted((r['round'],r['ms']) for r in rows if r['field']==f and r['query']==q)
            assert [i for i,_ in samples]==list(range(REPEATS[phase]))
            medians[f][q] = statistics.median(v for _,v in samples)
    scores = {f:sum(v[q]*w for q,w in WEIGHTS.items())/1000 for f,v in medians.items()}
    return dict(medians_ms=medians,seconds=scores)


def save(path,data):
    path.write_text(json.dumps(data,indent=2),encoding='utf8')


def run(out):
    out.mkdir(exist_ok=False,parents=True)
    save(out/'plan.json',plan())
    c = connection()
    ensure_owned(c)
    assert c.execute('SELECT count(*) FROM research.documents WHERE id<=2000').fetchone()[0]==N
    tables = {f:'skew_'+f for f in ['base',*FIELDS.values()]}
    resources = {}
    for f,table in tables.items():
        fields = [] if f=='base' else [f]
        t = time.perf_counter()
        migration,_ = make(c,table,N,fields)
        resources[f] = dict(fields=fields,**size(c,table),writes=writes(c,table,N),
                            migration_ms=migration,probe_s=time.perf_counter()-t)
    save(out/'resources.json',resources)
    rng = random.Random(SEED)
    for phase in ('train','test'):
        queries = workload(phase=='test')
        assert all(used_fields(sql)=={FIELDS[q]} for q,sql in queries.items())
        jobs = {(f,q):rewrite(sql,tables[f],resources[f]['fields'])
                for f in tables for q,sql in queries.items()}
        expected = {q:c.execute(jobs['base',q]).fetchall() for q in queries}
        journal = []
        for i in range(-1,REPEATS[phase]):
            order = list(jobs)
            rng.shuffle(order)
            for f,q in order:
                t = time.perf_counter_ns()
                result = c.execute(jobs[f,q]).fetchall()
                ms = (time.perf_counter_ns()-t)/1e6
                assert result==expected[q], (f,q,i)
                journal.append(dict(round=i,field=f,query=q,ms=ms,matched=True))
        save(out/(phase+'.json'),journal)
        report = summarize([r for r in journal if r['round']>=0],phase)
        if phase=='train':
            selection = choose(resources,report['seconds'])
            save(out/'selection.json',selection)
            print('locked before validation:',selection,flush=True)
    c.close()


def read(out,name):
    return json.loads((out/(name+'.json')).read_text(encoding='utf8'))


def analyze(out):
    assert read(out,'plan')==plan()
    resources = read(out,'resources')
    data = {}
    for phase in REPEATS:
        rows = read(out,phase)
        assert all(r['matched'] for r in rows) and len(rows)==12*(REPEATS[phase]+1)
        data[phase] = summarize([r for r in rows if r['round']>=0],phase)
    choice = choose(resources,data['train']['seconds'])
    assert choice==read(out,'selection')
    f,g = choice['frequency'],choice['greedy']
    times = data['test']['seconds']
    delta = times[f]-times[g]
    # Incremental DB time outside the common J0, including the greedy warm-up.
    probes = sum(r['probe_s'] for k,r in resources.items() if k!='base')
    greedy = probes + sum(r['ms']/1000 for r in read(out,'train') if r['field']!='base')
    frequency = 0
    for q in sorted(FIELDS,key=lambda q:(-WEIGHTS[q],FIELDS[q])):
        frequency += resources[FIELDS[q]]['probe_s']
        if FIELDS[q]==f: break
    data.update(choice=choice,frequency_probe_s=frequency,greedy_probe_s=greedy,
                saving_pct=100*delta/times[f],speedup=times[f]/times[g],
                payback=math.ceil((greedy-frequency)/delta) if delta>0 else None)
    return data


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--collect',action='store_true')
    parser.add_argument('--folder',default='skew')
    args = parser.parse_args()
    if not args.folder.replace('_','').isalnum(): parser.error('Invalid folder')
    out = ROOT/'results'/args.folder
    if args.collect: run(out)
    result = analyze(out)
    if args.collect: save(out/'summary.json',result)
    else: assert read(out,'summary')==result
    print(result)
