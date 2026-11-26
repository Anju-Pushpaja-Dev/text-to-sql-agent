"""Phase 7: measure how often the agent is right.

Run from the project root:
    python eval/run_eval.py --split dev                            # while tuning the prompt
    python eval/run_eval.py --split test --runs 3                  # the number you report
    python eval/run_eval.py --split test --runs 3 --no-correction  # same, self-correction off

A question counts as correct when:
- expected "answer":  the agent's result table equals the gold query's result table
- expected "clarify": the agent asked a clarifying question instead of guessing
- expected "refuse":  the agent declined

The model can write different SQL for the same question on different runs, so the
test set is run several times and the mean and range are reported.
"""
import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))
from eval.scorer import compare  # noqa: E402
from src import agent, db  # noqa: E402
from src.config import MAX_CORRECTIONS, MODEL_NAME, REFERENCE_DATE  # noqa: E402
from src.validator import validate  # noqa: E402

QUESTIONS = Path("eval/questions.json")
RESULTS_DIR = Path("eval/results")
EXPECTED_STATUS = {"clarify": "ambiguous", "refuse": "out_of_scope"}
_gold_cache: dict[str, list] = {}


def gold_rows(item: dict) -> list:
    """Run the gold query once and reuse its rows in later runs."""
    if item["id"] not in _gold_cache:
        sql = validate(item["gold_sql"].replace("{today}", REFERENCE_DATE))
        _gold_cache[item["id"]] = db.run_query(sql)[1]
    return _gold_cache[item["id"]]


def run_one(item: dict, max_corrections: int) -> dict:
    record = {"id": item["id"], "category": item["category"], "expected": item["expected"],
              "question": item["question"]}
    try:
        result = agent.ask(item["question"], summarize=False, max_corrections=max_corrections)
    except Exception as exc:  # noqa: BLE001  rate limit, network, ...
        return record | {"scored": False, "correct": False, "strict": False,
                         "note": f"run error: {exc}"}

    record |= {"scored": True, "status": result["status"], "sql": result.get("sql", ""),
               "corrections": result.get("corrections", 0), "strict": False}

    if item["expected"] in EXPECTED_STATUS:
        record["correct"] = result["status"] == EXPECTED_STATUS[item["expected"]]
        record["strict"] = record["correct"]
        return record

    if result["status"] != "answered":
        return record | {"correct": False, "note": result.get("message", "")[:200]}

    verdict = compare(gold_rows(item), result["rows"], ordered=item.get("ordered", False))
    return record | {"correct": verdict["lenient"], "strict": verdict["strict"]}


def score_run(records: list[dict]) -> dict:
    scored = [r for r in records if r["scored"]]
    n = max(len(scored), 1)
    return {
        "scored": len(scored),
        "correct": sum(r["correct"] for r in scored),
        "accuracy": round(100 * sum(r["correct"] for r in scored) / n, 1),
        "strict_accuracy": round(100 * sum(r["strict"] for r in scored) / n, 1),
    }


def summarize(records: list[dict], runs: list[dict], n_questions: int) -> dict:
    scored = [r for r in records if r["scored"]]
    accuracies = [r["accuracy"] for r in runs]

    by_category = defaultdict(list)
    for r in scored:
        by_category[r["category"]].append(r["correct"])
    per_question = defaultdict(list)
    for r in scored:
        per_question[r["id"]].append(r["correct"])

    answered = [r for r in scored if r["expected"] == "answer"]
    return {
        "questions": n_questions,
        "runs": len(runs),
        "accuracy_per_run": accuracies,
        "accuracy_mean": round(sum(accuracies) / len(accuracies), 1),
        "accuracy_min": min(accuracies),
        "accuracy_max": max(accuracies),
        "strict_accuracy_mean": round(sum(r["strict_accuracy"] for r in runs) / len(runs), 1),
        "correct_in_every_run": sum(all(v) for v in per_question.values()),
        "wrong_in_every_run": sum(not any(v) for v in per_question.values()),
        "by_category": {c: f"{sum(v) / len(runs):.1f}/{len(v) // len(runs)}"
                        for c, v in sorted(by_category.items())},
        "needed_correction": sum(r.get("corrections", 0) > 0 for r in answered),
        "rescued_by_correction": sum(r.get("corrections", 0) > 0 and r["correct"] for r in answered),
        "did_not_run": len(records) - len(scored),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--runs", type=int, default=1, help="repeat the whole set this many times")
    parser.add_argument("--no-correction", action="store_true", help="switch self-correction off")
    parser.add_argument("--limit", type=int, default=0, help="run only the first N questions")
    args = parser.parse_args()

    items = [q for q in json.loads(QUESTIONS.read_text(encoding="utf-8")) if q["split"] == args.split]
    if args.limit:
        items = items[: args.limit]
    if not items:
        sys.exit(f"No questions with split '{args.split}' in {QUESTIONS}.")
    max_corrections = 0 if args.no_correction else MAX_CORRECTIONS

    records, runs = [], []
    for run in range(1, args.runs + 1):
        print(f"\n--- Run {run} of {args.runs} ---")
        run_records = []
        for number, item in enumerate(items, start=1):
            record = run_one(item, max_corrections) | {"run": run}
            run_records.append(record)
            mark = "PASS" if record["correct"] else ("SKIP" if not record["scored"] else "FAIL")
            print(f"[{number:>2}/{len(items)}] {mark}  {item['id']:8} {item['category']:13} "
                  f"{item['question'][:55]}")
        runs.append(score_run(run_records))
        records += run_records
        print(f"Run {run}: {runs[-1]['accuracy']}% ({runs[-1]['correct']}/{runs[-1]['scored']})")

    if not any(r["scored"] for r in records):
        sys.exit("\nNo question ran. Check the database connection and the API key, then retry.")

    summary = summarize(records, runs, len(items))
    summary |= {"split": args.split, "model": MODEL_NAME, "max_corrections": max_corrections,
                "reference_date": REFERENCE_DATE, "run_at": datetime.now().isoformat(timespec="seconds")}

    print("\n" + "=" * 60)
    print(f"Accuracy per run: {', '.join(f'{a}%' for a in summary['accuracy_per_run'])}")
    print(f"Mean: {summary['accuracy_mean']}%  (range {summary['accuracy_min']} to "
          f"{summary['accuracy_max']})   strict mean: {summary['strict_accuracy_mean']}%")
    print(f"Correct in every run: {summary['correct_in_every_run']}/{len(items)}   "
          f"wrong in every run: {summary['wrong_in_every_run']}/{len(items)}")
    print("Mean correct per run, by category:")
    for category, score in summary["by_category"].items():
        print(f"  {category:13} {score}")
    print(f"Needed a correction: {summary['needed_correction']}   "
          f"rescued by correction: {summary['rescued_by_correction']}   (all runs together)")
    if summary["did_not_run"]:
        print(f"WARNING: {summary['did_not_run']} question run(s) failed to execute. "
              "Re-run before reporting.")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    mode = "nocorrection" if args.no_correction else "full"
    out = RESULTS_DIR / f"{args.split}_{mode}_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps({"summary": summary, "records": records}, indent=2, default=str),
                   encoding="utf-8")
    print(f"Saved to {out}")


if __name__ == "__main__":
    main()