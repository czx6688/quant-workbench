"""Optional display names imported from a local securities directory."""
import json

from sqlalchemy import Column, MetaData, String, Table, Text, select
from sqlalchemy.dialects.sqlite import insert

from quant_workbench.data.csv_table import CsvTable, columns_for, parse_symbol

table = Table('workspace_metadata', MetaData(), Column('key', String(100), primary_key=True), Column('value', Text))
KEY = 'security_names'
COLUMNS = columns_for({'symbol': ('code', '代码', '证券代码', '股票代码'),
                       'name': ('简称', '名称', '证券简称', '股票简称')})


def import_security_names(engine, text):
    csv = CsvTable(text, COLUMNS)
    if not {'symbol', 'name'} <= csv.columns:
        raise ValueError('证券简称表需要代码和名称两列')
    names = {}
    for line, row in csv.rows():
        try:
            code = row['symbol']
            symbol = parse_symbol('SH.' + code if code.startswith('689') and len(code) == 6 else code)
        except ValueError as error:
            raise ValueError(f'简称表第 {line} 行证券代码无效') from error
        name = row['name']
        if not name or len(name) > 80 or not name.isprintable():
            raise ValueError(f'简称表第 {line} 行证券名称无效')
        if symbol in names and names[symbol] != name:
            raise ValueError(f'简称表第 {line} 行同一证券有多个名称')
        names[symbol] = name
    if not 1 <= len(names) <= 20000:
        raise ValueError('简称表须包含 1 至 20,000 只证券')
    statement = insert(table).values(key=KEY, value=json.dumps(names, ensure_ascii=False))
    with engine.begin() as connection:
        connection.execute(statement.on_conflict_do_update(index_elements=[table.c.key],
                                                           set_={'value': statement.excluded.value}))
    return {'count': len(names)}


def security_names(engine, manifest):
    data = manifest['data']
    names = {item['symbol']: item['name'] for item in (*data.get('instruments', ()), *data.get('shards', ()))
             if item.get('name') and item['name'] != item['symbol']}
    with engine.connect() as connection:
        saved = connection.execute(select(table.c.value).where(table.c.key == KEY)).scalar_one_or_none()
    return (json.loads(saved) if saved else {}) | names
