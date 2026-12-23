SELECT country AS dimension_key, country_unknown AS is_unknown,
    delta_net, decrease_rank, increase_rank
FROM country_contributions
WHERE week_start = ? AND (decrease_rank <= 3 OR increase_rank <= 3)
ORDER BY decrease_rank NULLS LAST, increase_rank NULLS LAST, country, country_unknown
LIMIT 6;
