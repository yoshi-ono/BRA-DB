-- Connections の重複を取得
-- project_key = 91 の行番号 6 から 9
SELECT t1.* FROM bradb_connections AS t1
INNER JOIN bradb_connections AS t2
    ON t1.sender_circuit_id = t2.sender_circuit_id AND t1.receiver_circuit_id = t2.receiver_circuit_id
WHERE t2.project_key = 91 AND 6 <= t2.source_row_no AND t2.source_row_no <= 9;
