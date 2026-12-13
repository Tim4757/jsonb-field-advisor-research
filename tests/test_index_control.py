from json_advisor.index_control import index_sql, SELECTED
from pglast import parse_sql
import pytest

def test_baseline_has_three_expression_indexes():
    sql=index_sql('idxctl_je',[],False)
    assert len(sql)==3 and all('CASE WHEN' in x for x in sql)
    for x in sql: parse_sql(x)

def test_tuned_indexes_match_keys_and_ordering():
    expressions=index_sql('idxctl_jet',[],True)
    projections=index_sql('idxctl_mgt',SELECTED,True)
    assert len(expressions)==len(projections)==10
    assert 'DESC NULLS LAST, id' in expressions[7] and 'p_citations DESC NULLS LAST, id' in projections[7]
    assert 'p_field, id' in projections[9]
    assert 'CASE WHEN' in projections[1]  # language is not projected
    for sql in expressions+projections: parse_sql(sql)

def test_rejects_nonresearch_table_names():
    with pytest.raises(AssertionError): index_sql('documents',[],True)
