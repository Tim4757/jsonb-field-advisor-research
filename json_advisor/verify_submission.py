"""Read-only verification of snapshot and all aggregates cited by the report."""
import collections
import csv
import datetime as dt
import hashlib
import json
import math
import statistics
import xml.etree.ElementTree as ET
from .experiment import ROOT

def read(path): return json.loads((ROOT/path).read_text(encoding='utf-8'))
def close(a,b): assert math.isclose(a,b,rel_tol=1e-10,abs_tol=1e-7),(a,b)

def main():
    manifest=read('data/manifest.json');digest=hashlib.sha256()
    with (ROOT/'data/openalex_works.jsonl.gz').open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
    assert digest.hexdigest()==manifest['sha256']
    profile=read('results/extended/data_profile.json')
    assert profile['sha256_verified']==digest.hexdigest() and profile['unique_ids']==manifest['count']==49987
    protocol=read('results/extended/protocol.json')
    catalog=read('results/extended/catalog.json');assert len(catalog)==93
    evaluation=read('results/extended/evaluation.json');assert len(evaluation)==14
    checked=0
    for records in [catalog.values(),evaluation.values(),read('results/extended/scaling.json')]:
        for r in records:
            raw=r['raw']
            for q,value in r['medians'].items():
                close(value,statistics.median(x['ms'] for x in raw if x['query']==q));checked+=1
            if 'weighted_ms' in r:
                close(r['weighted_ms'],sum(protocol['profiles']['balanced']['weights'][q]*v for q,v in r['medians'].items()))
    for s in read('results/extended/scenarios.json'):
        w=protocol['profiles'][s['profile']]['weights']
        budget=s['budget'];base=catalog['']
        def feasible(r):
            return len(r['fields'])<=budget['k'] and r['total_bytes']/base['total_bytes']<=budget['storage'] and sum(v['median_ms'] for v in r['writes'].values())/sum(v['median_ms'] for v in base['writes'].values())<=budget['write']
        minimum=min(sum(w[q]*v for q,v in r['medians'].items()) for r in catalog.values() if feasible(r))
        close(s['methods']['oracle']['train_weighted_ms'],minimum)
        for method in s['methods'].values():
            key=','.join(method['fields'])
            assert method['feasible']==feasible(catalog[key])
            close(method['train_weighted_ms'],sum(w[q]*v for q,v in catalog[key]['medians'].items()))
            close(method['test_weighted_ms'],sum(w[q]*v for q,v in evaluation[key]['medians'].items()))
            close(method['train_gap_to_oracle_pct'],100*(method['train_weighted_ms']/minimum-1))
            close(method['test_speedup'],sum(w[q]*v for q,v in evaluation['']['medians'].items())/method['test_weighted_ms'])
    completion=read('results/index_control/completion.json');assert completion['passed']
    raw=read('results/index_control/raw.json');assert len(raw)==550==completion['raw_samples']
    counts=collections.Counter((r['config'],r['query']) for r in raw)
    assert len(counts)==55 and set(counts.values())=={10}
    identities={(r['round'],r['config'],r['query']) for r in raw}
    assert len(identities)==550 and {r['round'] for r in raw}==set(range(1,11))
    assert all(collections.Counter(r['round'] for r in raw)[i]==55 for i in range(1,11))
    assert all(math.isfinite(r['ms']) and r['ms']>0 for r in raw)
    for r in read('results/index_control/results.json'):
        for q,value in r['medians'].items():
            close(value,statistics.median(x['ms'] for x in raw if x['config']==r['config'] and x['query']==q));checked+=1
        for profile,value in r['scores'].items():
            close(value,sum(protocol['profiles'][profile]['weights'][q]*v for q,v in r['medians'].items()))
        assert r['total_bytes']==r['table_bytes']+r['index_bytes']
    for path,expected in [('results/extended/measurements.csv',5489),('results/index_control/measurements.csv',550)]:
        with (ROOT/path).open(encoding='utf-8',newline='') as stream: assert sum(1 for _ in csv.DictReader(stream))==expected
    tree=ET.parse(ROOT/'results/submission_tests.xml')
    count=len(list(tree.iter('testcase')))
    assert count==20 and not list(tree.iter('failure')) and not list(tree.iter('error'))
    result=dict(passed=True,sha256=digest.hexdigest(),dataset_count=manifest['count'],median_checks=checked,
        tests=count,index_samples=550,extended_samples=5489,completed_at=dt.datetime.now(dt.timezone.utc).isoformat(),
        scope='Checks arithmetic and saved artifacts; not a new performance run or a claim of statistical significance.')
    (ROOT/'results/submission_verification.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))

if __name__=='__main__':main()
