"""Cache a seeded, real OpenAlex sample; never invent or duplicate records."""
import argparse
import concurrent.futures
import datetime as dt
import gzip
import hashlib
import json
import os
from pathlib import Path
import time
import requests

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'

def get_page(seed, page, sample):
    cache = DATA / 'pages' / f'seed{seed}_sample{sample}_page{page}.json.gz'
    if cache.exists():
        with gzip.open(cache, 'rt', encoding='utf-8') as f:
            return json.load(f)
    params = dict(filter='publication_year:2020-2025', sample=sample,
                  seed=seed, per_page=100, page=page)
    headers = {'User-Agent': 'JSONB-coursework-research/1.0'}
    if os.environ.get('OPENALEX_API_KEY'):
        headers['Authorization'] = 'Bearer ' + os.environ['OPENALEX_API_KEY']
    for attempt in range(6):
        response = requests.get('https://api.openalex.org/works',
                                params=params, headers=headers, timeout=60)
        if response.status_code in (429,500,502,503,504):
            if response.status_code == 429 and attempt >= 2:
                raise RuntimeError('OpenAlex quota reached; cached pages retained. Use a free key or retry after reset.')
            time.sleep(min(2**attempt, 20))
            continue
        response.raise_for_status()
        result = response.json()
        if not result.get('results'):
            raise RuntimeError(f'Empty sample page {page}: {result}')
        cache.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(cache, 'wt', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False)
        return result
    raise RuntimeError(f'OpenAlex request failed: seed={seed}, page={page}')

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--batches', type=int, default=1)
    parser.add_argument('--sample', type=int, default=10000)
    args = parser.parse_args()
    jobs = [(42+b, p, args.sample) for b in range(args.batches)
            for p in range(1,(args.sample+99)//100+1)]
    DATA.mkdir(exist_ok=True)
    seen, size, count = set(), 0, 0
    target = DATA / 'openalex_works.jsonl.gz'
    staging = DATA / 'openalex_works.partial.jsonl.gz'
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool, gzip.open(staging,'wt',encoding='utf-8',newline='\n') as f:
        for i, result in enumerate(pool.map(lambda a:get_page(*a),jobs),1):
            for row in result['results']:
                if row['id'] in seen:
                    continue
                seen.add(row['id'])
                line = json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n'
                f.write(line)
                size += len(line.encode('utf-8'))
                count += 1
            if i % 10 == 0:
                print(f'pages {i}/{len(jobs)}, unique documents {count}, {time.monotonic()-start:.1f}s',flush=True)
    staging.replace(target)
    sha = hashlib.sha256(target.read_bytes()).hexdigest()
    manifest = dict(source='OpenAlex works API',source_url='https://api.openalex.org/works',
        license='CC0',filter='publication_year:2020-2025',
        seeds=list(range(42,42+args.batches)),sample_per_seed=args.sample,
        collected_at_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
        count=count,uncompressed_bytes=size,compressed_bytes=target.stat().st_size,
        sha256=sha,format='gzip JSON Lines',full_documents=True,
        deduplicated_by='OpenAlex id',ordering='seed, then API sample page',
        sql_workload='Designed by researcher; not a production SQL log')
    (DATA/'manifest.json').write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding='utf-8')
    print(json.dumps(manifest,indent=2),flush=True)

if __name__ == '__main__':
    main()
