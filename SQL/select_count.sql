SELECT * FROM
(SELECT COUNT(*) FROM bradb_bra_node_history) AS count_bra_node_history,
(SELECT COUNT(*) FROM bradb_import_log) AS count_import_log,
(SELECT COUNT(*) FROM bradb_literature) AS count_literature,
(SELECT COUNT(*) FROM bradb_local_circuits) AS count_local_circuits,
(SELECT COUNT(*) FROM bradb_project_literature) AS count_project_literature,
(SELECT COUNT(*) FROM bradb_projects) AS count_projects,
(SELECT COUNT(*) FROM bradb_review_comments) AS count_review_comments;

SELECT * FROM cypher('bradb_graph', $$
MATCH ()-[r]-()
RETURN r
$$) as (r agtype);

SELECT * FROM cypher('bradb_graph', $$
MATCH (v)
RETURN v
$$) as (v agtype);