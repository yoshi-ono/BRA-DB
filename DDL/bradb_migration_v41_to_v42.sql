-- =============================================================================
-- BRA-DB マイグレーション  v4.1 → v4.2
-- 対象: bradb_migration_v4_to_v41.sql 適用済みのデータベース
-- 目的: WholeBIF-RDB 廃止に伴い、取り込んだ全データをBRA-DB内に保持する
--
-- 背景:
--   v1.0 の「WholeBIF-RDB由来CircuitはIDのみ参照し二重管理しない」は、
--   データがWholeBIF-RDBに権威的に存在することを前提としていた。
--   WholeBIF-RDBを利用しないと決定したため、この前提は消滅した。
--   参照先が無い以上、BRA-DBが自らデータを保持する必要がある。
--
--   v3.0 の「AGEを唯一の正規とし、SQLスナップショットを排除」（決定③）は
--   BRANodeについての決定であり、Circuit には適用されていない
--   （bradb_local_circuits がSQL側で全属性を持ち、AGE層は最小限）。
--   Connection は「版を持ちレビューされるノード」ではなく
--   「文献に紐づく事実の記録」であり、Circuit と同類として扱う。
--
-- 変更の要点:
--   1. bradb_source_rows : 取り込み元シートの原本行を保持（ラウンドトリップ復元用）
--   2. bradb_connections : Connectionの属性をSQL層に保持（属性の正）
--   3. AGE の PROJECTS エッジは構造と最小限のプロパティのみに削る
--      （import 側で対応。SQLとAGEに同じ属性を持たせない）
--
-- 冪等。再実行しても同じ結果になる。
-- =============================================================================

--BEGIN;

-- -----------------------------------------------------------------------------
-- 1. bradb_source_rows（取り込み元シートの原本行）
-- -----------------------------------------------------------------------------
-- 設計意図:
--   取り込みが解釈しなかった列も含め、シートの全内容を失わずに保持する。
--   現状の取り込みは Connections 42列中11列、FRG 65列中8列しか読んでおらず、
--   論文上の回路名（Notation of sCID/rCID in Literature）や信頼度スコア、
--   レビュー列が失われていた。
--
--   これは「生きているデータの複製」ではなく「取り込み元の不変アーカイブ」であり、
--   bradb_import_log と同じトレーサビリティのカテゴリに属する。
--   常時同期の対象が無いため、二重管理には当たらない。
--
--   後から正規化列を追加する際、再取り込みせずに
--   UPDATE ... FROM bradb_source_rows で埋められる点も重要。
--
-- 格納形式:
--   row_no = 0 : ヘッダー。data = {"__columns__": ["列名1", "列名2", ...]}
--                jsonb オブジェクトはキー順序を保存しないため、
--                列順は必ずこの配列で保持する（復元時の忠実性のため）。
--   row_no >= 1: データ行。data = {"列名": "値", ...}
--                同名列が複数ある場合は "列名__2" のように連番を付す。

CREATE TABLE IF NOT EXISTS bradb_source_rows (
    source_row_key SERIAL PRIMARY KEY,
    project_key    INTEGER      NOT NULL REFERENCES bradb_projects(project_key),
    sheet          VARCHAR(20)  NOT NULL,
    row_no         INTEGER      NOT NULL,
    data           JSONB        NOT NULL,
    created_at     TIMESTAMP    NOT NULL DEFAULT NOW(),
    UNIQUE (project_key, sheet, row_no)
);

ALTER TABLE bradb_source_rows DROP CONSTRAINT IF EXISTS chk_sr_sheet;
ALTER TABLE bradb_source_rows ADD  CONSTRAINT chk_sr_sheet
    CHECK (sheet IN ('project', 'references', 'circuits', 'connections', 'frg'));

CREATE INDEX IF NOT EXISTS idx_sr_project_sheet ON bradb_source_rows(project_key, sheet);
CREATE INDEX IF NOT EXISTS idx_sr_data          ON bradb_source_rows USING GIN(data);

COMMENT ON TABLE  bradb_source_rows IS
    '取り込み元BRAシートの原本行アーカイブ。解釈しなかった列も保持し、5シート形式への復元を可能にする';
COMMENT ON COLUMN bradb_source_rows.row_no IS
    '0=ヘッダー（data.__columns__ に列順を保持） / 1以降=データ行';

-- -----------------------------------------------------------------------------
-- 2. bradb_connections（Connectionの属性）
-- -----------------------------------------------------------------------------
-- 設計意図:
--   Circuit と同じ扱い。SQL層が属性の正、AGE層は構造と描画・探索に要る最小限。
--
--   sender_notation / receiver_notation は論文上の回路名。
--   relation（粒度関係）は「Circuit ID と論文記載名の関係」を表すため、
--   記載名そのものが無いと関係の片側しか残らない。
--   ROSETTA が必要とする「論文上の領野名」もこの列である。
--
--   信頼度スコア・レビュー列は BDBRA CSV（42列）取り込み時に追加する。
--   それまでは bradb_source_rows に原本が残るため、後から
--   UPDATE ... FROM bradb_source_rows で埋められる。

CREATE TABLE IF NOT EXISTS bradb_connections (
    connection_key         SERIAL PRIMARY KEY,
    project_key            INTEGER      NOT NULL REFERENCES bradb_projects(project_key),
    source_row_no          INTEGER,                 -- bradb_source_rows(sheet='connections') の row_no

    -- 投射の両端
    sender_circuit_id      VARCHAR(100) NOT NULL,
    receiver_circuit_id    VARCHAR(100) NOT NULL,

    -- 粒度関係と論文上の表記（オントロジー 4.2.3）
    sender_relation        VARCHAR(10),
    receiver_relation      VARCHAR(10),
    sender_notation        TEXT,
    receiver_notation      TEXT,

    -- 文献・実験条件
    reference_id           VARCHAR(100),
    taxon                  VARCHAR(100),
    measurement_method     TEXT,
    pointers_on_literature TEXT,
    pointers_on_figure     TEXT,
    in_depth_literature    TEXT,

    -- その他の記述
    size                   TEXT,
    comments               TEXT,
    derived_flow           VARCHAR(20),             -- comments から導出（Feedforward/Feedback）

    -- 認可（Circuit と同じ体系）
    approval_status        VARCHAR(20)  NOT NULL DEFAULT 'unverified',
    approval_source        VARCHAR(100),
    verified_at            TIMESTAMP,

    contributor            VARCHAR(200),
    created_at             TIMESTAMP    NOT NULL DEFAULT NOW(),
    updated_at             TIMESTAMP    NOT NULL DEFAULT NOW()
);

ALTER TABLE bradb_connections DROP CONSTRAINT IF EXISTS chk_conn_relation;
ALTER TABLE bradb_connections ADD  CONSTRAINT chk_conn_relation
    CHECK ((sender_relation   IS NULL OR sender_relation   IN ('=', '<', '>'))
       AND (receiver_relation IS NULL OR receiver_relation IN ('=', '<', '>')));

ALTER TABLE bradb_connections DROP CONSTRAINT IF EXISTS chk_conn_approval_status;
ALTER TABLE bradb_connections ADD  CONSTRAINT chk_conn_approval_status
    CHECK (approval_status IN ('approved', 'provisional', 'unverified'));

-- 同一の投射が複数の文献から報告されうるため、UNIQUE制約は設けない。
-- 入れ直しは import の --replace（project_key 単位の総入れ替え）で行う。
CREATE INDEX IF NOT EXISTS idx_conn_project  ON bradb_connections(project_key);
CREATE INDEX IF NOT EXISTS idx_conn_sender   ON bradb_connections(sender_circuit_id);
CREATE INDEX IF NOT EXISTS idx_conn_receiver ON bradb_connections(receiver_circuit_id);
CREATE INDEX IF NOT EXISTS idx_conn_ref      ON bradb_connections(reference_id);
CREATE INDEX IF NOT EXISTS idx_conn_approval ON bradb_connections(approval_status, approval_source);

COMMENT ON TABLE  bradb_connections IS
    'Circuit間の神経投射。Connectionsシート由来。SQL層が属性の正、AGE層のPROJECTSエッジは構造と最小限';
COMMENT ON COLUMN bradb_connections.sender_notation IS
    '論文上の送信側回路名。relation はCircuit IDとこの表記との粒度関係を表す。ROSETTAの対応付け元';
COMMENT ON COLUMN bradb_connections.derived_flow IS
    'Comments列から導出した投射の向き（Feedforward/Feedback）。導出値であり原文は comments に保持';

-- -----------------------------------------------------------------------------
-- 3. 適用後の確認クエリ（手動実行用・コメント）
-- -----------------------------------------------------------------------------
-- 原本行の保持状況:
--   SELECT p.project_id, s.sheet, COUNT(*) FILTER (WHERE s.row_no > 0) AS data_rows
--   FROM bradb_source_rows s JOIN bradb_projects p USING (project_key)
--   GROUP BY 1, 2 ORDER BY 1, 2;
--
-- Connection の内訳:
--   SELECT p.project_id, c.derived_flow, COUNT(*)
--   FROM bradb_connections c JOIN bradb_projects p USING (project_key)
--   GROUP BY 1, 2 ORDER BY 1, 2;
--
-- 論文表記が採取できているか（ROSETTA向け）:
--   SELECT COUNT(*) FILTER (WHERE sender_notation IS NOT NULL) AS with_notation,
--          COUNT(*) AS total
--   FROM bradb_connections;
--
-- 後から列を追加した場合の埋め戻し（再取り込み不要）:
--   UPDATE bradb_connections c SET taxon = s.data->>'Taxon'
--   FROM bradb_source_rows s
--   WHERE s.project_key = c.project_key
--     AND s.sheet = 'connections' AND s.row_no = c.source_row_no;

--COMMIT;

-- =============================================================================
-- AGEグラフ層の変更（DDLでは表現されないため、仕様として記載）
-- =============================================================================
-- PROJECTS エッジは属性をSQL層へ移し、以下のみを保持する。
-- SQLとAGEに同じ属性を持たせない（v3.0 決定③の趣旨に沿う）。
--
--   project_id      : スコープ絞り込み・--replace の削除範囲決定
--   connection_key  : bradb_connections への結合キー
--   derived_flow    : 可視化のFF/FB色分けに要る
--   approval_status : グラフ探索時の絞り込みに要る
--
-- 削除するプロパティ（SQL層 bradb_connections に移動）:
--   sender_relation / receiver_relation / reference_id / taxon /
--   measurement_method / comments / approval_source / created_at
-- =============================================================================

-- =============================================================================
-- ロールバック（必要な場合）
-- =============================================================================
-- BEGIN;
-- DROP TABLE IF EXISTS bradb_connections;
-- DROP TABLE IF EXISTS bradb_source_rows;
-- COMMIT;
