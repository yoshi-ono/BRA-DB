"""
DB 接続なしで動作確認するための補助スクリプト。
pg_dump の plain SQL バックアップ (.sql) を直接パースして
export_wholebif_to_xlsx.build_workbook() を呼び出す。
"""
import argparse
import re
from typing import Iterable

from export_wholebif_to_xlsx import (
    build_workbook,
)

# pg_dump の COPY 形式エスケープ
def _unescape(s: str) -> str:
    if s == r'\N':
        return None
    out = []
    i = 0
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s):
            nxt = s[i + 1]
            if nxt == 'N':  # NULL within field (shouldn't happen)
                out.append('\\N')
            elif nxt == 'n':
                out.append('\n')
            elif nxt == 't':
                out.append('\t')
            elif nxt == 'r':
                out.append('\r')
            elif nxt == '\\':
                out.append('\\')
            elif nxt == 'b':
                out.append('\b')
            elif nxt == 'f':
                out.append('\f')
            else:
                out.append(s[i])
                out.append(nxt)
            i += 2
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def parse_copy(sql_path: str, table_full: str) -> tuple[list[str], list[tuple]]:
    with open(sql_path, 'r', encoding='utf-8') as f:
        content = f.read()
    pat = re.compile(
        rf'COPY {re.escape(table_full)} \(([^)]+)\) FROM stdin;\n(.*?)\n\\\.',
        re.DOTALL,
    )
    m = pat.search(content)
    if not m:
        raise ValueError(f"COPY {table_full} not found")
    cols = [c.strip() for c in m.group(1).split(',')]
    rows = []
    for line in m.group(2).split('\n'):
        if not line:
            continue
        fields = line.split('\t')
        rows.append(tuple(_unescape(f) if f != r'\N' else None for f in fields))
    return cols, rows


def to_dicts(cols: list[str], rows: Iterable[tuple]) -> list[dict]:
    return [dict(zip(cols, r)) for r in rows]


def fetch_references_from_sql(sql_path: str) -> list[dict]:
    cols, rows = parse_copy(sql_path, 'public.references_tbl')
    return to_dicts(cols, rows)


def fetch_connections_from_sql(sql_path: str) -> list[dict]:
    """connections + references_tbl を Python 上で JOIN して、
    本番 SQL の LEFT JOIN と同じ形にする。"""
    refs_cols, refs_rows = parse_copy(sql_path, 'public.references_tbl')
    refs_dicts = to_dicts(refs_cols, refs_rows)
    by_id = {r['reference_id']: r for r in refs_dicts}

    cons_cols, cons_rows = parse_copy(sql_path, 'public.connections')
    out = []
    for row in cons_rows:
        d = dict(zip(cons_cols, row))
        ref = by_id.get(d.get('reference_id'))
        d['ref_doc_link']         = ref.get('doc_link')         if ref else None
        d['ref_journal_names']    = ref.get('journal_names')    if ref else None
        d['ref_litterature_type'] = ref.get('litterature_type') if ref else None
        d['ref_contributor']      = ref.get('contributor')      if ref else None
        d['ref_project_id']       = ref.get('project_id')       if ref else None
        out.append(d)
    # 並び順を本番 SQL に合わせる (sender, receiver, reference_id)
    out.sort(key=lambda d: (
        d.get('sender_circuit_id') or '',
        d.get('receiver_circuit_id') or '',
        d.get('reference_id') or '',
    ))
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument('--sql', required=True)
    p.add_argument('--template', required=True)
    p.add_argument('--output', required=True)
    args = p.parse_args()

    print('SQL ダンプから references_tbl をパース...')
    refs = fetch_references_from_sql(args.sql)
    print(f'  {len(refs)} 行')
    print('SQL ダンプから connections をパース＋JOIN...')
    cons = fetch_connections_from_sql(args.sql)
    print(f'  {len(cons)} 行')

    # references_tbl は xlsx 上で reference_id 昇順
    refs.sort(key=lambda d: d.get('reference_id') or '')

    build_workbook(refs, cons, args.template, args.output)


if __name__ == '__main__':
    main()
