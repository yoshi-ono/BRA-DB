# BRA-DB v4.7 ER図

## SQLテーブル

```mermaid
erDiagram
    bradb_projects {
        int project_key PK
        varchar_100 project_id UK
        varchar_100 roi_circuit_id
        varchar_200 roi_label
        text tlf_description
        varchar_200 tlf_label
        varchar_200 contributor
        text contributors
        text description
        varchar_200 root_node_id
        varchar_500 source_file
        varchar_20 import_status
        boolean cobrac_generated
        varchar_50 cultivate_source
        int version
        timestamp created_at
        timestamp updated_at
        varchar_10 project_kind
        jsonb sheet_headers
        jsonb sheet_meta
        text public_comment
        varchar_50 bra_version
    }

    bradb_bra_nodes {
        int bra_node_key PK
        int project_key FK
        varchar_200 node_id
        int source_row_no
        varchar_20 node_role
        text capability
        text requirements
        text output_semantics
        text interface
        text implementation
        varchar_20 region_category
        varchar_100 circuit_id
        text comments
        jsonb extra
        int current_version
        varchar_200 contributor
        timestamp created_at
        timestamp updated_at
        text mechanism
        jsonb subnodes
        jsonb projected_circuits
        text capability_mechanism
        text implementation_of_uniform_circuit
        text requirements_realization_by_interface
    }

    bradb_bra_node_history {
        int history_key PK
        varchar_200 node_id
        int project_key FK
        int version
        varchar_20 node_role
        text capability
        text requirements
        text output_semantics
        text interface
        text implementation
        varchar_20 region_category
        varchar_20 change_type
        varchar_200 changed_by
        text change_note
        timestamp created_at
        text mechanism
    }

    bradb_local_circuits {
        int local_circuit_key PK
        varchar_100 circuit_id UK
        varchar_20 source_of_id
        text names
        numeric graph_order
        boolean is_uniform
        varchar_50 transmitter
        varchar_20 modulation_type
        jsonb sub_circuit_ids
        text size
        text output_semantics_0
        text physiological_data
        text comments
        varchar_200 contributor
        timestamp created_at
        timestamp updated_at
        varchar_10 circuit_kind
        varchar_100 region
        varchar_20 layer
        varchar_20 approval_status
        varchar_100 approval_source
        timestamp verified_at
        int origin_project_key FK
        jsonb extra
        int source_row_no
        text super_class
        text sheet_project_id
    }

    bradb_connections {
        int connection_key PK
        int project_key FK
        int source_row_no
        varchar_100 sender_circuit_id
        varchar_100 receiver_circuit_id
        varchar_10 sender_relation
        varchar_10 receiver_relation
        text sender_notation
        text receiver_notation
        varchar_100 reference_id
        varchar_100 taxon
        text measurement_method
        text pointers_on_literature
        text pointers_on_figure
        text in_depth_literature
        text size
        text comments
        varchar_20 derived_flow
        varchar_20 approval_status
        varchar_100 approval_source
        timestamp verified_at
        varchar_200 contributor
        timestamp created_at
        timestamp updated_at
        jsonb extra
        text sheet_project_id
    }

    bradb_import_log {
        int log_key PK
        int project_key FK
        varchar_20 import_type
        varchar_200 agent
        varchar_500 source_path
        int records_inserted
        int records_skipped
        text notes
        timestamp imported_at
    }

    bradb_literature {
        int literature_key PK
        varchar_100 literature_id UK
        varchar_200 doi UK
        text title
        text authors
        text journal_name
        int year
        varchar_100 literature_type
        text bibtex
        varchar_500 url
        varchar_32 title_hash
        varchar_200 contributor
        timestamp created_at
        timestamp updated_at
        jsonb extra
        int source_row_no
        text sheet_contributor
        text sheet_project_id
    }

    bradb_project_literature {
        int pl_key PK
        int project_key FK
        int literature_key FK
        text usage_context
        varchar_200 contributor
        timestamp created_at
    }

    bradb_review_comments {
        int comment_key PK
        int project_key FK "nullable"
        varchar_200 node_id "logical reference"
        text comment_text
        varchar_200 commented_by
        text ai_response
        varchar_20 status
        timestamp created_at
        timestamp updated_at
    }

    bradb_projects ||--o{ bradb_bra_nodes : "project_key"
    bradb_projects ||--o{ bradb_bra_node_history : "project_key"
    bradb_projects ||--o{ bradb_connections : "project_key"
    bradb_projects ||--o{ bradb_import_log : "project_key"
    bradb_projects ||--o{ bradb_project_literature : "project_key"
    bradb_projects o{--o| bradb_review_comments : "project_key nullable"
    bradb_projects o{--o| bradb_local_circuits : "origin_project_key"
    bradb_literature ||--o{ bradb_project_literature : "literature_key"

    bradb_local_circuits ||..o{ bradb_bra_nodes : "circuit_id"
    bradb_local_circuits ||..o{ bradb_connections : "sender_circuit_id"
    bradb_local_circuits ||..o{ bradb_connections : "receiver_circuit_id"
    bradb_bra_nodes ||..o{ bradb_bra_node_history : "node_id"
    bradb_bra_nodes ||..o{ bradb_review_comments : "node_id"
```

## 制約・デフォルト

| テーブル | 制約・デフォルト |
|---|---|
| `bradb_projects` | `project_key` は連番。`project_id` は一意。`import_status` は `imported` / `validated` / `published` / `deprecated`。`project_kind` は `bra` / `bif`。`bra` の場合は `tlf_description` 必須。`cultivate_source` は `HARVEST` / `GRAFT` またはNULL。 |
| `bradb_bra_nodes` | `(project_key, node_id)` は一意。`project_key` 削除時はCASCADE。`node_role` は `Requirement` / `Capability` / `Uniform` / `Assembly`。`region_category` は定義済み6値またはNULL。`current_version` の既定値は1。 |
| `bradb_bra_node_history` | `change_type` は `create` / `update` / `ai_revision` / `merge` / `import`。`node_role` と `region_category` は現行ノードと同じ値域。 |
| `bradb_local_circuits` | `circuit_id` は一意。`origin_project_key` はNULL可で、参照先プロジェクト削除時はNULL。`circuit_kind` は `local` / `bif`。`approval_status` は `approved` / `provisional` / `unverified`。認証済み・暫定の場合は`approval_source`必須。 |
| `bradb_connections` | `sender_relation` と `receiver_relation` は `=` / `<` / `>` またはNULL。`approval_status` は `approved` / `provisional` / `unverified`。 |
| `bradb_import_log` | `import_type` は `manual` / `cobrac` / `cultivate` / `batch`。 |
| `bradb_literature` | `literature_id` と`doi`は一意。`doi` はNULL可。 |
| `bradb_project_literature` | `(project_key, literature_key)` は一意。プロジェクトと文献の多対多関係を表す。 |
| `bradb_review_comments` | `project_key` はNULL可。`status` は `open` / `addressed` / `closed`。 |

## AGEグラフ構造

```mermaid
erDiagram
    BRANode {
        graphid id PK
        agtype properties
    }
    LocalCircuit {
        graphid id PK
        agtype properties
    }
    BIFCircuit {
        graphid id PK
        agtype properties
    }
    HAS_SUBCIRCUIT {
        graphid id PK
        graphid start_id FK "Circuit ID"
        graphid end_id FK "Sub-Circuits"
        agtype properties
    }
    MAPS_TO_LOCAL {
        graphid id PK
        graphid start_id FK "(Uniform)U.Node ID"
        graphid end_id FK "(Uniform) Circuit ID"
        agtype properties
    }
    MAPS_TO_BIF {
        graphid id PK
        graphid start_id FK "(Uniform)U.Node ID"
        graphid end_id FK "(Uniform) Circuit ID"
        agtype properties
    }
    PROJECTS {
        graphid id PK
        graphid start_id FK "Sender Circuit ID (sCID)"
        graphid end_id FK "Receiver Circuit ID (rCID)"
        agtype properties
    }
    PROJECTS_TO {
        graphid id PK
        graphid start_id FK "Node ID"
        graphid end_id FK "Projected Circuits"
        agtype properties
    }
    SUBNODE {
        graphid id PK
        graphid start_id FK "Node ID"
        graphid end_id FK "Subnodes"
        agtype properties
    }

    %% SUBNODE
    BRANode ||..|| SUBNODE : "start graphid"
    SUBNODE ||..|{ BRANode : "end graphid"

    %% PROJECTS
    LocalCircuit o|..|| PROJECTS : "start graphid"
    BIFCircuit o|..|| PROJECTS : "start graphid"
    PROJECTS ||..o| LocalCircuit : "end graphid"
    PROJECTS ||..o| BIFCircuit : "end graphid"

    %% HAS_SUBCIRCUIT
    LocalCircuit ||..|| HAS_SUBCIRCUIT : "start graphid"
    HAS_SUBCIRCUIT ||..o{ LocalCircuit : "end graphid"
    HAS_SUBCIRCUIT ||..o{ BIFCircuit : "end graphid"

    %% MAPS_TO_LOCAL
    BRANode ||..|| MAPS_TO_LOCAL : "start graphid"
    MAPS_TO_LOCAL ||..|{ LocalCircuit : "end graphid"

    %% MAPS_TO_BIF
    BRANode ||..|| MAPS_TO_BIF : "start graphid"
    MAPS_TO_BIF ||..|{ BIFCircuit : "end graphid"

    %% PROJECTS_TO
    BRANode ||..|| PROJECTS_TO : "start graphid"
    PROJECTS_TO ||..o{ LocalCircuit : "end graphid"
    PROJECTS_TO ||..o{ BIFCircuit : "end graphid"
```

## 読み方

- 実線はDDLで宣言された外部キーです。
- 点線は外部キー制約のない論理参照です。`circuit_id` や `node_id` は業務上の識別子として利用されています。
- v4.8 で参照用ビュー `bradb_circuits` を廃止しました。Circuit マスタは `bradb_local_circuits` です。
- AGEのラベルテーブルは継承関係を表し、`start_id` / `end_id` はグラフ上の接続です。SQL層の外部キーではありません。
