import json, sqlite3
from pathlib import Path

data = json.loads(Path("runs/summary_s0.json").read_text())
print(type(data), list(data)[:10] if isinstance(data, dict) else len(data))  # see the structure first

cases = data["results"]
print(cases[0].keys())   # shows the field names of one case

con = sqlite3.connect("analysis/s0.db")
con.execute("DROP TABLE IF EXISTS runs")
con.execute("""CREATE TABLE runs (case_id TEXT, expected TEXT, actual TEXT,
               correct INTEGER, tools TEXT, latency_s REAL, cost_usd REAL)""")
for c in cases:
    con.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,?)", (
        str(c.get("id") or c.get("case_id")), c.get("expected_decision") or c.get("expected"),
        c.get("decision") or c.get("actual"), int(bool(c.get("decision_ok"))),
        ",".join(c.get("tools_called", []) or []), c.get("latency_s"), c.get("cost_usd"))),
con.commit(); print("rows:", con.execute("SELECT COUNT(*) FROM runs").fetchone()[0])
# 1. Total and average cost
print(con.execute("SELECT SUM(cost_usd), AVG(cost_usd) FROM runs").fetchall())

# 2. Average latency for each expected decision
print(con.execute("SELECT expected, AVG(latency_s) FROM runs GROUP BY expected").fetchall())

# 3. Cases where the agent got it wrong
print(con.execute("SELECT * FROM runs WHERE actual <> expected").fetchall())

# 4. The single most expensive case and its tools
print(con.execute("SELECT case_id, cost_usd, tools FROM runs ORDER BY cost_usd DESC LIMIT 1").fetchall())

# 5. How many cases used search_clients
print(con.execute("SELECT COUNT(*) FROM runs WHERE tools LIKE '%search_clients%'").fetchall())

# 6. Is the agent equally reliable for every type of decision
print(con.execute("""
    SELECT expected, COUNT(*) AS cases, AVG(correct) AS pass_rate
    FROM runs
    GROUP BY expected
""").fetchall())
# 7. How much work does the agent do per case, and does more work cost more
print(con.execute("""
    SELECT case_id, expected,
           LENGTH(tools) - LENGTH(REPLACE(tools, ',', '')) + 1 AS n_tools,
           latency_s, cost_usd
    FROM runs
    ORDER BY n_tools DESC
""").fetchall())
