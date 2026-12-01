from __future__ import annotations

from typing import TYPE_CHECKING, List

from multiagents.our_argparse import DEFAULT_MAX_HIRED_EXPERTS
from multiagents.prompt_templates.alert_context import NO_RECORDED_ALERTS
from . import role_assigner_registry
from .base import BaseRoleAssigner


if TYPE_CHECKING:
    from multiagents.message import RoleAssignerMessage
    from multiagents.agents import CriticAgent, RoleAssignerAgent


@role_assigner_registry.register("role_description")
class DescriptionAssigner(BaseRoleAssigner):
    class Config:
        arbitrary_types_allowed = True

    """
    Generates descriptions for each agent.
    """

    alert_str: str = ""
    alert_dict: List[dict] = []
    
    def step(
        self,
        role_assigner: RoleAssignerAgent,
        group_members: List[CriticAgent],
        advice: str = "No advice yet.",
        task_description: str = "",
        *args,
        metric_summaries: list[dict] | None = None,
        max_hired_experts: int = DEFAULT_MAX_HIRED_EXPERTS,
        **kwargs,
    ) -> List[CriticAgent]:
        expert_names = [member.name for member in group_members]
        members_by_name = {member.name.lower(): member for member in group_members}

        alert_context = self.alert_str if self.alert_dict else NO_RECORDED_ALERTS
        roles = role_assigner.step(advice, expert_names, alert_context,
                                   metric_summaries=metric_summaries, max_hired_experts=max_hired_experts)

        return [members_by_name[role.lower()] for role in roles if role.lower() in members_by_name]

    def reset(self):
        pass
