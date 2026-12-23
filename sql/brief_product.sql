SELECT stock_code AS dimension_key, stock_code_unknown AS is_unknown,
    delta_net, decrease_rank, increase_rank
FROM product_contributions
WHERE week_start = ? AND (decrease_rank <= 3 OR increase_rank <= 3)
ORDER BY decrease_rank NULLS LAST, increase_rank NULLS LAST, stock_code, stock_code_unknown
LIMIT 6;
