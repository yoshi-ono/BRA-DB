-- =============================================================================
-- BRA-DB DDL v3.0
-- 作成日: 2026年3月27日
-- 対象: Phase 1 PoC
-- 技術スタック: PostgreSQL + Apache AGE
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 0. AGE拡張の有効化とグラフ作成
-- -----------------------------------------------------------------------------
CREATE EXTENSION IF NOT EXISTS age;
LOAD 'age';
SET search_path = ag_catalog, "$user", public;

SELECT create_graph('bradb_graph');

-- -----------------------------------------------------------------------------
-- 1. bradb_local_circuits（ローカル定義Circuit）
-- -----------------------------------------------------------------------------
-- 設計意図: WholeBIF-RDB由来CircuitはIDのみ参照するため本DBには格納しない。
-- makeshift・collection等のローカル定義CircuitのみをAGEグラフ層と連携して管理する。

CREATE TABLE bradb_local_circuits (
    local_circuit_key SERIAL PRIMARY KEY,
    circuit_id        VARCHAR(100) NOT NULL UNIQUE,
    source_of_id      VARCHAR(20)  NOT NULL
                          CHECK (source_of_id IN ('makeshift', 'collection', 'reference')),
    names             TEXT,
    graph_order       NUMERIC,
    is_uniform        BOOLEAN      NOT NULL DEFAULT FALSE,
    transmitter       VARCHAR(50),
    modulation_type   VARCHAR(20)
                          CHECK (modulation_type IN ('Excitatory','Inhibitory','Modulatory')),
    sub_circuit_ids   JSONB,        -- 格納フォーマット: ["circuit_id_1", "circuit_id_2"]
    size              TEXT,
    output_semantics_0 TEXT,
    physiological_data TEXT,
    comments          TEXT,
    contributor       VARCHAR(200) NOT NULL,
    created_at        TIMESTAMP    NOT NULL DEFAULT NOW(),
    updated_at        TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_lc_source       ON bradb_local_circuits(source_of_id);
CREATE INDEX idx_lc_sub_circuits ON bradb_local_circuits USING GIN(sub_circuit_ids);

-- -----------------------------------------------------------------------------
-- 2. bradb_projects（第一級管理単位）
-- -----------------------------------------------------------------------------
-- 設計意図: ProjectIDを第一級管理単位とする。
-- ROI・TLFはプロジェクトの属性として保持し、独立テーブルは持たない。
-- 同一ROI×TLFに対して複数のProjectIDが並立することを自然に許容する。

CREATE TABLE bradb_projects (
    project_key      SERIAL PRIMARY KEY,
    project_id       VARCHAR(100) NOT NULL UNIQUE,
    roi_circuit_id   VARCHAR(100) NOT NULL,
    roi_label        VARCHAR(200),
    tlf_description  TEXT         NOT NULL,
    tlf_label        VARCHAR(200),
    contributor      VARCHAR(200) NOT NULL,
    contributors     TEXT,
    description      TEXT,
    root_node_id     VARCHAR(200),
    source_file      VARCHAR(500),
    import_status    VARCHAR(20)  NOT NULL DEFAULT 'imported'
                         CHECK (import_status IN
                               ('imported','validated','published','deprecated')),
    cobrac_generated BOOLEAN      NOT NULL DEFAULT FALSE,
    cultivate_source VARCHAR(50)
                         CHECK (cultivate_source IN ('HARVEST','GRAFT')
                                OR cultivate_source IS NULL),
    version          INTEGER      NOT NULL DEFAULT 1,
    created_at       TIMESTAMP    NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_proj_roi         ON bradb_projects(roi_circuit_id);
CREATE INDEX idx_proj_contributor ON bradb_projects(contributor);
CREATE INDEX idx_proj_cobrac      ON bradb_projects(cobrac_generated);
CREATE INDEX idx_proj_status      ON bradb_projects(import_status);

-- -----------------------------------------------------------------------------
-- 3. bradb_hcd_components（HCDコンポーネント管理）
-- -----------------------------------------------------------------------------
-- 設計意図: HCDとFRGは常に両方存在する。
-- HCDComponentはAGEグラフ層のHCDComponentノードと連動し、
-- FRGとの対応はAGEのHCD_TO_FRGエッジで表現する。

CREATE TABLE bradb_hcd_components (
    component_key    SERIAL PRIMARY KEY,
    component_id     VARCHAR(200) NOT NULL,
    project_key      INTEGER      NOT NULL REFERENCES bradb_projects(project_key),
    component_name   VARCHAR(200) NOT NULL,
    component_type   VARCHAR(50)  NOT NULL
                         CHECK (component_type IN
                               ('ROI','Input','Output','SubComponent','Interface')),
    description      TEXT,
    interface_spec   TEXT,
    implementation   TEXT,
    roi_circuit_id   VARCHAR(100),
    current_version  INTEGER      NOT NULL DEFAULT 1,
    contributor      VARCHAR(200) NOT NULL,
    created_at       TIMESTAMP    NOT NULL DEFAULT NOW(),
    updated_at       TIMESTAMP    NOT NULL DEFAULT NOW(),
    UNIQUE (component_id, project_key)
);

CREATE INDEX idx_hcd_project ON bradb_hcd_components(project_key);
CREATE INDEX idx_hcd_circuit ON bradb_hcd_components(roi_circuit_id);
CREATE INDEX idx_hcd_type    ON bradb_hcd_components(component_type);

-- -----------------------------------------------------------------------------
-- 4. bradb_literature（文献マスタ）
-- -----------------------------------------------------------------------------
-- 設計意図: 論文をDOI単位で正規化。同一論文が複数プロジェクトから
-- 引用されても文献マスタへのレコードは1件に収まる。

CREATE TABLE bradb_literature (
    literature_key  SERIAL PRIMARY KEY,
    literature_id   VARCHAR(100) NOT NULL UNIQUE,  -- 筆頭著者姓+発表年
    doi             VARCHAR(200) UNIQUE,
    title           TEXT,
    authors         TEXT,
    journal_name    TEXT,
    year            INTEGER,
    literature_type VARCHAR(100),
    bibtex          TEXT,
    url             VARCHAR(500),
    title_hash      VARCHAR(32),   -- MD5(正規化タイトル)。DOIなし重複排除用
    contributor     VARCHAR(200) NOT NULL,
    created_at      TIMESTAMP    NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_lit_doi  ON bradb_literature(doi) WHERE doi IS NOT NULL;
CREATE INDEX idx_lit_year ON bradb_literature(year);
CREATE INDEX idx_lit_hash ON bradb_literature(title_hash) WHERE title_hash IS NOT NULL;

-- -----------------------------------------------------------------------------
-- 5. bradb_project_literature（プロジェクト×文献の中間テーブル）
-- -----------------------------------------------------------------------------

CREATE TABLE bradb_project_literature (
    pl_key         SERIAL PRIMARY KEY,
    project_key    INTEGER NOT NULL REFERENCES bradb_projects(project_key),
    literature_key INTEGER NOT NULL REFERENCES bradb_literature(literature_key),
    usage_context  TEXT,
    contributor    VARCHAR(200) NOT NULL,
    created_at     TIMESTAMP    NOT NULL DEFAULT NOW(),
    UNIQUE (project_key, literature_key)
);

CREATE INDEX idx_pl_project    ON bradb_project_literature(project_key);
CREATE INDEX idx_pl_literature ON bradb_project_literature(literature_key);

-- -----------------------------------------------------------------------------
-- 6. bradb_frg_node_history（FRGノードバージョン履歴）
-- -----------------------------------------------------------------------------
-- 設計意図: Human-on-the-LoopによるAI再調整・手動編集のたびに
-- 旧バージョンを保存し、変更の追跡・ロールバックを可能にする。
-- FRGNodeの現在状態はAGEグラフ層のみで管理する。

CREATE TABLE bradb_frg_node_history (
    history_key  SERIAL PRIMARY KEY,
    node_id      VARCHAR(200) NOT NULL,  -- AGEグラフ層のFRGNode.node_idと一致
    project_key  INTEGER      NOT NULL REFERENCES bradb_projects(project_key),
    version      INTEGER      NOT NULL,
    node_role    VARCHAR(20)  NOT NULL
                     CHECK (node_role IN ('Requirement','Capability','Action','Unit')),
    capability   TEXT,
    requirements TEXT,
    output_semantics TEXT,
    interface    TEXT,
    implementation TEXT,
    region_category VARCHAR(20)
                     CHECK (region_category IN
                           ('inROI','outROI','input','output','input/output')),
    change_type  VARCHAR(20)  NOT NULL
                     CHECK (change_type IN
                           ('create','update','ai_revision','merge','import')),
    changed_by   VARCHAR(200) NOT NULL,
    change_note  TEXT,
    created_at   TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_fnh_node    ON bradb_frg_node_history(node_id);
CREATE INDEX idx_fnh_project ON bradb_frg_node_history(project_key);
CREATE INDEX idx_fnh_version ON bradb_frg_node_history(node_id, version);

-- -----------------------------------------------------------------------------
-- 7. bradb_review_comments（Human-on-the-Loopコメント管理）
-- -----------------------------------------------------------------------------
-- 設計意図: comment_targetsを廃止し、project_keyとnode_idを直接保持する
-- シンプルな設計。コメント対象はプロジェクト単位またはノード単位。

CREATE TABLE bradb_review_comments (
    comment_key  SERIAL PRIMARY KEY,
    project_key  INTEGER REFERENCES bradb_projects(project_key),
    node_id      VARCHAR(200),  -- AGEグラフ層のFRGNode.node_id（任意）
    comment_text TEXT         NOT NULL,
    commented_by VARCHAR(200) NOT NULL,
    ai_response  TEXT,
    status       VARCHAR(20)  NOT NULL DEFAULT 'open'
                     CHECK (status IN ('open','addressed','closed')),
    created_at   TIMESTAMP    NOT NULL DEFAULT NOW(),
    updated_at   TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_rc_project ON bradb_review_comments(project_key);
CREATE INDEX idx_rc_node    ON bradb_review_comments(node_id);
CREATE INDEX idx_rc_status  ON bradb_review_comments(status);

-- -----------------------------------------------------------------------------
-- 8. bradb_import_log（インポート履歴・トレーサビリティ）
-- -----------------------------------------------------------------------------

CREATE TABLE bradb_import_log (
    log_key          SERIAL PRIMARY KEY,
    project_key      INTEGER NOT NULL REFERENCES bradb_projects(project_key),
    import_type      VARCHAR(20) NOT NULL
                         CHECK (import_type IN ('manual','cobrac','cultivate','batch')),
    agent            VARCHAR(200) NOT NULL,  -- 人間またはエージェント名
    source_path      VARCHAR(500),
    records_inserted INTEGER,
    records_skipped  INTEGER,
    notes            TEXT,
    imported_at      TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_il_project ON bradb_import_log(project_key);
CREATE INDEX idx_il_type    ON bradb_import_log(import_type);

-- =============================================================================
-- AGEグラフ層：ノード・エッジ定義
-- =============================================================================
-- 注意: AGEはスキーマレス。以下はノード・エッジの標準プロパティを
-- コメントとして定義する。実際のノード作成はインポート時に行う。
-- =============================================================================

-- -----------------------------------------------------------------------------
-- ノード定義
-- -----------------------------------------------------------------------------

-- FRGNode
-- 標準プロパティ:
--   node_id         : VARCHAR  -- BRAデータ上のノードID（UNIQUE per project）
--   project_id      : VARCHAR  -- 所属プロジェクトのproject_id
--   node_role       : VARCHAR  -- Requirement / Capability / Action / Unit
--   capability      : TEXT
--   requirements    : TEXT
--   output_semantics: TEXT
--   interface       : TEXT
--   implementation  : TEXT
--   region_category : VARCHAR  -- inROI / outROI / input / output / input/output
--   current_version : INTEGER
--   contributor     : VARCHAR
--   created_at      : TIMESTAMP
--   updated_at      : TIMESTAMP

-- HCDComponent
-- 標準プロパティ:
--   component_id    : VARCHAR  -- BRAデータ上のComponent ID
--   project_id      : VARCHAR  -- 所属プロジェクトのproject_id
--   component_name  : VARCHAR
--   component_type  : VARCHAR  -- ROI / Input / Output / SubComponent / Interface
--   description     : TEXT
--   interface_spec  : TEXT
--   implementation  : TEXT
--   roi_circuit_id  : VARCHAR
--   current_version : INTEGER
--   contributor     : VARCHAR

-- LocalCircuit
-- 標準プロパティ:
--   circuit_id      : VARCHAR  -- bradb_local_circuits.circuit_idと一致
--   source_of_id    : VARCHAR  -- makeshift / collection / reference
--   is_uniform      : BOOLEAN
--   transmitter     : VARCHAR

-- BIFCircuit（参照のみ・WholeBIF-RDB由来）
-- 標準プロパティ:
--   circuit_id      : VARCHAR  -- WholeBIF-RDBのCircuit ID
--   label           : VARCHAR  -- 人間可読ラベル（参照用）

-- -----------------------------------------------------------------------------
-- エッジ定義
-- -----------------------------------------------------------------------------

-- SUBNODE         : FRGNode → FRGNode（親子関係）
--   properties: order INTEGER（兄弟間の順序）

-- PROJECTS_TO     : FRGNode → FRGNode / BIFCircuit（投射関係）
--   properties: projection_type VARCHAR

-- MAPS_TO_BIF     : FRGNode / LocalCircuit → BIFCircuit（BIF対応）
--   properties: confidence VARCHAR  -- High / Medium / Low

-- HCD_TO_FRG      : HCDComponent → FRGNode（HCDとFRGの対応）
--   properties: mapping_note TEXT

-- HCD_DEPENDS_ON  : HCDComponent → HCDComponent（HCD間の依存関係）
--   properties: dependency_type VARCHAR

-- MERGE_CANDIDATE : FRGNode ↔ FRGNode（マージ候補・Phase 2で本格利用）
--   properties: similarity_score FLOAT

-- =============================================================================
-- サンプルクエリ（動作確認用）
-- =============================================================================

-- Q1. プロジェクト一覧（SQL）
-- SELECT project_id, roi_circuit_id, tlf_description, import_status
-- FROM bradb_projects
-- ORDER BY created_at DESC;

-- Q2. FRG全サブノード取得（Cypher）
-- SELECT * FROM cypher('bradb_graph', $$
--   MATCH (root:FRGNode {node_id: 'C.PatternSeparation'})
--         -[:SUBNODE*1..]->(child:FRGNode)
--   RETURN root.node_id, child.node_id, child.node_role
-- $$) AS (root_id agtype, child_id agtype, role agtype);

-- Q3. HCDからFRGへの対応（Cypher）
-- SELECT * FROM cypher('bradb_graph', $$
--   MATCH (hcd:HCDComponent {project_id: 'HY24CA1MemoryEncoding'})
--         -[:HCD_TO_FRG]->(frg:FRGNode)
--   RETURN hcd.component_name, frg.node_id, frg.node_role
-- $$) AS (component agtype, node_id agtype, role agtype);

-- Q4. BIF対応の確認（Cypher）
-- SELECT * FROM cypher('bradb_graph', $$
--   MATCH (frg:FRGNode)-[:MAPS_TO_BIF]->(bif:BIFCircuit)
--   RETURN frg.node_id, bif.circuit_id, bif.label
-- $$) AS (node_id agtype, circuit_id agtype, label agtype);

-- Q5. AGE・SQL整合性チェック
-- （projectsにレコードがあるがAGEにFRGNodeがないプロジェクトを検出）
-- SELECT p.project_id
-- FROM bradb_projects p
-- WHERE NOT EXISTS (
--   SELECT 1 FROM cypher('bradb_graph', $$
--     MATCH (n:FRGNode {project_id: $pid}) RETURN n
--   $$, jsonb_build_object('pid', p.project_id)) AS (n agtype)
-- );
