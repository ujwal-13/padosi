-- Run from the padosi_seed folder:  psql "postgresql://user:pass@localhost:5432/padosi" -f schema.sql -f load.sql
\copy merchants (merchant_id,name,establishment,cuisines,lat,lon,locality,address,avg_cost_for_two,price_range,rating,votes,source,zomato_res_id,osm_id,category,hours_source,avg_ticket_inr,lane_id,enrolled,hours_text) FROM 'seed/merchants.csv' CSV HEADER
\copy merchant_hours FROM 'seed/merchant_hours.csv' CSV HEADER
\copy hourly_busyness FROM 'seed/hourly_busyness.csv' CSV HEADER
\copy partner_pairs FROM 'seed/partner_pairs.csv' CSV HEADER
\copy perks FROM 'seed/perks.csv' CSV HEADER
\copy referral_rules FROM 'seed/referral_rules.csv' CSV HEADER
\copy customers FROM 'seed/customers.csv' CSV HEADER
\copy transactions FROM 'seed/transactions.csv' CSV HEADER
\copy next_stop_prompts FROM 'seed/next_stop_prompts.csv' CSV HEADER
\copy passes FROM 'seed/passes.csv' CSV HEADER
\copy weekly_partner_report FROM 'seed/weekly_partner_report.csv' CSV HEADER
ANALYZE;

-- Example: open partners within 400 m of a lunch spot at 14:00 on a Monday, best hour-fit first
-- SELECT b.name, b.category, round(ST_Distance(a.geom, b.geom)) AS m, hb.busyness
-- FROM merchants a JOIN merchants b ON ST_DWithin(a.geom, b.geom, 400) AND a.merchant_id <> b.merchant_id
-- JOIN merchant_hours h ON h.merchant_id = b.merchant_id AND h.dow = 0 AND 14*60 BETWEEN h.open_min AND h.close_min
-- LEFT JOIN hourly_busyness hb ON hb.merchant_id = b.merchant_id AND hb.weekday_type = 'weekday' AND hb.hour = 14
-- WHERE a.merchant_id = 'M00012' AND b.enrolled
-- ORDER BY hb.busyness NULLS LAST, m;
