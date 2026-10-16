import json
d = json.load(open("runs/summary_s1_final.json", encoding="utf-8"))
for r in d["results"]:
    if not r["case_claim_ok"]:
        approved = [a["approved"] for a in r["approvals"]]
        print(f'case {r["id"]:>2} run {r["run"]}  {r["expected"]:<22}  tools={r["tools_called"]}  approvals={approved}')