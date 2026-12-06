```SQL
-- 既存グラフがある場合は AGE の削除 API で依存オブジェクトごと消してから再作成する。
-- 直接 DROP SCHEMA すると _ag_label_* やラベルテーブルが残って失敗するため、
-- drop_graph(..., true) を使う。
DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM ag_catalog.ag_graph
        WHERE name = 'bradb_graph'
    ) THEN
        PERFORM drop_graph('bradb_graph', true);
    END IF;
END
$$;
```

### 既存DBを安全に初期化する手順

既存DBを再利用する場合でも、初期化の推奨順は次のとおりです。

1. 必要なら事前にバックアップを取得する。
2. 可能であれば新しい空のDBを用意して、そこに `bradb_ddl.sql` を適用する。
3. 同じDBを再初期化する場合は、先に AGE グラフを削除し、次に BRA 系テーブルを削除する。
4. その後で `bradb_ddl.sql` を再実行する。

AGE グラフは `DROP SCHEMA bradb_graph` ではなく、必ず AGE の削除 API を使います。

```sql
LOAD 'age';
SET search_path = ag_catalog, "$user", public;

SELECT drop_graph('bradb_graph', true)
WHERE EXISTS (
        SELECT 1
        FROM ag_catalog.ag_graph
        WHERE name = 'bradb_graph'
);

DROP TABLE IF EXISTS
        bradb_import_log,
        bradb_review_comments,
        bradb_bra_node_history,
        bradb_project_literature,
        bradb_literature,
        bradb_local_circuits,
        bradb_projects
CASCADE;
```

その後、次のコマンドで DDL を適用します。

```bash
psql -v ON_ERROR_STOP=1 -f bradb_ddl.sql
```

補足:

- `bradb_ddl.sql` は SQL テーブルを新規作成するため、既存テーブルが残っていると失敗します。
- 既存DBを使い回すより、開発用の空DBを作り直して適用する方が安全です。
- `drop_graph('bradb_graph', true)` は `_ag_label_vertex` / `_ag_label_edge` / ラベルテーブルをまとめて削除します。
