"""Exercise the action parser and UCT retry loop with offline responses."""

import ast
from contextlib import redirect_stdout
from copy import deepcopy
import datetime
import io
import json
from pathlib import Path
import re
import runpy
import time
from types import SimpleNamespace
from typing import Union
import unittest
from unittest.mock import Mock


SOURCE = Path(__file__).resolve().parents[3] / "third_party/DB-GPT/multiagents"
TREE = "reasoning_algorithms/tree_of_thought"


def load_selected(source, names, namespace):
    # Importing the agent package can load model clients and recorded-case settings.
    path = SOURCE / source
    parsed = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    body = [node for node in parsed.body
            if getattr(node, "name", None) in names or
            (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names
                                                 for t in node.targets))]
    exec(compile(ast.Module(body=body, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


def offline_classes():
    scope = runpy.run_path(str(SOURCE / "utils/utils.py"))
    scope.update(Union=Union, re=re, json=json, OutputParser=object, OutputParserError=ValueError,
                 output_parser_registry=SimpleNamespace(register=lambda name: lambda cls: cls),
                 combine_similar_answers=lambda text, **kwargs: text)
    load_selected("agent_conf/output_parser.py", {"DBDiag"}, scope)
    load_selected(f"{TREE}/Tree/Tree.py", {"tree_node"}, scope)
    scope.update(base_search_method=object, BaseMemory=object, Field=object, deepcopy=deepcopy,
                 datetime=datetime, colored=lambda text, color: text,
                 add_display_message=lambda *args, **kwargs: None, time=time,
                 DIVERSITY_PROMPT="Consider alternatives: {previous_candidate}")
    load_selected(f"{TREE}/UCT_vote_function.py",
                  {"UCT_vote_function", "ACTION_ATTEMPTS", "ACTION_FORMAT_REMINDER"}, scope)
    return scope


def action_text(tool, arguments):
    return f"Thought: Use the recorded evidence.\nAction: {tool}\nAction Input: {json.dumps(arguments)}"


FINISH = action_text("Speak", {"diagnose": "Evidence is limited.", "solution": [], "knowledge": ""})


class SavedReplies:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.requests = []

    def change_messages(self, role_description, messages):
        self.next_request = messages

    def parse(self, role, task):
        self.requests.append(deepcopy(self.next_request))
        # Match the API adapter's treatment of per-message timestamps.
        for message in self.next_request:
            message.pop("time", None)
        try:
            return {"role": "assistant", "content": next(self.responses)}
        except StopIteration:
            raise AssertionError("An extra model response was requested") from None


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.native = offline_classes()

    def setUp(self):
        self.log = io.StringIO()
        capture = redirect_stdout(self.log)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)
        self.parser = self.native["DBDiag"]()
        self.tool_calls = []

    def search(self, replies, tool_result="A recorded observation."):
        root = self.native["tree_node"]()
        root.messages = [{"role": "user", "content": "Archived case evidence.", "time": "12:00:00"}]
        root.node_type = "Action Input"

        def call_tool(name, **kwargs):
            self.tool_calls.append((name, kwargs))
            return tool_result

        root.env = SimpleNamespace(tool=SimpleNamespace(call_function=call_tool), status=0,
                                   check_success=lambda message: '"solution"' in message["content"],
                                   get_score=lambda: 0)
        search = self.native["UCT_vote_function"].__new__(self.native["UCT_vote_function"])
        search.name, search.role_description = "CpuExpert", "Use recorded evidence."
        search.llm, search.output_parser = SavedReplies(replies), self.parser
        search.tree, search.alert_dict = SimpleNamespace(root=root), []
        search.start_time, search.end_time = "0", "115"
        search.diag_id, search.enable_prometheus = 0, False
        search.now_simulation_count, search.status, search.terminal_node = 0, 0, []
        search.make_decision_by_value = Mock(return_value=-1)
        search.make_reflection, search.vote = Mock(), Mock()
        return search, root

    def test_parser_accepts_fenced_action_but_not_an_action_quoted_in_prose(self):
        fence = chr(96) * 3
        good = action_text("inspect", {"metric": "node_load1"})
        wrapped = f"{fence}markdown\r\n{good}\r\n{fence}"
        self.assertEqual(self.parser.parse(wrapped).tool, "inspect")
        self.assertIsNone(self.parser.parse("Here is an example:\n" + wrapped))

    def test_parser_rejects_empty_text_and_invalid_json_shapes(self):
        for value in (None, "", "  \t", "Action: inspect", action_text("inspect", ["node_load1"]),
                      action_text("Speak", "plain text"), action_text("Speak", {"solution": [123]}),
                      "Thought: inspect\nAction: inspect\nAction Input: {"):
            with self.subTest(value=value):
                self.assertIsNone(self.parser.parse({"content": value}))

    def test_last_retry_is_parsed_and_only_accepted_reply_enters_history(self):
        search, root = self.search(["A possible bottleneck.", "", FINISH])
        history = deepcopy(root.messages)
        node, _ = search.default_policy(root, [], 24)
        self.assertTrue(node.is_terminal)
        self.assertEqual(root.messages, history)
        self.assertEqual(node.messages, history + [{"role": "assistant", "content": FINISH}])
        self.assertEqual(len(search.llm.requests), 3)
        prompts = [request[-1]["content"] for request in search.llm.requests]
        self.assertIn("Thought:", prompts[0])
        self.assertIn("did not match the action format", prompts[1])
        self.assertIn("was empty", prompts[2])
        self.assertEqual(len(set(prompts)), 3)
        self.assertTrue(all(request[:-1] == history for request in search.llm.requests))
        self.assertEqual(self.log.getvalue().count("Fail to parse the response, retrying ..."), 2)

    def test_tool_observation_and_completed_action_stay_on_their_branch(self):
        tool_reply = action_text("inspect", {"metric": "node_load1"})
        search, root = self.search([tool_reply, FINISH, FINISH])
        history = deepcopy(root.messages)
        first, _ = search.default_policy(root, [], 24)
        second, _ = search.default_policy(root, [], 24)
        self.assertTrue(first.is_terminal and second.is_terminal)
        self.assertEqual(self.tool_calls, [("inspect", {"metric": "node_load1"})])
        self.assertTrue(any(m["content"] == "Observation: A recorded observation." for m in first.messages))
        self.assertEqual(root.messages, history)
        self.assertEqual(second.messages[:-1], history)
        self.assertNotIn(FINISH, [m["content"] for m in search.llm.requests[2]])

    def test_knowledge_action_uses_one_recorded_window_when_alerts_are_empty(self):
        reply = action_text("match_diagnose_knowledge", {"start_time": 99, "alert_metric": "invented"})
        search, root = self.search([reply, FINISH], tool_result=("Measured CPU evidence.", [], []))
        node, _ = search.default_policy(root, [], 24)
        self.assertTrue(node.is_terminal)
        self.assertEqual(self.tool_calls, [("match_diagnose_knowledge", {
            "start_time": "0", "end_time": "115", "metric_name": "CpuExpert",
            "diag_id": "0", "enable_prometheus": False,
        })])
        self.assertTrue(any(m["content"] == "Observation: Measured CPU evidence." for m in search.llm.requests[1]))

    def test_knowledge_action_preserves_each_recorded_alert(self):
        reply = action_text("match_diagnose_knowledge", {})
        search, root = self.search([reply, FINISH], tool_result=("Alert-specific evidence.", [], []))
        search.alert_dict = [
            {"alert_desc": "node_load1[inst] > 8", "alert_exporter": "first"},
            {"alert_desc": "node_load5[inst] > 8", "alert_exporter": "second"},
        ]
        search.default_policy(root, [], 24)
        self.assertEqual([args["alert_metric"] for _, args in self.tool_calls],
                         ['node_load1{instance="first"}', 'node_load5{instance="second"}'])

    def test_case_window_is_available_independently_of_alerts(self):
        reply = action_text("obtain_start_and_end_time_of_anomaly", {})
        search, root = self.search([reply, FINISH])
        search.default_policy(root, [], 24)
        self.assertIn("Observation: The start time is 0, and the end time is 115.",
                      [m["content"] for m in search.llm.requests[1]])
        self.assertEqual(self.tool_calls, [])

    def test_metric_action_preserves_explicit_names_and_uses_a_fixed_default(self):
        for expert, arguments, metric in (
            ("QueryExpert", {"metric_name": "cpu_usage", "start_time": 99}, "cpu_usage"),
            ("MemoryExpert", {"metric_name": "node_load1"}, "node_load1"),
            ("QueryExpert", {"metric_name": "cpu_iowait"}, "cpu_iowait"),
            ("QueryExpert", {"metric_name": "unavailable_probe"}, "unavailable_probe"),
            ("MemoryExpert", {}, "memory_usage"),
            ("QueryExpert", {}, "cpu_usage"),
        ):
            with self.subTest(expert=expert, arguments=arguments):
                self.tool_calls.clear()
                reply = action_text("whether_is_abnormal_metric", arguments)
                search, root = self.search([reply, FINISH])
                search.name = expert
                search.default_policy(root, [], 24)
                self.assertEqual(self.tool_calls, [("whether_is_abnormal_metric", {
                    "start_time": "0", "end_time": "115", "metric_name": metric,
                    "diag_id": "0", "enable_prometheus": False,
                })])

    def test_exhausted_retries_stop_the_branch_with_no_invalid_child(self):
        search, root = self.search([None, " \t", "Some prose."])
        history = deepcopy(root.messages)
        node, _ = search.start(1, 0.3, 1, 2, 1, 24)
        self.assertIsNone(node)
        self.assertEqual(root.children, [])
        self.assertEqual(root.messages, history)
        self.assertEqual(self.tool_calls, [])
        self.assertEqual(search.now_simulation_count, 1)
        self.assertEqual(len(search.llm.requests), 3)
        self.assertIn("Action step failed after 3 attempts", self.log.getvalue())
        search.make_reflection.assert_not_called()
        search.vote.assert_not_called()

    def test_later_failed_branch_preserves_preceding_result(self):
        tool_reply = action_text("inspect", {"metric": "node_load1"})
        search, root = self.search([tool_reply, FINISH, "", "", ""],
                                   tool_result=("A recorded observation.", ["node_load1"]))
        node, metrics = search.start(2, 0.3, 1, 2, 1, 24)
        self.assertIn("Observation: A recorded observation.", [m["content"] for m in node.messages])
        self.assertTrue(node.is_terminal)
        self.assertEqual(metrics, ["node_load1"])
        self.assertEqual(len(root.children), 1)
        self.assertEqual(len(search.llm.requests), 5)
        search.make_reflection.assert_called_once()
        search.vote.assert_called_once()


if __name__ == "__main__":
    unittest.main()
