"""Matched workload-shaped index control. Never replaces preceding measurements."""
import csv
import argparse
import datetime as dt
import json
import random
import statistics
import time
from .core import REGISTRY, rewrite
from .experiment import ROOT, connection, ensure_owned, make, size
from .extended import writes

OUT = ROOT / 'results/index_control'
SELECTED = ['citations', 'field', 'year']
CONFIGS = {'J0': [], 'JE': [], 'MG': SELECTED, 'JET': [], 'MGT': SELECTED}

def save(name, obj):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT/name
    temporary = path.with_suffix(path.suffix+'.pending')
    temporary.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
    temporary.replace(path)

def index_sql(table, projected, tuned):
    assert table.startswith('idxctl_') and table.replace('_','').isalnum()
    def e(name):
        return 'p_'+name if name in projected else '('+REGISTRY[name].expression+')'
    if not tuned:
        return [f'CREATE INDEX {table}_{name}_idx ON research.{table} ({e(name)})' for name in SELECTED]
    # The same logical keys are indexed on both representations. The original
    # three projections remain fixed; other keys use JSON expressions on both.
    sql = [f'CREATE INDEX {table}_{name}_idx ON research.{table} ({e(name)} NULLS FIRST)'
           for name in ['year','language','kind','status','field','oa','source']]
    sql += [f'CREATE INDEX {table}_top_idx ON research.{table} ({e("citations")} DESC NULLS LAST, id)',
            f'CREATE INDEX {table}_mixed_idx ON research.{table} ({e("year")}, {e("citations")})',
            f'CREATE INDEX {table}_document_idx ON research.{table} ({e("field")}, id)']
    return sql

def main():
    global OUT
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',help='New result directory for a rerun; preserve the original measurements')
    args=parser.parse_args()
    if args.output:
        OUT=(ROOT/args.output).resolve()
        assert OUT.is_relative_to(ROOT), 'Output must be inside the project'
    OUT.mkdir(parents=True, exist_ok=True)
    if (OUT/'completion.json').exists():
        assert json.loads((OUT/'completion.json').read_text(encoding='utf-8'))['passed']
        print('Completed index-control series retained'); return
    previous=json.loads((ROOT/'results/extended/protocol.json').read_text(encoding='utf-8'))
    queries=previous['heldout_queries']
    definitions={label:index_sql('idxctl_'+label.lower(), fields, label in ['JET','MGT'])
                 if label in ['JE','JET','MGT'] else [] for label,fields in CONFIGS.items()}
    protocol=dict(created_at=dt.datetime.now(dt.timezone.utc).isoformat(), n=49987,
        repeats=10, warmup=1, query_order_seed=49010, representation_order_seed=79010,
        selected=SELECTED, configs=CONFIGS, indexes=definitions, queries=queries,
        profiles=previous['profiles'], writes='100 rows, 3 repeats, execution only; ROLLBACK; VACUUM without ANALYZE',
        purpose='Post-hoc strengthening of index baseline, SQL-shape-defined and frozen before this series. No optimality claim, no selection retuning, original results retained.')
    if (OUT/'protocol.json').exists():
        old=json.loads((OUT/'protocol.json').read_text(encoding='utf-8'))
        assert all(old[k]==protocol[k] for k in protocol if k!='created_at')
    else: save('protocol.json',protocol)
    c=connection(); ensure_owned(c)
    assert c.execute('SELECT count(*) FROM research.documents').fetchone()[0]==49987
    settings={k:c.execute('SHOW '+k).fetchone()[0] for k in ['server_version','data_directory','shared_buffers','work_mem','jit','max_parallel_workers_per_gather','fsync','synchronous_commit']}
    save('environment.json',dict(settings=settings, n=49987))
    prepared={label:{q['name']:rewrite(q['sql'],'idxctl_'+label.lower(),fields) for q in queries}
              for label,fields in CONFIGS.items()}
    if not (OUT/'preparation.json').exists():
        preparation={}
        for label,fields in CONFIGS.items():
            table='idxctl_'+label.lower()
            migration,_=make(c,table,49987,fields)
            started=time.perf_counter()
            for sql in definitions[label]: c.execute(sql)
            index_ms=(time.perf_counter()-started)*1000
            c.execute(f'VACUUM (ANALYZE) research.{table}')
            preparation[label]=dict(table=table, fields=fields, migration_ms=migration,index_build_ms=index_ms,**size(c,table))
            print('prepared',label,'indexes',len(definitions[label]),flush=True)
        save('preparation.json',preparation)
    checks=0
    for q in queries:
        expected=c.execute(prepared['J0'][q['name']]).fetchall()
        for label in CONFIGS:
            assert c.execute(prepared[label][q['name']]).fetchall()==expected
            checks+=1
    raw=json.loads((OUT/'raw.json').read_text(encoding='utf-8')) if (OUT/'raw.json').exists() else []
    finished={x['round'] for x in raw}
    for round_number in range(1,11):
        if round_number in finished: continue
        names=[q['name'] for q in queries]
        random.Random(49010+round_number).shuffle(names)
        for i,name in enumerate(names):
            labels=list(CONFIGS); random.Random(79010+round_number*100+i).shuffle(labels)
            for label in labels:
                started=time.perf_counter_ns(); c.execute(prepared[label][name]).fetchall()
                raw.append(dict(round=round_number,query=name,config=label,ms=(time.perf_counter_ns()-started)/1e6))
        save('raw.json',raw)
        print('index-control round',round_number,'/ 10',flush=True)
    preparation=json.loads((OUT/'preparation.json').read_text(encoding='utf-8'))
    results=[]
    for label,fields in CONFIGS.items():
        medians={q['name']:statistics.median(r['ms'] for r in raw if r['config']==label and r['query']==q['name']) for q in queries}
        scores={profile:sum(spec['weights'][q]*medians[q] for q in medians) for profile,spec in previous['profiles'].items()}
        table='idxctl_'+label.lower()
        plans={q['name']:c.execute('EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) '+prepared[label][q['name']]).fetchone()[0] for q in queries}
        costs=writes(c,table,49987)
        results.append(dict(config=label,n=49987,medians=medians,scores=scores,plans=plans,writes=costs,**preparation[label]))
        print('index-control',label,scores,flush=True)
    save('results.json',results)
    with (OUT/'measurements.csv').open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['round','query','config','ms']);writer.writeheader();writer.writerows(raw)
    save('completion.json',dict(passed=True,query_comparisons=checks,raw_samples=len(raw),rounds=10,configs=5,
         completed_at=dt.datetime.now(dt.timezone.utc).isoformat()))
    c.close()

if __name__=='__main__': main()
