--
-- Sample Cypher query for testing Apache AGE
--

-- Set the search path to include the ag_catalog schema
SET search_path = ag_catalog, "$user", public;
-- Verify the search path
SHOW search_path;

SELECT create_graph('sample');

SELECT * 
FROM cypher('sample', $$
    CREATE (a {name: 'Andres'})
    RETURN a
$$) as (a agtype);

SELECT drop_graph('sample', true);


SELECT create_graph('bradb_graph');

SELECT * FROM cypher('bradb_graph', $$
 CREATE (n:BRANode {
    node_id: "R.Associative-memory",
    project_id: "YT25ITcAssociativeMemory",
    node_role: "Requirement",
    capability: "To generate pattern signal (ITC-ex) according to input pattern signal (V4)",
    requirements: "To recall the stored memory pattern (ITC_ex) from visual input (V4)",
    output_semantics: "[ITC_ex] Stored visual memory pattern",
    interface: null,
    implementation: "Output pattern signal (ITC-ex) is calculated from pattern signal (V4), and feedback modulation via the inhibitory signal (ITC-in)",
    region_category: null,
    current_version: 1,
    contributor: "Yoshimasa Tawatsuji",
    created_at: "2026-05-17T10:33:21.837909",
    updated_at: "2026-05-17T10:33:21.837909"
 }) RETURN n
$$) AS (n agtype);

SELECT * FROM cypher('bradb_graph', $$
MATCH(v)
RETURN v
$$) as (v agtype);

SELECT * FROM cypher('bradb_graph', $$
MATCH(v)
DELETE v
RETURN v
$$) as (v agtype);
