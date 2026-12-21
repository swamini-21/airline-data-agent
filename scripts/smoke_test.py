"""Step 1 smoke test: can we reach the governed gold_serving views?"""
import os
from dotenv import load_dotenv
from databricks import sql

load_dotenv()

with sql.connect(
    server_hostname=os.environ["DATABRICKS_SERVER_HOSTNAME"],
    http_path=os.environ["DATABRICKS_HTTP_PATH"],
    access_token=os.environ["DATABRICKS_TOKEN"],
) as conn:
    with conn.cursor() as cur:
        # Which role does the agent run as? (from your governance table)
        cur.execute("""
            SELECT role, carrier_code
            FROM airline_analytics.governance.user_access
            WHERE user_email = current_user()
        """)
        print("My role:", cur.fetchall())

        cur.execute("SHOW TABLES IN airline_analytics.gold_serving")
        print("gold_serving objects:", [r[1] for r in cur.fetchall()])

        # Confirms the row count for the resume (one-time, not part of the agent)
        cur.execute("SELECT COUNT(*) FROM airline_analytics.gold_serving.fct_flights")
        print("fct_flights rows:", cur.fetchone()[0])