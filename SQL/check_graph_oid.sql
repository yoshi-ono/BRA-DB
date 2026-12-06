-- bradb_graph の現在のスキーマ OID と Apache AGE の登録値を読み取り専用で照合する。
SELECT
    target.graph_name,
    n.oid AS current_schema_oid,
    g.graphid AS stored_graph_oid,
    g.namespace::oid AS stored_namespace_oid,
    labels.label_graph_oids,
    labels.label_count,
    labels.mismatched_label_count,
    labels.unmapped_label_count,
    CASE
        WHEN g.graphid IS NULL OR n.oid IS NULL OR g.namespace::oid <> n.oid
          OR labels.label_count = 0 OR labels.unmapped_label_count > 0
            THEN 'CHECK_REQUIRED'
        WHEN g.graphid <> n.oid OR labels.mismatched_label_count > 0
            THEN 'OID_MISMATCH'
        ELSE 'OK'
    END AS status
FROM (VALUES ('bradb_graph'::name)) AS target(graph_name)
LEFT JOIN pg_catalog.pg_namespace AS n ON n.nspname = target.graph_name
LEFT JOIN ag_catalog.ag_graph AS g ON g.name = target.graph_name
CROSS JOIN LATERAL (
    SELECT
        array_agg(DISTINCT l.graph ORDER BY l.graph)
            FILTER (WHERE c.relnamespace = n.oid) AS label_graph_oids,
        count(*) FILTER (WHERE c.relnamespace = n.oid) AS label_count,
        count(*) FILTER (
            WHERE c.relnamespace = n.oid AND l.graph <> n.oid
        ) AS mismatched_label_count,
        count(*) FILTER (
            WHERE l.graph = g.graphid AND c.relnamespace IS DISTINCT FROM n.oid
        ) AS unmapped_label_count
    FROM ag_catalog.ag_label AS l
    -- ラベルの所属は、不整合の可能性がある l.graph ではなく実テーブルから特定する。
    LEFT JOIN pg_catalog.pg_class AS c ON c.oid = l.relation
) AS labels;
