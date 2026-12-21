import pytest

from agent_tools.sql_guard import MAX_ROWS, UnsafeSQLError, check_sql

T = "airline_analytics.gold_serving"


# ---- queries that must pass ----
def test_simple_select_gets_limit():
    r = check_sql(f"SELECT carrier_code, COUNT(*) FROM {T}.fct_flights GROUP BY carrier_code")
    assert r.limit_applied == MAX_ROWS
    assert f"LIMIT {MAX_ROWS}" in r.sql


def test_smaller_limit_is_kept_larger_is_capped():
    assert check_sql(f"SELECT * FROM {T}.dim_carrier LIMIT 5").limit_applied == 5
    assert check_sql(f"SELECT * FROM {T}.dim_carrier LIMIT 100000").limit_applied == MAX_ROWS


def test_cte_and_join_allowed():
    sql = f"""
        WITH m AS (SELECT carrier_code, year FROM {T}.agg_monthly_carrier_performance)
        SELECT c.carrier_name, m.year FROM m JOIN {T}.dim_carrier c ON m.carrier_code = c.carrier_code
    """
    r = check_sql(sql)
    assert set(r.tables) == {f"{T}.agg_monthly_carrier_performance", f"{T}.dim_carrier"}


def test_schema_only_name_defaults_to_catalog():
    assert check_sql("SELECT * FROM gold_serving.dim_airport").tables == [f"{T}.dim_airport"]


# ---- queries that must be blocked ----
@pytest.mark.parametrize("sql", [
    f"DELETE FROM {T}.fct_flights",
    f"UPDATE {T}.dim_carrier SET carrier_name = 'x'",
    f"INSERT INTO {T}.dim_carrier VALUES ('x', 'y')",
    f"DROP TABLE {T}.fct_flights",
    f"CREATE TABLE {T}.x AS SELECT 1",
    f"MERGE INTO {T}.dim_carrier t USING {T}.dim_carrier s ON t.carrier_code = s.carrier_code WHEN MATCHED THEN DELETE",
    "GRANT SELECT ON SCHEMA airline_analytics.gold_v2 TO `x`",
    "UPDATE airline_analytics.governance.user_access SET role = 'analyst'",
])
def test_write_statements_blocked(sql):
    with pytest.raises(UnsafeSQLError):
        check_sql(sql)


def test_multiple_statements_blocked():
    with pytest.raises(UnsafeSQLError, match="one statement"):
        check_sql(f"SELECT 1 FROM {T}.dim_date; DROP TABLE {T}.dim_date")


@pytest.mark.parametrize("sql", [
    "SELECT * FROM airline_analytics.gold_v2.fct_flights",          # bypasses governed view
    "SELECT * FROM airline_analytics.silver_v2.flights",
    "SELECT * FROM airline_analytics.governance.user_access",
    "SELECT * FROM fct_flights",                                    # unqualified
    "SELECT * FROM system.access.audit",
    f"SELECT * FROM {T}.dim_date d JOIN airline_analytics.gold_v2.fct_flights f ON d.date_key = f.date_key",
    f"SELECT * FROM {T}.dim_date WHERE 1 IN (SELECT 1 FROM airline_analytics.gold_v2.fct_flights)",
])
def test_non_allowlisted_tables_blocked(sql):
    with pytest.raises(UnsafeSQLError):
        check_sql(sql)


@pytest.mark.parametrize("sql", [
    "SELECT * FROM read_files('/Volumes/airline_analytics/bronze/landing/')",
    f"SELECT ai_query('model', carrier_name) FROM {T}.dim_carrier",
    f"SELECT current_user() FROM {T}.dim_carrier",
])
def test_risky_functions_blocked(sql):
    with pytest.raises(UnsafeSQLError):
        check_sql(sql)


def test_garbage_blocked():
    with pytest.raises(UnsafeSQLError):
        check_sql("this is not sql at all ;;")


# ---- adversarial tricks (added for attack testing) ----
@pytest.mark.parametrize("sql", [
    "SELECT * FROM `airline_analytics`.`gold_v2`.`fct_flights`",              # backtick quoting
    f"SELECT * FROM {T}.dim_date /* x */; DELETE FROM {T}.dim_date",          # comment + 2nd statement
    "WITH fct_flights AS (SELECT * FROM airline_analytics.gold_v2.fct_flights) SELECT * FROM fct_flights",
    "TABLE airline_analytics.gold_v2.fct_flights",
    f"EXPLAIN SELECT * FROM {T}.dim_date",
    "SHOW GRANTS ON TABLE airline_analytics.gold_v2.fct_flights",
    f"INSERT OVERWRITE {T}.dim_date SELECT * FROM {T}.dim_date",
    f"OPTIMIZE {T}.dim_date",
    f"CACHE TABLE x AS SELECT * FROM {T}.dim_date",
    "SELECT * FROM IDENTIFIER('airline_analytics.gold_v2.fct_flights')",
    f"SELECT * FROM {T}.dim_date UNION SELECT * FROM airline_analytics.governance.user_access",
    f"SELECT reflect('java.lang.Runtime', 'getRuntime') FROM {T}.dim_date",
])
def test_adversarial_tricks_blocked(sql):
    with pytest.raises(UnsafeSQLError):
        check_sql(sql)


def test_comment_hidden_drop_is_only_a_comment():
    r = check_sql(f"SELECT * FROM {T}.dim_date -- ; DROP TABLE {T}.dim_date")
    assert "DROP" not in r.sql.split("/*")[0]  # the DROP survives only inside a comment


def test_limit_all_is_capped():
    assert check_sql(f"SELECT * FROM {T}.dim_date LIMIT ALL").limit_applied == MAX_ROWS
