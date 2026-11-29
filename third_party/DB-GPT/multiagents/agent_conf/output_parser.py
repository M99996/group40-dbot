from __future__ import annotations

import re
from typing import Union
import json

# from langchain.schema import AgentAction, AgentFinish
from multiagents.utils.utils import AgentAction, AgentFinish
from multiagents.custom_parser import OutputParserError, output_parser_registry
from multiagents.custom_parser import OutputParser
from multiagents.response_formalize_scripts.combine_similar_answer import combine_similar_answers


@output_parser_registry.register("agent_conf")
class DBDiag(OutputParser):
    def parse(self, output) -> Union[AgentAction, AgentFinish, None]:
        if isinstance(output, str):
            text = output
        elif isinstance(output, dict):
            text = output.get("content")
        else:
            raise OutputParserError("llm output is not str or dict")
        if not isinstance(text, str) or not text.strip():
            return None

        # Accept a single fenced reply, while leaving actions quoted in prose unparsed.
        cleaned_output = text.strip().replace("\r\n", "\n")
        wrapped = re.fullmatch(
            r"```(?:text|plaintext|markdown)?[ \t]*\n(.*?)\n```",
            cleaned_output, flags=re.IGNORECASE | re.DOTALL,
        )
        if wrapped:
            cleaned_output = wrapped[1].strip()
        cleaned_output = re.sub(r"\n+", "\n", cleaned_output)
        parts = re.split(r"\n|\\n", cleaned_output, maxsplit=2)
        if len(parts) != 3:
            return None
        thought, action_line, input_line = (part.strip() for part in parts)
        if not (thought.lower().startswith("thought:") and action_line.lower().startswith("action:")
                and input_line.lower().startswith("action input:")):
            return None
        action = action_line.split(":", 1)[1].strip()
        action_input = input_line.split(":", 1)[1].strip()
        if not action:
            return None

        if action.lower() == "speak":
            if action_input.startswith("(") and action_input.endswith(")"):
                action_input = action_input[1:-1]
            try:
                action_input = json.loads(action_input)
            except json.JSONDecodeError:
                # Preserve support for legacy Speak payloads with escaped delimiters.
                try:
                    action_input = json.loads(action_input.replace(r'\"', '"'))
                except json.JSONDecodeError:
                    return None
            if not isinstance(action_input, dict):
                return None

            action_json = {"diagnose": "", "solution": [], "knowledge": ""}
            for key, value in action_input.items():
                if any(field in key for field in action_json):
                    if not isinstance(value, str) and not (
                        isinstance(value, list) and all(isinstance(item, str) for item in value)
                    ):
                        return None

            for key in action_input:
                if "diagnose" in key:
                    if type(action_input[key]) == list and action_input[key] != []:
                        action_input[key] = combine_similar_answers(action_input[key], output_format='list')
                    elif type(action_input[key]) == str and action_input[key] != "":
                        action_input[key] = combine_similar_answers(action_input[key])

                    action_json["diagnose"] = action_input[key]
                elif "solution" in key: # list
                    if type(action_input[key]) == list and action_input[key] != []:
                        action_input[key] = combine_similar_answers(action_input[key], output_format='list')
                    elif type(action_input[key]) == str and action_input[key] != "":
                        action_input[key] = combine_similar_answers(action_input[key])
                    potential_solutions = action_input[key]

                    if isinstance(potential_solutions, str):
                        potential_solutions = potential_solutions.strip()
                        potential_solutions = re.sub(r"\n+", "\n", potential_solutions)
                        potential_solutions = potential_solutions.split("\n")

                    action_json["solution"] = potential_solutions
                elif "knowledge" in key:
                    if type(action_input[key]) == list and action_input[key] != []:
                        action_input[key] = combine_similar_answers(action_input[key], output_format='list')
                    elif type(action_input[key]) == str and action_input[key] != "":
                        action_input[key] = combine_similar_answers(action_input[key])

                    action_json["knowledge"] = action_input[key]

            return AgentFinish({"output": action_json}, text)
        
        elif action == "CallOn":
            return AgentFinish({"output": "[CallOn] " + action_input}, text)
        elif action == "RaiseHand":
            return AgentFinish({"output": "[RaiseHand] " + action_input}, text)
        elif action == "Listen":
            return AgentFinish({"output": ""}, text)
        try:
            arguments = json.loads(action_input)
        except json.JSONDecodeError:
            return None
        if not isinstance(arguments, dict):
            return None
        return AgentAction(action.lower(), action_input, text)
