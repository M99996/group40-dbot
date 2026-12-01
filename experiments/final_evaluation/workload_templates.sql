-- Parameterized workload shapes from the public DBPA generators.
-- Binding values, plans, and index inventories for the historical windows are unavailable.
-- Run these definitions only in a benchmark session whose search_path selects its fixture.

-- Missing indexes. The client selects an id for each execution.
-- https://github.com/hjhhsy120/DBPA/blob/f7e164231d6be4e00eac322d1f2917907d046599/reproduction/utils/fault.py#L34-L40
PREPARE dbpa_lookup (bigint) AS
SELECT * FROM aa WHERE id = $1;

-- Excessive indexes. The generator selects an update column at runtime.
-- This template fixes it to name0. Arguments are the repeat count and id.
-- https://github.com/hjhhsy120/DBPA/blob/f7e164231d6be4e00eac322d1f2917907d046599/reproduction/utils/update_sql.py#L30-L45
PREPARE dbpa_update (integer, bigint) AS
UPDATE aa SET name0 = repeat(round(random() * 999)::text, $1) WHERE id = $2;

-- Concurrent inserts and commits share an INSERT shape.
-- This representative schema uses one generated text column and a trailing timestamp.
-- The generator repeats the text expression for every configured column.
-- Arguments are rows per statement and the repeat count.
-- The client commits after 500 statements for concurrent inserts and after each
-- statement for concurrent commits in the timed generator loop.
-- https://github.com/hjhhsy120/DBPA/blob/f7e164231d6be4e00eac322d1f2917907d046599/reproduction/utils/fault.py#L21-L31
-- https://github.com/hjhhsy120/DBPA/blob/f7e164231d6be4e00eac322d1f2917907d046599/reproduction/utils/fault.py#L58-L68
-- https://github.com/hjhhsy120/DBPA/blob/f7e164231d6be4e00eac322d1f2917907d046599/reproduction/utils/database.py#L27-L63
PREPARE dbpa_insert (integer, integer) AS
INSERT INTO aa
SELECT generate_series(1, $1), repeat(round(random() * 999)::text, $2), now();
