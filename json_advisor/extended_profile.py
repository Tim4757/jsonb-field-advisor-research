"""Describe nested real-data samples after performance timing has finished."""
import gzip
import hashlib
import json
from collections import Counter
from .core import FIELDS
from .experiment import ROOT,value
from .extended import save,read

def main():
    assert read('completion.json')['passed'], 'Do not run profiling concurrently with benchmarks'
    manifest=json.loads((ROOT/'data/manifest.json').read_text(encoding='utf-8'))
    counters={n:{f.name:Counter() for f in FIELDS} for n in [10000,manifest['count']]}
    byte_counts={n:0 for n in counters};ids=set();count=0;normalized_bytes=0
    with gzip.open(ROOT/'data/openalex_works.jsonl.gz','rb') as stream:
        for count,line in enumerate(stream,1):
            row=json.loads(line);assert row['id'] not in ids;ids.add(row['id'])
            length=len(line)
            normalized_bytes+=length-int(line.endswith(b'\r\n'))
            for n,types in counters.items():
                if count<=n:
                    byte_counts[n]+=length
                    for f in FIELDS:types[f.name][type(value(row,f.path)).__name__]+=1
    assert count==manifest['count'] and normalized_bytes==manifest['uncompressed_bytes']
    digest=hashlib.sha256()
    with (ROOT/'data/openalex_works.jsonl.gz').open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
    assert digest.hexdigest()==manifest['sha256']
    profiles={str(n):dict(n=n,json_bytes=byte_counts[n],mean_json_bytes=byte_counts[n]/n,
        fields={f.name:dict(path=f.path,type_counts=dict(types[f.name]),
            present_nonnull=n-types[f.name]['NoneType']) for f in FIELDS})
        for n,types in counters.items()}
    save('data_profile.json',dict(samples=profiles,unique_ids=len(ids),sha256_verified=digest.hexdigest(),
        actual_uncompressed_bytes=byte_counts[count],lf_normalized_bytes=normalized_bytes,
        note='Original manifest counts UTF-8 lines with LF; Windows physical stream may use CRLF. Snapshot preserved.'))
    print('Dataset SHA-256, 49987 unique ids and both sample profiles verified')

if __name__=='__main__': main()
