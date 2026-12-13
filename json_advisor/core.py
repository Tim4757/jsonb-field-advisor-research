"""SQL AST rewriting and typed JSONB projection for a restricted single-table workload."""
from dataclasses import dataclass
from pglast import ast, parse_sql
from pglast.stream import RawStream

@dataclass(frozen=True)
class Field:
    name: str
    path: tuple
    kind: str

    @property
    def sql_type(self):
        return {'number':'numeric','string':'text','boolean':'boolean'}[self.kind]

    @property
    def expression(self):
        # Paths are a fixed registry of identifiers, never arbitrary user SQL.
        path = ','.join(self.path)
        return (f"CASE WHEN jsonb_typeof(payload #> '{{{path}}}') = '{self.kind}' "
                f"THEN (payload #>> '{{{path}}}')::{self.sql_type} ELSE NULL END")

FIELDS = [
    Field('year',('publication_year',),'number'),
    Field('citations',('cited_by_count',),'number'),
    Field('kind',('type',),'string'),
    Field('language',('language',),'string'),
    Field('oa',('open_access','is_oa'),'boolean'),
    Field('status',('open_access','oa_status'),'string'),
    Field('field',('primary_topic','field','display_name'),'string'),
    Field('source',('primary_location','source','display_name'),'string'),
]
REGISTRY = {f.name:f for f in FIELDS}
EXPRESSIONS = {f.name:parse_sql('SELECT '+f.expression)[0].stmt.targetList[0].val for f in FIELDS}

def checked_tree(query):
    statements = parse_sql(query)
    if len(statements) != 1 or not isinstance(statements[0].stmt,ast.SelectStmt):
        raise ValueError('Only one SELECT is supported')
    stmt = statements[0].stmt
    if (stmt.withClause or stmt.intoClause or stmt.larg or stmt.rarg or
        not stmt.fromClause or len(stmt.fromClause)!=1):
        raise ValueError('CTEs, set operations and multiple relations are unsupported')
    rel = stmt.fromClause[0]
    if not isinstance(rel,ast.RangeVar) or rel.relname!='documents' or rel.alias or rel.schemaname:
        raise ValueError('Only unqualified documents without aliases is supported')
    def inspect(x):
        if isinstance(x,(ast.SubLink,ast.SelectStmt)) and x is not stmt:
            raise ValueError('Nested queries unsupported')
        if isinstance(x,ast.Node):
            for attr in x:
                inspect(getattr(x,attr))
        elif isinstance(x,(tuple,list)):
            for item in x:
                inspect(item)
    inspect(stmt)
    return stmt

def walk(x, callback):
    if isinstance(x,ast.Node):
        found = callback(x)
        if found is not None:
            return found
        for attr in x:
            value = getattr(x,attr)
            if isinstance(value,(ast.Node,tuple,list)):
                setattr(x,attr,walk(value,callback))
    elif isinstance(x,tuple):
        return tuple(walk(v,callback) for v in x)
    elif isinstance(x,list):
        return [walk(v,callback) for v in x]
    return x

def used_fields(query):
    found = set()
    def check(node):
        for name, expr in EXPRESSIONS.items():
            if node == expr:
                found.add(name)
        return None
    walk(checked_tree(query),check)
    return found

def rewrite(query, table, selected=()):
    if not table.replace('_','').isalnum() or not table[0].isalpha():
        raise ValueError('Invalid experiment table')
    selected = set(selected)
    if not selected <= REGISTRY.keys():
        raise ValueError('Unknown field')
    stmt = checked_tree(query)
    def replace(node):
        for name in selected:
            if node == EXPRESSIONS[name]:
                return ast.ColumnRef(fields=(ast.String(sval='p_'+name),))
        return None
    walk(stmt,replace)
    stmt.fromClause[0].relname = table
    stmt.fromClause[0].schemaname = 'research'
    return RawStream()(stmt)
