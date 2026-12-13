import pytest
import psycopg
from psycopg.types.json import Jsonb
from json_advisor.core import FIELDS,REGISTRY,used_fields,rewrite
from json_advisor.experiment import DSN

def q(name):
    return 'SELECT id, ('+REGISTRY[name].expression+') AS value FROM documents ORDER BY id'

def test_ast_rewrite_nested_path():
    query=q('field')
    assert used_fields(query)=={'field'}
    transformed=rewrite(query,'edge_cases',['field'])
    assert 'p_field' in transformed
    assert 'primary_topic' not in transformed

def test_string_literal_is_not_rewritten():
    query="SELECT 'payload ->> ''publication_year''' AS note FROM documents"
    assert used_fields(query)==set()
    assert "'publication_year'" in rewrite(query,'edge_cases',['year'])

@pytest.mark.parametrize('query',[
    'DELETE FROM documents',
    'SELECT * FROM documents; SELECT 1',
    'SELECT * FROM documents a',
    'SELECT * FROM documents JOIN other USING(id)',
    'WITH x AS (SELECT 1) SELECT * FROM documents',
    'SELECT (SELECT 1) FROM documents',
    'SELECT * FROM documents UNION SELECT * FROM documents',
])
def test_unsupported_query_rejected(query):
    with pytest.raises(ValueError): rewrite(query,'edge_cases',['year'])

def test_unknown_field_and_table_rejected():
    with pytest.raises(ValueError): rewrite(q('year'),'edge_cases',['unknown'])
    with pytest.raises(ValueError): rewrite(q('year'),'edge;DROP TABLE x',['year'])

def test_database_edge_cases_and_updates():
    rows=[{}, {'publication_year':None}, {'publication_year':'2024'},
          {'publication_year':2024,'cited_by_count':0,'open_access':{'is_oa':False}},
          {'publication_year':-1,'language':'','primary_topic':{'field':{'display_name':'A'}}},
          {'publication_year':True,'cited_by_count':2.5,'open_access':{'is_oa':'true'}},
          {'primary_topic':{'field':None}}, {'language':'x'*10000}]
    with psycopg.connect(DSN,autocommit=True) as c:
        assert c.execute('SELECT current_user').fetchone()[0]=='json_research'
        c.execute('CREATE SCHEMA IF NOT EXISTS research')
        c.execute('DROP TABLE IF EXISTS research.edge_cases')
        definitions=['id bigint PRIMARY KEY','payload jsonb NOT NULL']+[
            f'p_{f.name} {f.sql_type} GENERATED ALWAYS AS ({f.expression}) STORED' for f in FIELDS]
        c.execute('CREATE TABLE research.edge_cases ('+', '.join(definitions)+')')
        try:
            for i,row in enumerate(rows):
                c.execute('INSERT INTO research.edge_cases (id,payload) VALUES (%s,%s)',(i,Jsonb(row)))
            for f in FIELDS:
                base=c.execute(rewrite(q(f.name),'edge_cases')).fetchall()
                materialized=c.execute(rewrite(q(f.name),'edge_cases',[f.name])).fetchall()
                assert base==materialized
            c.execute("UPDATE research.edge_cases SET payload=jsonb_set(payload,'{publication_year}','2025',true) WHERE id=0")
            assert c.execute('SELECT p_year FROM research.edge_cases WHERE id=0').fetchone()[0]==2025
            c.execute("UPDATE research.edge_cases SET payload=jsonb_set(payload,'{publication_year}','null',true) WHERE id=0")
            assert c.execute('SELECT p_year FROM research.edge_cases WHERE id=0').fetchone()[0] is None
            c.execute("UPDATE research.edge_cases SET payload='{}'::jsonb WHERE id=4")
            assert c.execute('SELECT p_field FROM research.edge_cases WHERE id=4').fetchone()[0] is None
        finally: c.execute('DROP TABLE research.edge_cases')
