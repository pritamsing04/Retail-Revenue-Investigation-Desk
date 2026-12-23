-- Match a sheet suffix to another sheet's prefix using all rows of shared invoice IDs.
-- Require exact typed-row multiplicity equality and unshared rows outside both blocks.
CREATE TABLE sheet_overlap_blocks AS
WITH by_sheet_invoice AS (
    SELECT source_sheet, invoice_id, min(source_row) AS first_row,
        max(source_row) AS last_row, count(*) AS rows
    FROM source_rows WHERE invoice_id IS NOT NULL GROUP BY ALL
), sheet_bounds AS (
    SELECT source_sheet, min(source_row) AS first_row, max(source_row) AS last_row
    FROM source_rows GROUP BY 1
), candidates AS (
    SELECT a.source_sheet AS kept_sheet, b.source_sheet AS copied_sheet,
        min(a.first_row) AS kept_start, max(a.last_row) AS kept_end,
        min(b.first_row) AS copied_start, max(b.last_row) AS copied_end,
        count(*) AS shared_invoices, sum(a.rows)::BIGINT AS rows
    FROM by_sheet_invoice a JOIN by_sheet_invoice b USING (invoice_id)
    WHERE a.source_sheet <> b.source_sheet
    GROUP BY 1, 2
    HAVING count(*) > 1 AND sum(a.rows) = sum(b.rows)
), bounded AS (
    SELECT c.* FROM candidates c
    JOIN sheet_bounds a ON a.source_sheet = c.kept_sheet
    JOIN sheet_bounds b ON b.source_sheet = c.copied_sheet
    WHERE c.kept_start > a.first_row AND c.kept_end = a.last_row
        AND c.copied_start = b.first_row AND c.copied_end < b.last_row
        AND c.kept_end - c.kept_start + 1 = c.rows
        AND c.copied_end - c.copied_start + 1 = c.rows
), signed_multiplicities AS (
    SELECT b.kept_sheet, b.copied_sheet, s.raw_values,
        sum(CASE WHEN s.source_sheet = b.kept_sheet THEN 1 ELSE -1 END) AS difference
    FROM bounded b JOIN source_rows s
        ON (s.source_sheet = b.kept_sheet AND s.source_row BETWEEN b.kept_start AND b.kept_end)
        OR (s.source_sheet = b.copied_sheet AND s.source_row BETWEEN b.copied_start AND b.copied_end)
    GROUP BY 1, 2, 3
)
SELECT b.* FROM bounded b
WHERE NOT EXISTS (
    SELECT 1 FROM signed_multiplicities d
    WHERE d.kept_sheet = b.kept_sheet AND d.copied_sheet = b.copied_sheet AND d.difference <> 0
);

CREATE TABLE sheet_overlap_copies AS
WITH ranked AS (
    SELECT b.kept_sheet, b.copied_sheet, s.source_row, s.source_sheet, s.raw_values,
        row_number() OVER (PARTITION BY b.kept_sheet, b.copied_sheet, s.source_sheet, s.raw_values
                           ORDER BY s.source_row) AS occurrence
    FROM sheet_overlap_blocks b JOIN source_rows s
        ON (s.source_sheet = b.kept_sheet AND s.source_row BETWEEN b.kept_start AND b.kept_end)
        OR (s.source_sheet = b.copied_sheet AND s.source_row BETWEEN b.copied_start AND b.copied_end)
)
SELECT b.source_sheet, b.source_row, a.source_sheet AS retained_source_sheet,
    a.source_row AS retained_source_row
FROM ranked a JOIN ranked b USING (kept_sheet, copied_sheet, raw_values, occurrence)
WHERE a.source_sheet = a.kept_sheet AND b.source_sheet = b.copied_sheet;
