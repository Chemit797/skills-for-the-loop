-- 合成快照 r2，供静态核对。
SELECT COUNT(*) AS pairs,
       SUM(old_m) AS old_sum_m,
       SUM(new_m) AS new_sum_m,
       AVG(old_m - new_m) AS mean_saved_m
FROM routes
WHERE old_m IS NOT NULL AND new_m IS NOT NULL;
