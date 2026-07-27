SET search_path = ag_catalog, "$user", public;

DELETE FROM bradb_bra_node_history;
DELETE FROM bradb_import_log;
DELETE FROM bradb_project_literature;
DELETE FROM bradb_literature;
DELETE FROM bradb_local_circuits;
DELETE FROM bradb_projects;
DELETE FROM bradb_review_comments;

SELECT * FROM cypher('bradb_graph', $$
MATCH ()-[r]-()
DELETE r
RETURN r
$$) as (r agtype);

SELECT * FROM cypher('bradb_graph', $$
MATCH (v)
DELETE v
RETURN v
$$) as (v agtype);