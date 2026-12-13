"""Checkpointed exhaustive search, workload sensitivity and real-data scaling.

Previous experiment files and tables are retained. Search is exhaustive over
the eight registered scalar fields, at most three columns, without indexes.
"""
import argparse
import csv
import datetime as dt
import gzip
import itertools
import json
import random
import statistics as stats
import time
from collections import Counter
from pathlib import Path
from psycopg.types.json import Jsonb
from .core import REGISTRY, rewrite
from .experiment import ROOT, connection, ensure_owned, make, size

OUT=ROOT/'results/extended'
PROFILES={
    'balanced':{'title':'Исходная смешанная нагрузка','weights':{
        'year_eq':12,'lang_eq':8,'type_eq':7,'status_eq':9,'topic_eq':12,
        'source_group':5,'citation_top':17,'year_group':8,'oa_eq':5,'mixed':10,'document_read':2}},
    'filters':{'title':'Преобладание фильтров','weights':{
        'year_eq':20,'lang_eq':20,'type_eq':20,'status_eq':20,'topic_eq':20,
        'source_group':1,'citation_top':1,'year_group':1,'oa_eq':20,'mixed':2,'document_read':1}},
    'analytics':{'title':'Группировки и сортировка','weights':{
        'year_eq':1,'lang_eq':1,'type_eq':1,'status_eq':1,'topic_eq':1,
        'source_group':25,'citation_top':25,'year_group':25,'oa_eq':1,'mixed':1,'document_read':1}},
    'limited':{'title':'Частый LIMIT и редкие полные проходы','weights':{
        'year_eq':1,'lang_eq':1,'type_eq':10,'status_eq':1,'topic_eq':1,
        'source_group':5,'citation_top':5,'year_group':1,'oa_eq':1,'mixed':1,'document_read':100}}
}
BUDGETS=[
    dict(name='K1',k=1,storage=1.5,write=2.0),
    dict(name='K2',k=2,storage=1.5,write=2.0),
    dict(name='K3',k=3,storage=1.5,write=2.0),
    dict(name='storage_tight',k=3,storage=1.002,write=2.0),
    dict(name='write_tight',k=3,storage=1.5,write=1.10),
]

def save(name,data):
    OUT.mkdir(parents=True,exist_ok=True)
    path=OUT/name
    temporary=path.with_suffix(path.suffix+'.pending')
    temporary.write_text(json.dumps(data,indent=2,ensure_ascii=False,default=str),encoding='utf-8')
    temporary.replace(path)

def read(name,default=None):
    path=OUT/name
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default

def key(fields): return ','.join(sorted(fields))

def score(record,profile):
    return sum(profile['weights'][q]*record['medians'][q] for q in profile['weights'])

def measure(c,table,fields,queries,repeats,reference=None,seed=42):
    prepared={q['name']:rewrite(q['sql'],table,fields) for q in queries}
    checks=0
    # This first pass is warmup and checks whole results, never a timed sample.
    for q in queries:
        rows=c.execute(prepared[q['name']]).fetchall()
        if reference is not None:
            assert rows==reference[q['name']], f"Different results: {table}/{q['name']}"
            checks+=1
    jobs=[q['name'] for _ in range(repeats) for q in queries]
    random.Random(seed).shuffle(jobs)
    raw=[]
    for name in jobs:
        start=time.perf_counter_ns()
        c.execute(prepared[name]).fetchall()
        raw.append(dict(query=name,ms=(time.perf_counter_ns()-start)/1e6))
    samples={q['name']:[r['ms'] for r in raw if r['query']==q['name']] for q in queries}
    return dict(medians={name:stats.median(s) for name,s in samples.items()},
        samples=samples,raw=raw,checks=checks,repeats=repeats,warmup=1)

def reference(c,table,queries):
    return {q['name']:c.execute(rewrite(q['sql'],table)).fetchall() for q in queries}

def writes(c,table,n,repeats=3):
    operations={
        'insert':f'INSERT INTO research.{table} (id,payload) SELECT id+{n+1000000},payload FROM research.documents WHERE id <= 100',
        'update_citations':f"UPDATE research.{table} SET payload=jsonb_set(payload,'{{cited_by_count}}',to_jsonb(123::int),true) WHERE id <= 100",
        'update_other':f"UPDATE research.{table} SET payload=jsonb_set(payload,'{{research_note}}',to_jsonb('benchmark'::text),true) WHERE id <= 100",
        'replace':f'UPDATE research.{table} d SET payload=s.payload FROM research.documents s WHERE d.id=s.id AND d.id <= 100',
    }
    result={}
    for name,sql in operations.items():
        samples=[]
        for _ in range(repeats):
            c.execute('BEGIN')
            try:
                start=time.perf_counter_ns();c.execute(sql)
                samples.append((time.perf_counter_ns()-start)/1e6)
            finally: c.execute('ROLLBACK')
            # Stats are unchanged after rollback. No expensive repeated ANALYZE.
            c.execute(f'VACUUM research.{table}')
        result[name]=dict(median_ms=stats.median(samples),samples_ms=samples)
    return result

def enumerate_sets(c,queries,n=2000,repeats=3):
    catalog=read('catalog.json',{})
    all_sets=[combo for k in range(4) for combo in itertools.combinations(sorted(REGISTRY),k)]
    order=all_sets[1:];random.Random(20261007).shuffle(order);order=[()]+order
    make(c,'ext_reference',n)
    expected=reference(c,'ext_reference',queries)
    for fields in order:
        signature=key(fields)
        if signature in catalog: continue
        started=time.perf_counter()
        migration,_=make(c,'ext_trial',n,fields)
        record=measure(c,'ext_trial',fields,queries,repeats,expected,seed=4242+len(catalog))
        record.update(fields=list(fields),n=n,**size(c,'ext_trial'),
            writes=writes(c,'ext_trial',n),migration_ms=migration)
        record['elapsed_seconds']=time.perf_counter()-started
        record['measured_at']=dt.datetime.now(dt.timezone.utc).isoformat()
        catalog[signature]=record;save('catalog.json',catalog)
        print('catalog',len(catalog),'/ 93',signature or '(empty)',round(record['elapsed_seconds'],1),'s',flush=True)
    assert len(catalog)==93
    return catalog

def feasible(record,budget,base):
    return (len(record['fields'])<=budget['k'] and
        record['total_bytes']/base['total_bytes']<=budget['storage'] and
        sum(x['median_ms'] for x in record['writes'].values())/
        sum(x['median_ms'] for x in base['writes'].values())<=budget['write'])

def choose(catalog,queries):
    base=catalog[''];scenarios=[]
    for pname,profile in PROFILES.items():
        frequency=Counter()
        for q in queries:
            for field in q['fields']: frequency[field]+=profile['weights'][q['name']]
        ranked=sorted(REGISTRY,key=lambda f:(-frequency[f],f))
        for budget in BUDGETS:
            allowed=[r for r in catalog.values() if feasible(r,budget,base)]
            oracle=min(allowed,key=lambda r:(score(r,profile),key(r['fields'])))
            selected=[];history=[];evaluations=0
            while len(selected)<budget['k']:
                proposals=[catalog[key(selected+[field])] for field in REGISTRY if field not in selected]
                evaluations+=len(proposals)
                valid=[r for r in proposals if feasible(r,budget,base) and
                    score(r,profile)<=score(catalog[key(selected)],profile)*.95]
                if not valid: break
                best=min(valid,key=lambda r:(score(r,profile),key(r['fields'])))
                selected=best['fields'];history.append(list(selected))
            freq=[]
            for field in ranked:
                if len(freq)==budget['k']: break
                proposed=freq+[field]
                if feasible(catalog[key(proposed)],budget,base): freq=proposed
            manual=['citations','year','field'][:budget['k']]
            methods={'greedy':selected,'frequency':freq,'manual':manual,'oracle':oracle['fields']}
            scenario=dict(profile=pname,title=profile['title'],budget=budget,
                frequency_weights=dict(frequency),greedy_path=history,greedy_evaluations=evaluations,
                exhaustive_evaluations=sum(len(r['fields'])<=budget['k'] for r in catalog.values()),methods={})
            for name,fields in methods.items():
                record=catalog[key(fields)]
                scenario['methods'][name]=dict(fields=sorted(fields),feasible=feasible(record,budget,base),
                    train_weighted_ms=score(record,profile),
                    train_gap_to_oracle_pct=(score(record,profile)/score(oracle,profile)-1)*100,
                    train_speedup=score(base,profile)/score(record,profile),
                    storage_ratio=record['total_bytes']/base['total_bytes'],
                    write_ratio=sum(x['median_ms'] for x in record['writes'].values())/
                        sum(x['median_ms'] for x in base['writes'].values()))
            scenarios.append(scenario)
    save('scenarios.json',scenarios)
    return scenarios

def evaluate(c,scenarios,queries,n=2000,repeats=10):
    results=read('evaluation.json',{})
    fields={key(m['fields']) for s in scenarios for m in s['methods'].values()}|{''}
    order=sorted(fields);random.Random(9182).shuffle(order)
    make(c,'ext_reference',n)
    expected=reference(c,'ext_reference',queries)
    for signature in order:
        if signature in results: continue
        selected=signature.split(',') if signature else []
        make(c,'ext_eval',n,selected)
        record=measure(c,'ext_eval',selected,queries,repeats,expected,seed=1122+len(results))
        record.update(fields=selected,n=n,**size(c,'ext_eval'))
        results[signature]=record;save('evaluation.json',results)
        print('evaluation',len(results),'/',len(order),signature or '(empty)',flush=True)
    for scenario in scenarios:
        profile=PROFILES[scenario['profile']]
        for method in scenario['methods'].values():
            method['test_weighted_ms']=score(results[key(method['fields'])],profile)
            method['test_speedup']=score(results[''],profile)/method['test_weighted_ms']
        oracle_score=scenario['methods']['oracle']['test_weighted_ms']
        for method in scenario['methods'].values():
            method['test_gap_to_training_oracle_pct']=(method['test_weighted_ms']/oracle_score-1)*100
    save('scenarios.json',scenarios)
    return results

def load_full(c):
    count=c.execute('SELECT count(*) FROM research.documents').fetchone()[0]
    manifest=json.loads((ROOT/'data/manifest.json').read_text(encoding='utf-8'))
    assert count<=manifest['count']
    # Check every existing document against the saved snapshot, not only id=1.
    existing=c.execute('SELECT id,payload FROM research.documents ORDER BY id').fetchall()
    with gzip.open(ROOT/'data/openalex_works.jsonl.gz','rt',encoding='utf-8') as f:
        for i,(_,payload) in enumerate(existing,1):
            assert existing[i-1][0]==i and json.loads(next(f))==payload
        del existing
        if count<manifest['count']:
            with c.cursor() as cur,cur.copy('COPY research.documents (id,payload) FROM STDIN') as copy:
                for i,line in enumerate(f,count+1): copy.write_row((i,Jsonb(json.loads(line))))
    c.execute('VACUUM (ANALYZE) research.documents')
    actual=c.execute('SELECT count(*) FROM research.documents').fetchone()[0]
    assert actual==manifest['count']
    print('loaded full real snapshot',actual,flush=True)
    return actual

def scale(c,queries,repeats=10):
    full=load_full(c)
    selected=json.loads((ROOT/'results/selection.json').read_text(encoding='utf-8'))['selected']
    results=read('scaling.json',[])
    configs=[('J0',[],False,'projection'),('JE',selected,True,'expression'),
        ('MG',selected,False,'projection'),('MGI',selected,True,'projection')]
    for n in [10000,full]:
        make(c,'ext_scale_reference',n)
        expected=reference(c,'ext_scale_reference',queries)
        order=list(configs);random.Random(700+n).shuffle(order)
        for label,fields,indexed,kind in order:
            if any(r['n']==n and r['config']==label for r in results): continue
            table='ext_scale_'+label.lower()
            migration,idx=make(c,table,n,fields,indexed,kind)
            projection=fields if kind=='projection' else []
            record=measure(c,table,projection,queries,repeats,expected,seed=915+n+len(results))
            record.update(n=n,config=label,fields=fields,indexed=indexed,kind=kind,
                migration_ms=migration,index_build_ms=idx,**size(c,table),writes=writes(c,table,n))
            record['weighted_ms']=score(record,PROFILES['balanced'])
            record['plans']={q['name']:c.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+
                rewrite(q['sql'],table,projection)).fetchone()[0] for q in queries}
            results.append(record);save('scaling.json',results)
            print('scaling',n,label,round(record['weighted_ms'],2),'weighted ms',flush=True)
    return results

def export_csv(catalog,evaluation,scaling):
    with (OUT/'measurements.csv').open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['stage','config','n','query','ms']);writer.writeheader()
        for stage,records in [('search',catalog.items()),('evaluation',evaluation.items()),
            ('scaling',[(str(r['n'])+'/'+r['config'],r) for r in scaling])]:
            for signature,record in records:
                for raw in record['raw']: writer.writerow(dict(stage=stage,config=signature,n=record['n'],**raw))

def main():
    global OUT
    p=argparse.ArgumentParser();p.add_argument('--stage',choices=['search','evaluate','scale','all'],default='all')
    p.add_argument('--output',help='New result directory for an independent rerun; existing checkpoints otherwise retained')
    args=p.parse_args()
    if args.output:
        OUT=(ROOT/args.output).resolve()
        assert OUT.is_relative_to(ROOT), 'Output must be inside the project'
    old=json.loads((ROOT/'results/workload.json').read_text(encoding='utf-8'))
    # Freeze the complete protocol before reading any new performance results.
    if not (OUT/'protocol.json').exists():
        save('protocol.json',dict(created_at=dt.datetime.now(dt.timezone.utc).isoformat(),
            profiles=PROFILES,budgets=BUDGETS,search_rows=2000,search_repeats=3,
            evaluation_repeats=10,scaling_repeats=10,warmup=1,
            universe=sorted(REGISTRY),max_columns=3,subsets=93,
            minimum_greedy_improvement=.05,indexed_search=False,
            writes='100 rows; 3 repeats; rolled back; VACUUM without ANALYZE after each repeat',
            training_queries=old['train'],heldout_queries=old['heldout'],
            note='Prespecified illustrative controlled workloads, not production frequencies. Exact enumeration of measured candidate scores, not a proof of noiseless or held-out optimality.'))
    assert read('protocol.json')['profiles']==PROFILES and read('protocol.json')['budgets']==BUDGETS
    c=connection();ensure_owned(c)
    if args.stage in ['all','search']:
        catalog=enumerate_sets(c,old['train']);choose(catalog,old['train'])
    if args.stage in ['all','evaluate']:
        evaluate(c,read('scenarios.json'),old['heldout'])
    if args.stage in ['all','scale']: scale(c,old['heldout'])
    catalog=read('catalog.json',{});evaluation=read('evaluation.json',{});scaling=read('scaling.json',[])
    if len(catalog)==93 and evaluation and len(scaling)==8:
        export_csv(catalog,evaluation,scaling)
        save('completion.json',dict(completed_at=dt.datetime.now(dt.timezone.utc).isoformat(),
            catalog_subsets=len(catalog),scenarios=len(read('scenarios.json')),
            unique_evaluated_sets=len(evaluation),scaling_configurations=len(scaling),
            query_comparisons=sum(r['checks'] for r in catalog.values())+
                sum(r['checks'] for r in evaluation.values())+sum(r['checks'] for r in scaling),
            passed=True))
    c.close()

if __name__=='__main__': main()
