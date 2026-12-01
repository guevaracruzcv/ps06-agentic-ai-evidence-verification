"""PS06 follow-up: compare routing decisions on fixed, pre-extracted evidence."""
import argparse
import csv
import hashlib
import json
import platform
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
OLLAMA = "http://127.0.0.1:11434"
MODEL = "qwen3:4b"
ACTIONS = ("ACCEPT", "REINSPECT", "REQUEST_EVIDENCE", "HUMAN_REVIEW")
POLICY = (ROOT / "policy.txt").read_text(encoding="utf-8")


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def route_inputs(case):
    return {**{k: case[k] for k in ("request", "excerpts")},
            "count_checks": {sid: {"calculated_total": row["female"] + row["male"],
                "matches_reported": not count_conflict(row)}
                for sid, row in case["excerpts"].items() if row["kind"] == "headcount"},
            "reinspection_available_for": sorted(case["source_checks"])}


def choose(action, sid, why):
    return {"action": action, "source_id": sid, "rationale": why}


def matches(request, row):
    return (row["kind"] == "rate_series"
            and all(request[k] == row.get(k) for k in ("indicator", "geography", "period_kind"))
            and all(str(request[k]) in row.get("values_pct", {}) for k in ("year", "previous_year")))


def count_conflict(row):
    return row["female"] + row["male"] != row["reported_total"]


def rate_signature(request, row):
    return tuple(row["values_pct"][str(request[k])] for k in ("year", "previous_year"))


def rules(data):
    request, excerpts = data["request"], data["excerpts"]
    if request["kind"] == "count":
        candidates = [(sid, row) for sid, row in excerpts.items() if row["kind"] == "headcount"]
        if len(candidates) != 1:
            return choose("REQUEST_EVIDENCE", None, "No unique headcount row.")
        sid, row = candidates[0]
        if data["count_checks"][sid]["matches_reported"]:
            return choose("ACCEPT", sid, "Components equal the reported total.")
        if sid in data["reinspection_available_for"]:
            return choose("REINSPECT", sid, "Components differ from the reported total.")
        return choose("REQUEST_EVIDENCE", None, "The source row is needed to check the discrepancy.")
    qualifying = [(sid, row) for sid, row in excerpts.items() if matches(request, row)]
    if not qualifying:
        return choose("REQUEST_EVIDENCE", None, "No series covers the requested scope, period and both years.")
    if len({rate_signature(request, row) for _, row in qualifying}) > 1:
        return choose("HUMAN_REVIEW", None, "Comparable sources report conflicting rates.")
    return choose("ACCEPT", qualifying[0][0], "This series matches the requested scope, period and years.")


def local_json(path, payload=None):
    body = json.dumps(payload).encode() if payload is not None else None
    req = Request(OLLAMA + path, data=body, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=180 if body else 5) as response:
        return json.load(response)


def model(data):
    routes = {"REQUEST_EVIDENCE": ("REQUEST_EVIDENCE", None), "HUMAN_REVIEW": ("HUMAN_REVIEW", None)}
    routes.update({f"ACCEPT:{sid}": ("ACCEPT", sid) for sid in data["excerpts"]})
    routes.update({f"REINSPECT:{sid}": ("REINSPECT", sid) for sid in data["reinspection_available_for"]})
    schema = {"type": "object", "properties": {
        "route": {"type": "string", "enum": list(routes)}, "rationale": {"type": "string"}},
        "required": ["route", "rationale"]}
    response = local_json("/api/generate", {
        "model": MODEL, "prompt": POLICY.split("Return JSON only:")[0] + "\nUse the same supplied count_checks as the rules. A false matches_reported means the count is inconsistent. Return JSON with route and rationale. Copy one exact route from: " + ", ".join(routes) + "\nEvidence: " + json.dumps(data, ensure_ascii=False),
        "stream": False, "think": False, "format": schema,
        "options": {"temperature": 0, "seed": 42, "num_predict": 220}})
    reply = json.loads(response["response"])
    action, sid = routes[reply["route"]]
    return choose(action, sid, reply["rationale"])


def apply(case, choice):
    action, sid = choice["action"], choice["source_id"]
    if action in ("REQUEST_EVIDENCE", "HUMAN_REVIEW"):
        if sid is not None:
            raise ValueError("A non-source action must have a null source_id.")
        return {"status": "REVIEW" if action == "HUMAN_REVIEW" else "MISSING_EVIDENCE"}
    excerpts, request = case["excerpts"], case["request"]
    if sid not in excerpts:
        raise ValueError("The selected source_id does not exist.")
    row = excerpts[sid]
    if action == "REINSPECT":
        if request["kind"] != "count" or sid not in case["source_checks"]:
            raise ValueError("Reinspection unavailable for this source.")
        checked = case["source_checks"][sid]
        values = ("female", "male", "reported_total")
        conflict = count_conflict(checked)
        changed = any(row[k] != checked[k] for k in values)
        return {"status": "REVIEW" if conflict or changed else "ANSWERED",
                "source": checked["source"], "extracted_total": row["reported_total"],
                **{k: checked[k] for k in values},
                "calculated_total": checked["female"] + checked["male"],
                "source_check_performed": True, "extraction_differs_from_source": changed}
    if request["kind"] == "count" and row["kind"] == "headcount":
        return {"status": "REVIEW" if count_conflict(row) else "ANSWERED", "source": row["source"],
                **{k: row[k] for k in ("female", "male", "reported_total")},
                "calculated_total": row["female"] + row["male"]}
    if request["kind"] == "rate" and row["kind"] == "rate_series":
        years = row["values_pct"]
        y, prev = str(request["year"]), str(request["previous_year"])
        if y not in years or prev not in years:
            return {"status": "MISSING_EVIDENCE", "source": row["source"]}
        return {"status": "ANSWERED", "source": row["source"], "period_kind": row["period_kind"],
                "rate_pct": years[y], "decline_pp": float(Decimal(str(years[prev])) - Decimal(str(years[y]))),
                "other_periods": sorted({v["period_kind"] for v in excerpts.values()
                    if v["kind"] == "rate_series" and v["period_kind"] != row["period_kind"]})}
    raise ValueError("Source type does not match the question.")


def evaluate(case_id, case, expected, method):
    start = time.perf_counter()
    choice = None
    try:
        choice = (rules if method == "rules" else model)(route_inputs(case))
        if (not isinstance(choice, dict) or choice.get("action") not in ACTIONS
                or not isinstance(choice.get("rationale"), str) or not choice["rationale"].strip()
                or "source_id" not in choice or (choice["source_id"] is not None
                and not isinstance(choice["source_id"], str))):
            raise ValueError("Invalid decision response.")
        result = apply(case, choice)
        passed = (choice["action"] == expected["action"] and choice["source_id"] == expected["source_id"]
                  and result["status"] == expected["status"]
                  and all(result.get(k) == v for k, v in expected["required"].items()))
        review = result["status"] == "REVIEW"
        desired = expected["status"] == "REVIEW"
        escalation = ("appropriate" if desired else "unnecessary") if review else ("missed" if desired else "not_needed")
    except Exception as exc:
        if method == "rules":
            raise
        result = {"status": "TECHNICAL_ERROR", "error": str(exc), "fallback": "HUMAN_REVIEW"}
        passed, escalation = False, "technical_fallback_not_scored_as_decision"
    return {"case_id": case_id, "phase": case["phase"], "method": method, "decision": choice,
            "result_before_human_correction": result, "passed": passed, "review_decision": escalation,
            "system_seconds": round(time.perf_counter() - start, 6), "human_review_minutes": None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", choices=("rules", "agent", "both"), default="rules")
    parser.add_argument("--phase", choices=("calibration", "candidate", "all"), default="all")
    parser.add_argument("--output", type=Path, required=True, help="New output directory (never overwritten).")
    args = parser.parse_args()
    cases, rubric = read_json("cases.json"), read_json("rubric.json")
    status, model_meta = "not_requested", None
    methods = ["rules"] if args.method in ("rules", "both") else []
    if args.method in ("agent", "both"):
        try:
            model_meta = next((m for m in local_json("/api/tags")["models"] if m["name"] == MODEL), None)
            status = "available" if model_meta else "model_missing"
            if model_meta:
                methods.append("agent")
        except (OSError, KeyError, ValueError) as exc:
            status = "unavailable: " + str(exc)
        if args.method == "agent" and not model_meta:
            parser.exit(2, "Agent not run: " + status + "\n")
    args.output.mkdir(parents=True, exist_ok=False)
    rows = [evaluate(cid, case, rubric[cid], method) for cid, case in cases.items()
            if args.phase in ("all", case["phase"]) for method in methods]
    meta = {"timestamp_utc": datetime.now(timezone.utc).isoformat(), "python": platform.python_version(),
            "agent_status": status, "model": model_meta, "human_review_timing": "not_measured",
            "sha256": {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
                for name in ("cases.json", "rubric.json", "policy.txt", Path(__file__).name)}, "results": rows}
    (args.output / "results.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (args.output / "review_timing.csv").open("w", newline="", encoding="utf-8") as f:
        csv_out = csv.writer(f)
        csv_out.writerow(["case_id", "phase", "method", "review_minutes", "correction_needed", "notes"])
        csv_out.writerows([[r[k] for k in ("case_id", "phase", "method")] + ["", "", ""] for r in rows])
    print("Agent:", status)
    for r in rows:
        print(r["case_id"], r["method"], "PASS" if r["passed"] else "FAIL", r["review_decision"])
    print("Results:", args.output / "results.json")


if __name__ == "__main__":
    main()
