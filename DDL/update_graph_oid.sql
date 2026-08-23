-- 1. 一時的に外部キー制約を削除する
ALTER TABLE ag_catalog.ag_label DROP CONSTRAINT fk_graph_oid;

-- 2. ag_graph テーブルの OID を現在の正しいスキーマ OID に更新する
UPDATE ag_catalog.ag_graph 
SET graphid = n.oid 
FROM pg_catalog.pg_namespace n 
WHERE ag_catalog.ag_graph.name = n.nspname;

-- 3. ag_label テーブルのグラフ OID も同様に更新する
UPDATE ag_catalog.ag_label 
SET graph = g.graphid 
FROM ag_catalog.ag_graph g 
WHERE ag_catalog.ag_label.graph = 20214; -- [エラーに出ている古いOID]

-- 4. 外部キー制約を再作成する
ALTER TABLE ag_catalog.ag_label 
ADD CONSTRAINT fk_graph_oid FOREIGN KEY (graph) REFERENCES ag_catalog.ag_graph(graphid);
