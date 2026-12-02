"""Attach blind process verdicts and their usage to a saved diagnosis run."""

from collections import Counter
import json
import time

from grade_process import load_inputs, read_verdict, review_lock, run_review, save_document
from reporting import render, table_totals
from review_process import NORMALIZE_LABEL, prepare_run, publish_packets, write_atomic
from usage import summarize_usage


def apply_verdict(item, packet, review, result_path):
    causes = review.get("verdicts", [])
    supported = {cause["label"] for cause in causes if cause["verdict"] == "supported"}
    reviewable = sum(cause["verdict"] != "not_assessable" for cause in causes)
    emitted = set(packet["reported_labels"])
    outcome = "root_causes_reviewed" if reviewable else "not_assessable"
    score = {
        "review_type": packet["review_type"], "verdict": review.get("verdict", outcome),
        "emitted_causes": len(emitted), "reviewable_causes": reviewable, "supported_causes": len(supported),
        "result": result_path, "heval_style": None, "heval_provisional": False,
    }
    references = {NORMALIZE_LABEL(label) for label in item.get("reference_labels", [])}
    if references and packet["review_type"] != "not_assessable":
        score["heval_style"] = max(0.0, (len(supported & references) - 0.1 * len(emitted - references)) / len(references))
        score["heval_provisional"] = reviewable < len(emitted) or score["verdict"] == "not_assessable"
    return score


def collect_process_results(batch, run, cases, verdict_dir, errors):
    scores = []
    for item in run["items"]:
        case = f"{batch.parent.name}/{item['id']}"
        score = {
            "verdict": "pending", "emitted_causes": len(item.get("predicted_labels", [])),
            "reviewable_causes": 0, "supported_causes": 0,
        }
        if case in cases:
            _, packet = cases[case]
            score["review_type"] = packet["review_type"]
            result = verdict_dir / f"{packet['review_id']}.json"
            if result.is_file():
                try:
                    document = read_verdict(result, case, packet)
                except (KeyError, OSError, TypeError, ValueError) as error:
                    errors[case] = f"Saved verdict failed validation ({type(error).__name__})."
                else:
                    score = apply_verdict(item, packet, document["review"], result.relative_to(batch).as_posix())
        if "result" not in score and case in errors:
            score.update(verdict="error", error=errors[case])
        item["process_review"] = score
        scores.append(score)

    counts = Counter(score["verdict"] for score in scores)
    heval = [score["heval_style"] for score in scores
             if score.get("heval_style") is not None and not score["heval_provisional"]]
    recorded = sum("result" in score for score in scores)
    return {
        "status": "completed" if recorded == len(scores) else "partial" if recorded else "failed",
        "recorded_cases": recorded, "total_cases": len(scores), "verdict_counts": dict(counts),
        "emitted_causes": sum(score["emitted_causes"] for score in scores),
        "reviewable_causes": sum(score["reviewable_causes"] for score in scores),
        "supported_causes": sum(score["supported_causes"] for score in scores),
        "fully_supported_cases": sum(0 < score["supported_causes"] == score["emitted_causes"] for score in scores),
        "cases_with_emitted_causes": sum(score["emitted_causes"] > 0 for score in scores),
        "mean_heval_style": sum(heval) / len(heval) if heval else None,
        "heval_cases": len(heval),
    }


def evaluate_process_run(batch, *, allow_api=True):
    specification = json.loads((batch / "protocol.json").read_text(encoding="utf-8"))
    if specification.get("kind") != "diagnosis" or specification.get("process_review") is not True:
        raise ValueError("Choose a saved diagnosis run that enabled process evaluation.")
    if not (batch / "run.json").is_file():
        raise ValueError("The diagnosis run has no saved results yet.")
    root = (batch / "private" / "process_review").resolve()
    if not root.is_relative_to(batch.resolve()):
        raise ValueError("The process review path must stay inside the saved run.")
    root.mkdir(parents=True, exist_ok=True)
    verdict_dir = root / "verdicts"
    with review_lock(root):
        path = batch / "run.json"
        run = json.loads(path.read_text(encoding="utf-8"))
        if run.get("kind") != "diagnosis" or "process_review" not in run:
            raise ValueError("Choose a saved diagnosis run that enabled process evaluation.")
        started = time.monotonic()
        cases, errors = {}, {}
        failure = None
        cancelled = False
        try:
            if not (root / "protocol.json").is_file():
                packets, index = prepare_run(batch)
                publish_packets(batch, packets, index)
            cases, _ = load_inputs([batch])
            errors = run_review(root, [batch], [], artifact_dir=verdict_dir, continue_on_error=True,
                                allow_api=allow_api)
        except KeyboardInterrupt:
            cancelled = True
        except Exception as error:
            failure = f"Process evaluation stopped ({type(error).__name__})."
            print(failure, flush=True)

        review = collect_process_results(batch, run, cases, verdict_dir, errors)
        if cancelled:
            review["status"] = "cancelled"
        if failure:
            review["error"] = failure
            if review["status"] == "completed":
                review["status"] = "partial"
        elapsed = time.monotonic() - started
        review["elapsed_seconds"] = round(run["process_review"].get("elapsed_seconds", 0) + elapsed, 3)
        if (root / "protocol.json").is_file():
            review["protocol"] = (root / "protocol.json").relative_to(batch).as_posix()
        run["process_review"] = review
        run["elapsed_seconds"] = round(run["elapsed_seconds"] + elapsed, 3)
        run["usage"]["process_review"] = summarize_usage(verdict_dir / "reviewer_usage.jsonl")["process_review"]
        run["usage_total"] = table_totals(run["usage"])
        save_document(path, run)
        write_atomic(batch / "analysis.md", render(run).encode("utf-8"))
    print(f"Process evaluation {review['status']}: {review['recorded_cases']}/{review['total_cases']} records.",
          flush=True)
    return 0 if run["status"] == "completed" and review["status"] == "completed" and not failure else 1
