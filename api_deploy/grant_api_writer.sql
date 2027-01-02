-- 登録 API 用の書き込みアカウントの例。DB 管理者が実行する。
-- 専用ロールを新規作成する。既存ロールがあれば失敗する。
-- psql の \password がパスワードを対話入力で受け取る。
--   psql -X -v ON_ERROR_STOP=1 --single-transaction -d bra_db_v4_7 \
--       -v writer=bra_api_writer -f api_deploy/grant_api_writer.sql
-- 取り込み処理は ag_catalog / public の BRA-DB テーブルと bradb_graph（AGE）に書き込む。

CREATE ROLE :"writer" LOGIN;
ALTER ROLE :"writer" IN DATABASE :"DBNAME" SET search_path = ag_catalog, "$user", public;

GRANT CONNECT ON DATABASE :"DBNAME" TO :"writer";
GRANT USAGE ON SCHEMA ag_catalog, public, bradb_graph TO :"writer";

-- BRA-DB の本体テーブル（ag_catalog または public にある）
SELECT format('GRANT SELECT, INSERT, UPDATE, DELETE ON %I.%I TO %I',
              schemaname, tablename, :'writer')
FROM pg_tables
WHERE tablename LIKE 'bradb\_%' AND schemaname IN ('ag_catalog', 'public')
\gexec
SELECT format('GRANT USAGE, SELECT, UPDATE ON SEQUENCE %I.%I TO %I',
              schemaname, sequencename, :'writer')
FROM pg_sequences
WHERE sequencename LIKE 'bradb\_%' AND schemaname IN ('ag_catalog', 'public')
\gexec

-- AGE のグラフ（ラベルの追加に備えて CREATE も付ける）
GRANT SELECT ON ag_catalog.ag_graph, ag_catalog.ag_label TO :"writer";
GRANT CREATE ON SCHEMA bradb_graph TO :"writer";
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA bradb_graph TO :"writer";
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA bradb_graph TO :"writer";

\password :writer
