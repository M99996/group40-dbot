"""Check scoring boundaries and reproduce native detector issues without network."""

import json
import unittest

from audit_cases_offline import block_network, detector_audit, native_helpers
from evaluate_offline import (
    DEFAULT_PROTOCOL, evaluate_records, normalize_label, parse_labels,
    score_prediction, verify_protocol_inputs,
)


class EvaluationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.protocol = json.loads(DEFAULT_PROTOCOL.read_text(encoding="utf-8"))
        cls.vocabulary = cls.protocol["label_vocabulary"]

    def record(self, labels, **changes):
        record = {"case_id": "testing_cases_2", "status": "completed",
                  "labels": labels, "root_cause": "Observed workload; attribution remains uncertain."}
        record.update(changes)
        return record

    def score(self, labels, **changes):
        return score_prediction(self.record(labels, **changes), ["highly deletes"], self.vocabulary)

    def test_exact_match_and_syntactic_normalization(self):
        result = self.score("['  HIGHLY_DELETES  ']")
        self.assertTrue(result["exact_match"])
        self.assertEqual(result["f1"], 1)
        self.assertEqual(normalize_label(" CPU__CONTENTION "), "cpu contention")

    def test_extra_cpu_label_lowers_precision_and_exact_match(self):
        result = self.score(["highly deletes", "CPU CONTENTION"])
        self.assertFalse(result["exact_match"])
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (1, 1, 0))
        self.assertEqual(result["precision"], 0.5)
        self.assertAlmostEqual(result["f1"], 2 / 3)

    def test_unknown_labels_are_not_silently_removed(self):
        result = self.score(["highly deletes", "unrecognized cause"])
        self.assertEqual(result["unknown_labels"], ["unrecognized cause"])
        self.assertEqual(result["fp"], 1)

    def test_duplicates_do_not_inflate_counts(self):
        result = self.score(["highly deletes", "HIGHLY_DELETES"])
        self.assertEqual(result["duplicate_labels"], 1)
        self.assertEqual(result["tp"], 1)

    def test_none_and_empty_list_miss_reference(self):
        for value in [None, "None", "null", [], "[]"]:
            with self.subTest(value=value):
                result = self.score(value)
                self.assertTrue(result["label_format_valid"])
                self.assertEqual((result["f1"], result["fn"]), (0, 1))

    def test_no_prose_extraction_or_automatic_format_repair(self):
        for value in ["Labels: ['highly deletes']", "```json\n[\"highly deletes\"]\n```",
                      "['highly deletes'", {"labels": ["highly deletes"]}, [1], [""]]:
            with self.subTest(value=value):
                result = self.score(value)
                self.assertFalse(result["label_format_valid"])
                self.assertEqual((result["tp"], result["f1"]), (0, 0))

    def test_failed_run_cannot_receive_credit_for_partial_labels(self):
        for status in ["failed", "timeout", "blocked", "not_run"]:
            result = self.score(["highly deletes"], status=status)
            self.assertFalse(result["scoreable"])
            self.assertEqual(result["fn"], 1)

    def test_missing_analysis_is_not_a_completed_diagnosis(self):
        result = self.score(["highly deletes"], root_cause="  ")
        self.assertFalse(result["scoreable"])
        self.assertEqual(result["f1"], 0)

    def test_compound_and_similar_labels_remain_distinct(self):
        labels, _ = parse_labels(["INSERT_LARGE_DATA", "highly concurrent commits or highly concurrent inserts"])
        self.assertEqual(len(labels), 2)

    def test_all_missing_runs_remain_in_denominator(self):
        report = evaluate_records([], self.protocol)["summaries"]["full_dbot"]
        self.assertEqual(report["planned_runs"], 5)
        self.assertEqual(report["supplied_runs"], 0)
        self.assertEqual(report["exact_set_accuracy"], 0)
        self.assertEqual(report["fn"], 7)

    def full_records(self):
        return [{"condition": "full_dbot", "replicate": 1, "case_id": case["case_id"],
                 "status": "completed", "labels": case["reference_labels"],
                 "root_cause": "Synthetic scorer fixture only.", "input_sha256": case["source_sha256"]}
                for case in self.protocol["cases"]]

    def test_complete_perfect_synthetic_grid(self):
        result = evaluate_records(self.full_records(), self.protocol)["summaries"]["full_dbot"]
        self.assertEqual(result["exact_set_accuracy"], 1)
        self.assertEqual(result["micro_f1"], 1)
        self.assertEqual(result["macro_case_f1"], 1)

    def test_one_missing_run_reduces_macro_denominator(self):
        records = self.full_records()[:-1]
        result = evaluate_records(records, self.protocol)["summaries"]["full_dbot"]
        self.assertEqual(result["exact_set_accuracy"], 0.8)
        self.assertEqual(result["macro_case_f1"], 0.8)

    def test_duplicate_and_unplanned_runs_are_rejected(self):
        records = self.full_records()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            evaluate_records(records + [records[0]], self.protocol)
        for updates in [{"replicate": 2}, {"replicate": True}, {"condition": "unplanned"}]:
            changed = dict(records[0], **updates)
            with self.assertRaises(ValueError):
                evaluate_records([changed], self.protocol)

    def test_wrong_or_unverified_input_hash_is_rejected(self):
        for value in [None, "wrong-case-hash"]:
            record = dict(self.full_records()[0], input_sha256=value)
            with self.assertRaisesRegex(ValueError, "frozen input"):
                evaluate_records([record], self.protocol)

    def test_evidence_support_is_never_inferred_from_label_agreement(self):
        result = self.score(["highly deletes"])
        self.assertEqual(result["evidence_support"], "not_automatically_scored")

    def test_frozen_case_hashes_and_annotations_match(self):
        verify_protocol_inputs(self.protocol)


class NativeAuditTests(unittest.TestCase):
    def test_native_defects_are_reproduced_without_modification(self):
        detector, _, _ = native_helpers()
        result = detector_audit(detector)
        self.assertFalse(result["temporal_order_changes_score"])
        self.assertIsNotNone(result["top_five_exhausted_score_map"]["error"])

    def test_network_guard_rejects_connections_and_dns(self):
        for event in ["socket.connect", "socket.getaddrinfo", "http.client.connect", "urllib.Request"]:
            with self.assertRaisesRegex(RuntimeError, "forbidden"):
                block_network(event, ())


if __name__ == "__main__":
    unittest.main()
