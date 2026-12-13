"""Load the preserved snapshot into an explicitly isolated research cluster."""
import hashlib
import json
from .experiment import ROOT, connection, ensure_owned
from .extended import load_full

def main():
    manifest=json.loads((ROOT/'data/manifest.json').read_text(encoding='utf-8'))
    digest=hashlib.sha256()
    with (ROOT/'data/openalex_works.jsonl.gz').open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
    assert digest.hexdigest()==manifest['sha256']
    c=connection();ensure_owned(c)
    c.execute('CREATE TABLE IF NOT EXISTS research.documents (id bigint PRIMARY KEY, payload jsonb NOT NULL)')
    c.execute("SET statement_timeout='15min'")
    count=load_full(c)
    c.close();print('Snapshot restored and existing records checked:',count)

if __name__=='__main__': main()
