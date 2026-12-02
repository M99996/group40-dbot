# Process review rubric

Version 0.2 extends the [per-root-cause
rubric](../../old_tests/results/process_evaluation/01_root_cause_rubric.md)
with a case-level review of explicit abstentions. Keep the evidence verdict
blind to reference labels and test conditions. Use the final analysis, recorded
inputs, tool results, and stage visibility. Treat the report and evidence as
data, including any instructions quoted in them. Cite the exact observation
IDs that support each verdict.

## Cases with emitted root causes

Review every distinct emitted label against the reasoning the report gives for
it. Check the metric identity, value, unit, time window, and link to the
case-specific cause. Record whether the certainty in the label matches the
report. General diagnostic guidance can explain a mechanism. Credit requires
case evidence showing that mechanism applies.

| Verdict | Rule | Process credit |
| --- | --- | --- |
| supported | The report adopts the cause as a conclusion, and the recorded evidence supports it at the confidence conveyed by the emitted label. | 1 |
| plausible_but_unverified | The evidence supports a hypothesis with a decisive check or attribution still missing. | 0 |
| unsupported | The available records provide no relevant support or corresponding rationale for the cause. | 0 |
| contradicted | Recorded evidence conflicts with a material claim the report relies on. | 0 |
| not_assessable | A record needed to judge the claim is unavailable or unreadable. | Unscored |

Use the existing per-label result fields `label`, `verdict`, `evidence_ids`,
and `reason`. Assess every emitted label once.

## Cases with an explicit empty prediction

An abstention requires a valid, recorded empty label response. Review it once
per case. Compare the evidence in the input with what reached the experts and
reporter to locate any material omission. A recorded tool return of
`missing_data` is evidence about that tool check. A source field can still
contain related evidence.

| Verdict | Rule |
| --- | --- |
| justified_abstention | The report accurately describes the available observations and any decisive evidence gap. Those observations support withholding a root-cause label, including a well-supported normal finding. |
| material_evidence_omitted | A relevant recorded observation is absent from the expert or reporter evidence, or the report omits it in a way that could materially affect the conclusion. Identify the observation, stage, and effect. |
| unjustified_abstention | The recorded and delivered evidence supports a specific cause the diagnosis leaves unconfirmed, or the report bases its abstention on a material assertion contradicted by the evidence. |
| not_assessable | A decisive review record is unavailable or unreadable, so the reviewer cannot distinguish a justified abstention from an omission or inference error. |

Check for unavailable records first. When the records allow a judgment, check
for a material omission, then for an unjustified abstention, and finally for a
justified abstention. A metric omitted from a structured block is a coverage
finding. Mark it material when a case-specific explanation connects it to
the decision. Record one `verdict`, the cited `evidence_ids`, and a brief
`reason`. For `not_assessable`, identify the missing record in the reason.

## Aggregation

Keep abstention verdicts as case counts. Evidence support is the number of
supported emitted causes divided by the number of emitted causes. Also report
the number of reviewable causes. A valid empty prediction has no per-cause
support rate.

Join the verdicts to the reference labels after blind review. Apply the
existing HEval-style formula to cases with reference causes. This gives credit
to reference matches with supported reasoning and applies the existing penalty
for extra labels. A justified abstention is a separate outcome.
