"""Static knowledge the agent needs before writing SQL: what each table is, how to
join them, and how each metric is defined. Taken from the lakehouse data dictionary
(airline-data-lakehouse/docs/gold_data_dictionary.md), so the agent reuses the same
definitions as the dashboard and Genie instead of inventing its own."""

T = "airline_analytics.gold_serving"

TABLES = {
    "fct_flights": "One row per flight, 2004 to Sep 2026 (~148.5M rows). Governed: partners see only "
                   "their carrier, tail_number is masked. LARGE: prefer the aggregate tables or the "
                   "metric view unless you need flight-level detail.",
    "agg_monthly_carrier_performance": "One row per (year, month, carrier_code), ~4.5K rows. Counts, delay "
                   "averages and delay-cause minute sums. Best first choice for carrier trends.",
    "agg_daily_carrier_route_performance": "One row per (flight_date, carrier_code, origin, dest), ~53M rows. "
                   "Use for route- or airport-level questions; always filter on flight_date.",
    "mv_carrier_route_performance": "Metric view (semantic layer) over the daily aggregate. Query measures "
                   "with MEASURE(<name>) and GROUP BY dimensions. Has carrier_name already resolved.",
    "dim_carrier": "Carrier code to airline name, time-bounded (code OH = Comair to 2010, PSA Airlines from 2018).",
    "dim_airport": "Airport code to city/state. Role-playing: join twice for origin and dest.",
    "dim_date": "Calendar 2004-2030 with weekday, weekend and US federal holiday flags.",
}

JOIN_RULES = f"""\
- dim_carrier: ALWAYS join on carrier_code AND date range, never on code alone (OH is two airlines):
    JOIN {T}.dim_carrier c ON f.carrier_code = c.carrier_code
     AND f.flight_date BETWEEN c.effective_start AND c.effective_end
  (for agg_monthly use make_date(year, month, 1) in place of flight_date)
- dim_airport: JOIN {T}.dim_airport o ON f.origin = o.airport_code (and again as d for f.dest)
- dim_date: JOIN {T}.dim_date d ON f.flight_date = d.date_key
- Flight-level attributes (haul_length, departure_time_block, tail_number, cancellation_reason)
  exist only in fct_flights: filter it to one month (year AND month) to keep queries fast.
- Delay averages in aggregate tables are already averages: weight by completed_count, never AVG() them again.
"""

METRICS = {
    "on_time_arr_pct": ("Share of completed flights that arrived less than 15 minutes late.",
                        "1 - SUM(arr_del15_count) / SUM(completed_count)  -- or MEASURE(on_time_arr_pct)",
                        "Denominator is completed flights, not scheduled: cancelled flights have no arrival."),
    "on_time_dep_pct": ("Share of completed flights that departed less than 15 minutes late.",
                        "1 - SUM(dep_del15_count) / SUM(completed_count)  -- or MEASURE(on_time_dep_pct)",
                        "Same denominator rule as on_time_arr_pct."),
    "cancellation_rate": ("Share of scheduled flights that were cancelled.",
                          "SUM(cancelled_count) / SUM(flight_count)  -- or MEASURE(cancellation_rate)",
                          "Denominator is all scheduled flights."),
    "avg_arr_delay_min": ("Average signed arrival delay in minutes (negative = early), non-cancelled flights.",
                          "SUM(avg_arr_delay_min * completed_count) / SUM(completed_count)  -- or MEASURE(avg_arr_delay_min)",
                          "Never AVG(avg_arr_delay_min): that averages averages and weights small groups wrongly."),
    "avg_dep_delay_min": ("Average signed departure delay in minutes (negative = early).",
                          "SUM(avg_dep_delay_min * completed_count) / SUM(completed_count)  -- or MEASURE(avg_dep_delay_min)",
                          "Same weighting rule as avg_arr_delay_min."),
    "on_time_arr_score": ("On-time arrival rate shrunk toward the global average (prior weight 1000 flights), "
                          "for ranking best/worst routes fairly.",
                          "MEASURE(on_time_arr_score) on mv_carrier_route_performance",
                          "Prior is a fixed global constant (0.8009); carrier-filtered rankings are directional only."),
    "delay_causes": ("Minutes of delay by cause: carrier, weather, nas, security, late_aircraft.",
                     "SUM(<cause>_delay_min) on the aggregate tables",
                     "Only reported for flights 15+ minutes late; in fct_flights these columns are mostly null by design."),
    "flight_volume": ("Number of scheduled flights.",
                      "SUM(flight_count) on aggregates, COUNT(*) on fct_flights, or MEASURE(total_flights)",
                      "2018 jump of ~27% is a DOT reporting change (more carriers/airports), not real growth: compare rates, not counts, across 2018."),
}
