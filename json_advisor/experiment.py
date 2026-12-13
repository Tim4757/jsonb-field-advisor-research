"""Reproducible controlled pilot on real OpenAlex JSON documents."""
import argparse
from collections import Counter
import csv
import datetime as dt
import gzip
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import platform
import random
import statistics as stats
import time
import psycopg
from psycopg.types.json import Jsonb
from pglast import parse_sql
from .core import FIELDS, REGISTRY, rewrite, used_fields

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'results'
DSN = os.environ.get('JSON_ADVISOR_DSN','host=127.0.0.1 port=55432 dbname=postgres user=json_research connect_timeout=10')

def save(name, data):
    OUT.mkdir(exist_ok=True)
    (OUT/name).write_text(json.dumps(data,indent=2,ensure_ascii=False,default=str),encoding='utf-8')

def value(row,path):
    for key in path:
        if not isinstance(row,dict) or key not in row:
            return None
        row = row[key]
    return row

def literal(v):
    if isinstance(v,bool): return 'TRUE' if v else 'FALSE'
    if isinstance(v,(int,float)): return str(v)
    return "'"+str(v).replace("'","''")+"'"

def workload(rows, phase):
    # Different parameter values in selection and held-out evaluation.
    expressions = {f.name:'('+f.expression+')' for f in FIELDS}
    e = expressions
    langs = [v for v,n in Counter(value(r,('language',)) for r in rows).most_common() if v]
    topics = [v for v,n in Counter(value(r,('primary_topic','field','display_name')) for r in rows).most_common() if v]
    lang = langs[min(phase,len(langs)-1)]
    topic = topics[min(phase,len(topics)-1)]
    year = 2021+phase
    threshold = (5,20)[phase]
    specs = [
        ('year_eq',12,f"SELECT count(*) FROM documents WHERE {e['year']} = {year}"),
        ('lang_eq',8,f"SELECT count(*) FROM documents WHERE {e['language']} = {literal(lang)}"),
        ('type_eq',7,f"SELECT count(*) FROM documents WHERE {e['kind']} = 'article'"),
        ('status_eq',9,f"SELECT count(*) FROM documents WHERE {e['status']} = '{('gold','closed')[phase]}'"),
        ('topic_eq',12,f"SELECT count(*) FROM documents WHERE {e['field']} = {literal(topic)}"),
        ('source_group',5,f"SELECT {e['source']} AS source, count(*) FROM documents GROUP BY {e['source']} ORDER BY source NULLS FIRST"),
        ('citation_top',17,f"SELECT id, {e['citations']} AS c FROM documents ORDER BY c DESC NULLS LAST, id LIMIT 50"),
        ('year_group',8,f"SELECT {e['year']} AS y, count(*) FROM documents GROUP BY {e['year']} ORDER BY y NULLS FIRST"),
        ('oa_eq',5,f"SELECT count(*) FROM documents WHERE {e['oa']} = {literal(bool(phase))}"),
        ('mixed',10,f"SELECT count(*) FROM documents WHERE {e['year']} >= {year} AND {e['citations']} >= {threshold}"),
        ('document_read',2,f"SELECT id, payload FROM documents WHERE {e['field']} = {literal(topic)} ORDER BY id LIMIT 20"),
    ]
    return [dict(name=n,weight=w,sql=s,fields=sorted(used_fields(s)),phase=phase) for n,w,s in specs]

def connection():
    c = psycopg.connect(DSN,autocommit=True)
    c.execute('SET search_path TO research, public')
    c.execute('SET jit=off')
    c.execute('SET max_parallel_workers_per_gather=0')
    c.execute("SET work_mem='32MB'")
    c.execute("SET statement_timeout='120s'")
    return c

def ensure_owned(c):
    # Fail closed if this is not the isolated cluster created for this task.
    if c.execute('SELECT current_user').fetchone()[0] != 'json_research':
        raise RuntimeError('Use the dedicated json_research cluster, never a production database')
    c.execute('CREATE SCHEMA IF NOT EXISTS research')

def load(c,rows):
    c.execute('CREATE TABLE IF NOT EXISTS research.documents (id bigint PRIMARY KEY, payload jsonb NOT NULL)')
    if c.execute('SELECT count(*) FROM research.documents').fetchone()[0]:
        raise RuntimeError('documents already populated: use --reuse, or a fresh dedicated cluster')
    with c.cursor() as cur, cur.copy('COPY research.documents (id,payload) FROM STDIN') as copy:
        for i,row in enumerate(rows,1):
            copy.write_row((i,Jsonb(row)))
    c.execute('VACUUM (ANALYZE) research.documents')

def make(c,table,n,fields=(),indexed=False,kind='projection'):
    # Only our dedicated tables are replaced; original documents is never dropped.
    if table == 'documents' or not table.replace('_','').isalnum():
        raise ValueError('Unsafe experiment table name')
    c.execute(f'DROP TABLE IF EXISTS research.{table}')
    defs = ['id bigint PRIMARY KEY','payload jsonb NOT NULL']
    if kind=='projection':
        defs += [f'p_{name} {REGISTRY[name].sql_type} GENERATED ALWAYS AS ({REGISTRY[name].expression}) STORED' for name in fields]
    start=time.perf_counter()
    c.execute(f'CREATE TABLE research.{table} ({", ".join(defs)})')
    c.execute(f'INSERT INTO research.{table} (id,payload) SELECT id,payload FROM research.documents WHERE id <= %s ORDER BY id',(n,))
    migration=(time.perf_counter()-start)*1000
    index_start=time.perf_counter()
    if indexed:
        for name in fields:
            expr='p_'+name if kind=='projection' else '('+REGISTRY[name].expression+')'
            c.execute(f'CREATE INDEX {table}_{name}_idx ON research.{table} ({expr})')
    index_ms=(time.perf_counter()-index_start)*1000
    c.execute(f'VACUUM (ANALYZE) research.{table}')
    return migration,index_ms

def size(c,table):
    row=c.execute("SELECT pg_table_size(%s::regclass), pg_indexes_size(%s::regclass), pg_total_relation_size(%s::regclass)",('research.'+table,)*3).fetchone()
    return dict(table_bytes=row[0],index_bytes=row[1],total_bytes=row[2])

def timings(c,table,selected,queries,repeats=3,warmup=1):
    med,raw={},[]
    prepared={q['name']:rewrite(q['sql'],table,selected) for q in queries}
    for _ in range(warmup):
        for q in queries: c.execute(prepared[q['name']]).fetchall()
    jobs=[q for _ in range(repeats) for q in queries]
    random.Random(420+nondeterministic_free_hash(table)).shuffle(jobs)
    for q in jobs:
        start=time.perf_counter_ns()
        c.execute(prepared[q['name']]).fetchall()
        ms=(time.perf_counter_ns()-start)/1e6
        raw.append(dict(query=q['name'],ms=ms,sql=prepared[q['name']]))
    for q in queries:
        med[q['name']]=stats.median(r['ms'] for r in raw if r['query']==q['name'])
    return sum(q['weight']*med[q['name']] for q in queries),med,raw

def nondeterministic_free_hash(s):
    return int(hashlib.sha256(s.encode()).hexdigest()[:8],16)

def write_cost(c,table,selected,n,repeats=3,batch=100):
    timings_by_op={}
    operations={
        'insert':f'INSERT INTO research.{table} (id,payload) SELECT id+{n+1000000},payload FROM research.documents WHERE id <= {batch}',
        'update_selected':f"UPDATE research.{table} SET payload=jsonb_set(payload,'{{cited_by_count}}',to_jsonb(123::int),true) WHERE id <= {batch}",
        'update_other':f"UPDATE research.{table} SET payload=jsonb_set(payload,'{{research_note}}',to_jsonb('benchmark'::text),true) WHERE id <= {batch}",
        'replace':f'UPDATE research.{table} d SET payload=s.payload FROM research.documents s WHERE d.id=s.id AND d.id <= {batch}',
    }
    for op,sql in operations.items():
        elapsed=[]
        for _ in range(repeats):
            c.execute('BEGIN')
            try:
                start=time.perf_counter_ns()
                c.execute(sql)
                elapsed.append((time.perf_counter_ns()-start)/1e6)
            finally: c.execute('ROLLBACK')
            c.execute(f'VACUUM (ANALYZE) research.{table}')
        timings_by_op[op]=dict(median_ms=stats.median(elapsed),samples_ms=elapsed,batch=batch,
            transaction='execution only; rollback excluded; no durable commit')
    return timings_by_op

def verify(c,table,selected,queries,baseline):
    for q in queries:
        reference=c.execute(rewrite(q['sql'],baseline)).fetchall()
        actual=c.execute(rewrite(q['sql'],table,selected)).fetchall()
        if actual != reference:
            raise AssertionError(f'Results differ: {table} / {q["name"]}')
    return len(queries)

def select(c,n,train,max_fields=3,storage_ratio=1.5,write_ratio=2.0):
    make(c,'selection_base',n)
    base_size=size(c,'selection_base')['total_bytes']
    baseline,_,_=timings(c,'selection_base',(),train,repeats=5,warmup=2)
    bw=write_cost(c,'selection_base',(),n,repeats=3)
    base_write=sum(v['median_ms'] for v in bw.values())
    selected=[]; current=baseline; history=[]
    for step in range(max_fields):
        candidates=[]
        for f in FIELDS:
            if f.name in selected: continue
            proposed=selected+[f.name]
            migration,_=make(c,'trial',n,proposed)
            score,_,_=timings(c,'trial',proposed,train,repeats=5,warmup=2)
            sz=size(c,'trial')['total_bytes']
            wc=write_cost(c,'trial',proposed,n,repeats=3)
            wr=sum(v['median_ms'] for v in wc.values())/base_write
            improvement=(current-score)/current
            r=dict(step=step+1,field=f.name,selected=proposed,weighted_ms=score,
                storage_ratio=sz/base_size,write_ratio=wr,improvement=improvement,migration_ms=migration)
            r['eligible']=r['storage_ratio']<=storage_ratio and wr<=write_ratio and improvement>=0.05
            candidates.append(r)
            print('selection',json.dumps(r),flush=True)
        history.extend(candidates)
        allowed=[r for r in candidates if r['eligible']]
        if not allowed: break
        best=min(allowed,key=lambda r:(r['weighted_ms'],r['field']))
        selected=best['selected'];current=best['weighted_ms']
    weights=Counter()
    for q in train:
        for f in q['fields']: weights[f]+=q['weight']
    freq=sorted(REGISTRY,key=lambda f:(-weights[f],f))[:max_fields]
    result=dict(selected=selected,frequency=freq,manual=['citations','year','field'],
        train_rows=n,baseline_weighted_ms=baseline,selection_weighted_ms=current,
        history=history,max_fields=max_fields,storage_ratio_limit=storage_ratio,
        write_ratio_limit=write_ratio,min_improvement=0.05,weights=dict(weights),
        selection_indexed=False,write_cost_mode='rolled-back execution; not durable commit')
    save('selection.json',result)
    return result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--reuse',action='store_true')
    parser.add_argument('--sizes',nargs='+',type=int,default=[2000,10000])
    parser.add_argument('--repeats',type=int,default=30)
    parser.add_argument('--selection-rows',type=int,default=2000)
    parser.add_argument('--reuse-selection',action='store_true')
    args=parser.parse_args()
    rows=[]
    with gzip.open(ROOT/'data/openalex_works.jsonl.gz','rt',encoding='utf-8') as f:
        for line in f: rows.append(json.loads(line))
    if max(args.sizes)>len(rows): raise ValueError('Not enough real documents')
    rows=rows[:max(max(args.sizes),args.selection_rows)]
    train=workload(rows[:args.selection_rows],0)
    heldout=workload(rows[:args.selection_rows],1)
    save('workload.json',dict(train=train,heldout=heldout,
        kind='controlled, researcher-designed; held-out parameters, same query families',
        weights='fixed experimental weights; not observed production frequencies'))
    profile={}
    for f in FIELDS:
        counts=Counter(type(value(r,f.path)).__name__ for r in rows)
        profile[f.name]=dict(path=f.path,kind=f.kind,type_counts=dict(counts),
            present_nonnull=sum(value(r,f.path) is not None for r in rows),n=len(rows))
    save('profile.json',profile)
    c=connection();ensure_owned(c)
    if not args.reuse: load(c,rows)
    loaded=c.execute('SELECT count(*) FROM research.documents').fetchone()[0]
    if loaded < len(rows): raise RuntimeError('Requested sample exceeds loaded database snapshot')
    if c.execute('SELECT payload FROM research.documents WHERE id=1').fetchone()[0] != rows[0]:
        raise RuntimeError('Database snapshot differs from file')
    for f in FIELDS:
        # Validate expressions over every document, including unusual JSON types.
        c.execute(f'SELECT count(({f.expression})) FROM research.documents').fetchone()
    settings={name:c.execute('SHOW '+name).fetchone()[0] for name in
        ['server_version','shared_buffers','work_mem','jit','max_parallel_workers_per_gather','fsync','synchronous_commit','timezone']}
    save('environment.json',dict(settings=settings,platform=platform.platform(),
        processor=platform.processor(),cpu_count=os.cpu_count(),python=platform.python_version(),
        started_at=dt.datetime.now(dt.timezone.utc).isoformat(),dataset=json.loads((ROOT/'data/manifest.json').read_text(encoding='utf-8')),
        repeats=args.repeats,warmup=3,selection_rows=args.selection_rows,
        used_documents=len(rows),loaded_documents=loaded,
        measured_time='client execution and fetch, not EXPLAIN instrumentation',
        cache='warm, not guaranteed OS cold cache'))
    selection=(json.loads((OUT/'selection.json').read_text(encoding='utf-8')) if args.reuse_selection
        else select(c,args.selection_rows,train))
    migration=['-- Reviewable recommendation; not executed by this export.',
        '-- Keep original JSONB, use a separate demonstrator relation.',
        'CREATE TABLE research.advised_documents (',
        '  id bigint PRIMARY KEY, payload jsonb NOT NULL'+(',' if selection['selected'] else '')]
    migration += [f'  p_{name} {REGISTRY[name].sql_type} GENERATED ALWAYS AS ({REGISTRY[name].expression}) STORED'+
                  (',' if i<len(selection['selected'])-1 else '') for i,name in enumerate(selection['selected'])]
    migration += [');','INSERT INTO research.advised_documents (id,payload) SELECT id,payload FROM research.documents;','']
    (OUT/'recommendation.sql').write_text('\n'.join(migration),encoding='utf-8')
    (OUT/'rewritten_queries.sql').write_text('\n\n'.join('-- '+q['name']+'\n'+rewrite(q['sql'],'advised_documents',selection['selected'])+';' for q in heldout),encoding='utf-8')
    configs=[('J0',(),False,'projection'),('JE',selection['selected'],True,'expression'),
        ('MF',selection['frequency'],False,'projection'),('MM',selection['manual'],False,'projection'),
        ('MG',selection['selected'],False,'projection'),('MFI',selection['frequency'],True,'projection'),
        ('MMI',selection['manual'],True,'projection'),('MGI',selection['selected'],True,'projection')]
    summary=[];all_raw=[];plans={};checks=0
    for n in args.sizes:
        tables={}
        unique_tables={}
        for label,fields,indexed,kind in configs:
            fields=sorted(fields)
            signature=(tuple(fields),indexed,kind)
            if signature in unique_tables:
                parent,table=unique_tables[signature]
                tables[label]=(table,fields if kind=='projection' else ())
                original=next(r for r in summary if r['n']==n and r['config']==parent)
                summary.append(dict(original,config=label,shared_measurement_with=parent))
                continue
            table=label.lower()+'_'+str(n)
            migration,idx=make(c,table,n,fields,indexed,kind)
            tables[label]=(table,fields if kind=='projection' else ())
            unique_tables[signature]=(label,table)
            summary.append(dict(n=n,config=label,fields=list(fields),indexed=indexed,
                kind=kind,migration_ms=migration,index_build_ms=idx,**size(c,table)))
        for label,(table,fields) in tables.items():
            checks+=verify(c,table,fields,heldout,tables['J0'][0])
        order=list(tables)
        random.Random(2026+n).shuffle(order)
        order=[label for label in order if not next(r for r in summary if r['n']==n and r['config']==label).get('shared_measurement_with')]
        for label in order:
            table,fields=tables[label]
            score,med,raw=timings(c,table,fields,heldout,args.repeats,3)
            row=next(r for r in summary if r['n']==n and r['config']==label)
            row.update(weighted_ms=score,queries={})
            for q in heldout:
                samples=[r['ms'] for r in raw if r['query']==q['name']]
                ordered=sorted(samples)
                row['queries'][q['name']]=dict(median_ms=med[q['name']],
                    p95_ms=ordered[math.ceil(len(ordered)*.95)-1],
                    q1_ms=stats.quantiles(samples,n=4)[0],q3_ms=stats.quantiles(samples,n=4)[2])
                plan=c.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+rewrite(q['sql'],table,fields)).fetchone()[0]
                plans[f'{n}/{label}/{q["name"]}']=plan
            row['writes']=write_cost(c,table,fields,n,repeats=10)
            all_raw += [dict(n=n,config=label,**r) for r in raw]
            print('benchmark',n,label,round(score,3),'weighted ms',flush=True)
            save('summary.json',summary);save('raw.json',all_raw);save('plans.json',plans)
        for row in summary:
            if row['n']==n and row.get('shared_measurement_with'):
                parent=next(r for r in summary if r['n']==n and r['config']==row['shared_measurement_with'])
                row.update(weighted_ms=parent['weighted_ms'],queries=parent['queries'],writes=parent['writes'])
        save('summary.json',summary)
    save('correctness.json',dict(query_comparisons=checks,passed=True,
        note='Held-out queries on all configurations; edge cases covered by pytest separately'))
    with (OUT/'measurements.csv').open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=['n','config','query','ms','sql']);w.writeheader();w.writerows(all_raw)
    c.close()
    print('Completed',len(summary),'configurations;',checks,'query equivalence checks',flush=True)

if __name__=='__main__': main()
