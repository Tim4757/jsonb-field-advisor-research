"""Paired write trials on freshly built tables. Run after bootstrap."""
import json, random, statistics as stats
from .index_control import index_sql, SELECTED
from .experiment import connection, ensure_owned, make, ROOT
from .extended import writes

def run():
    dest = ROOT / 'results' / 'stability'
    dest.mkdir(exist_ok=True)
    c = connection()
    ensure_owned(c)
    assert c.execute('SELECT count(*) FROM research.documents').fetchone()[0] == 49987
    rng = random.Random(12122026)
    for block in range(1, 4):
        path = dest / f'block{block}.json'
        if path.exists():
            continue
        data = dict(version=c.execute('show server_version').fetchone()[0], rounds=[])
        labels = ['J0', 'MG', 'MGT']
        rng.shuffle(labels)
        for label in labels:
            table = 'idxctl_trial_' + label.lower()
            make(c, table, 49987, SELECTED if label != 'J0' else [])
            if label == 'MGT':
                for sql in index_sql(table, SELECTED, True):
                    c.execute(sql)
            c.execute(f'VACUUM (ANALYZE) research.{table}')
            writes(c, table, 49987, 1)
        for _ in range(11):
            rng.shuffle(labels)
            row = {}
            for label in labels:
                samples = writes(c, 'idxctl_trial_'+label.lower(), 49987, 1)
                row[label] = {k:v['median_ms'] for k,v in samples.items()}
            data['rounds'].append(row)
        totals = {k:sum(stats.median(r[k][op] for r in data['rounds'])
                        for op in row[k]) for k in labels}
        data['ms'] = totals
        data['ratios'] = {k:v/totals['J0'] for k,v in totals.items()}
        path.write_text(json.dumps(data, indent=2))
        print(block, data['ratios'], flush=True)
    c.close()

if __name__ == '__main__':
    run()
