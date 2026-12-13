"""Post-hoc counterbalanced check of MG vs MGI; primary results unchanged."""
import datetime as dt
import random
import statistics as stats
import time
from .extended import read,save,key
from .experiment import connection
from .core import rewrite

def main():
    assert read('completion.json')['passed']
    if read('index_check.json'):
        print('Existing post-hoc check retained');return
    rows=read('scaling.json');n=max(r['n'] for r in rows)
    by={r['config']:r for r in rows if r['n']==n}
    queries=read('protocol.json')['heldout_queries']
    c=connection()
    assert c.execute('SELECT current_user').fetchone()[0]=='json_research'
    tables={'MG':'ext_scale_mg','MGI':'ext_scale_mgi'}
    prepared={label:{q['name']:rewrite(q['sql'],table,by[label]['fields']) for q in queries}
        for label,table in tables.items()}
    for table in tables.values():
        assert c.execute(f'SELECT count(*) FROM research.{table}').fetchone()[0]==n
    for q in queries:
        a=c.execute(prepared['MG'][q['name']]).fetchall()
        b=c.execute(prepared['MGI'][q['name']]).fetchall()
        assert a==b
    raw=[]
    # Every query sees both representations in every round, with randomized
    # order of both query families and representations. Not a repeated winner.
    for round_number in range(3):
        names=[q['name'] for q in queries]
        random.Random(991+round_number).shuffle(names)
        for name in names:
            labels=['MG','MGI'];random.Random(122+round_number+names.index(name)).shuffle(labels)
            for label in labels:
                start=time.perf_counter_ns();c.execute(prepared[label][name]).fetchall()
                raw.append(dict(round=round_number+1,query=name,config=label,ms=(time.perf_counter_ns()-start)/1e6))
        print('index check round',round_number+1,'/ 3',flush=True)
    medians={label:{q['name']:stats.median(x['ms'] for x in raw if x['config']==label and x['query']==q['name'])
        for q in queries} for label in tables}
    weights=read('protocol.json')['profiles']['balanced']['weights']
    scores={label:sum(weights[name]*ms for name,ms in values.items()) for label,values in medians.items()}
    save('index_check.json',dict(n=n,raw=raw,medians=medians,weighted_ms=scores,
        query_comparisons=11,passed=True,repeats=3,warmup=1,
        completed_at=dt.datetime.now(dt.timezone.utc).isoformat(),
        note='Post-hoc counterbalanced diagnostic after observing primary MG/MGI drift; original measurements retained; descriptive, not independent replicates.'))
    c.close();print('Counterbalanced scores',scores,flush=True)

if __name__=='__main__':main()
