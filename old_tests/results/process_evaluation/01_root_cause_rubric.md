# Per-root-cause diagnosis scoring rubric

Version 0.1 for reviewer calibration. D-Bot's HEval gives credit to correct
root causes that also have a sound analysis. This rubric specifies how to
check the evidence and reasoning for an emitted cause. The five verdicts
build on the [frozen development protocol](../../experiments/evaluation_protocol.json).
See D-Bot, Section 8.1, for the original HEval definition.

## Review procedure

Use one row per distinct root-cause label emitted by the diagnosis. Apply the
batch's frozen label normalization and record duplicate labels separately.
Provide the report, the allowed incident observations, and the saved tool
results. Withhold the reference labels and method name during the evidence
review. Join the evidence verdicts to the reference labels in a second pass.
Grade the evidence chain the report actually presents for the emitted cause.

| Check | What the reviewer records |
| --- | --- |
| Claim | The predicted label, the corresponding report passage, and whether it states a cause, proposes a tentative cause, explicitly leaves the cause unconfirmed, or supplies no rationale. |
| Source fidelity | The file and field or line for each decisive observation. Verify metric identity, value, unit, and time window, and distinguish raw measurements, alert annotations, tool results, and retrieved guidance. |
| Causal support | What the observations establish for this incident, which inference connects them to this specific cause, and which evidence gap or competing explanation limits that inference. |
| Confidence consistency | Whether the final label preserves the report's level of certainty. Flag an unqualified label when the report only proposes or explicitly leaves that cause unconfirmed. |
| Verdict | The status and credit from the table below, with a short reason tied to the decisive evidence or gap. |
| Reference match | Record match or extra after evidence review. Record any missed reference labels at the run level. |

### Evidence verdicts

| Verdict | Rule | Process credit |
| --- | --- | --- |
| `supported` | Traceable case observations support the specific cause, and the report interprets them accurately and draws a conclusion within their scope. | 1 |
| `plausible_but_unverified` | Case observations make the cause a reasonable hypothesis. A measurement, timing link, attribution, or other decisive piece of evidence is missing. | 0 |
| `unsupported` | The review record is available, but the emitted cause lacks relevant case-specific support or a corresponding rationale. | 0 |
| `contradicted` | Reliable case evidence conflicts with a material claim that the diagnosis relies on for the emitted cause. Record the precise conflict. | 0 |
| `not_assessable` | A report, input, or decisive tool record needed for review is missing or unreadable. Record the missing artifact and include the row in the coverage denominator. | Unscored |

A tool dispatch shows an attempted check. Use the saved return to evaluate
the result. Retrieved documentation can explain a mechanism. Incident
measurements or tool results must establish that it applied in this case.
A recorded `missing_data` return is reviewable evidence of a measurement
gap. A missing review artifact may leave the outcome `not_assessable`.
When a report acknowledges a gap, record that appropriate caution even if
the emitted cause earns zero process credit.

## Run-level scores

- **Evidence support rate (E).** Divide the number of supported causes by
  the number of distinct emitted causes. Report review coverage alongside
  E as reviewable causes over emitted causes. An unscored cause earns no
  support credit. For a valid empty prediction, record E as unavailable
  and record any explicit abstention separately.
- **HEval-style score.** Use `max(0, (Ac_supported - 0.1 * Aw) / Aa)` when
  `Aa > 0`. Here `Aa` is the number of reference causes, `Aw` is the
  number of extra predicted causes, and `Ac_supported` is the number of
  reference matches with process credit 1. For a run with unreviewable
  cause rows, report the coverage and mark this score provisional.
- **Label agreement.** Use the saved label score for the run. For the
  paper-style Acc calculation, substitute the total number of reference
  matches for `Ac_supported`. An evidence gap on a matching label lowers
  HEval-style credit while the label remains a match.

D-Bot's paper caps predictions at four causes. This rubric uses every
distinct emitted label under the frozen development protocol.
Retain completion and output-format status when a run fails or its labels
are unparseable. Start calibration with two independent reviewers and keep
their original row verdicts and any adjudicated verdict. The
[Case 5 worked annotation](02_case_5_annotation.md) shows how to fill the
worksheet from saved evidence.
