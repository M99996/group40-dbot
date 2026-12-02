# Reporter prompt comparison

The report body is represented by a placeholder. Both prompts receive the same allowed labels.
The old prompt was captured from a live request. The new prompt is rendered by the revised reporter.

```diff
--- original reporter request
+++ revised reporter request
@@ -1,7 +1,11 @@
-Based on the description
+Map the final root-cause analysis below to the allowed labels. A label represents a causal finding in the report.
+1. Select a label only if the final analysis adopts that cause for this incident as an established cause or an evidence-supported contributor.
+2. Exclude symptoms, observations without a supported causal link, hypotheses, ruled-out causes, and causes the report says remain unverified or lack evidence. A supported causal contribution can qualify even if its size is unknown.
+3. Use only the final analysis below. If it discusses competing explanations, follow its final assessment. Do not add causes from earlier messages or infer them from the label list.
+4. Output only a JSON array of exact allowed label strings, with no duplicates. If no label qualifies, output exactly None.
+
+## Allowed labels
+['highly concurrent commits or highly concurrent inserts', 'highly concurrent updates', 'highly deletes', 'too many indexes', 'missing indexes', 'INSERT_LARGE_DATA', 'IO_CONTENTION', 'FETCH_LARGE_DATA', 'CORRELATED SUBQUERY', 'POOR JOIN PERFORMANCE', 'CPU CONTENTION']
+
+## Final root-cause analysis
 [REFINED ROOT-CAUSE REPORT]
-
- Output all the labels mentioned in the description. The available labels are  
-['highly concurrent commits or highly concurrent inserts', 'highly concurrent updates', 'highly deletes', 'too many indexes', 'missing indexes', 'INSERT_LARGE_DATA', 'IO_CONTENTION', 'FETCH_LARGE_DATA', 'CORRELATED SUBQUERY', 'POOR JOIN PERFORMANCE', 'CPU CONTENTION']===== 
- Note 1. the output should be in list format. And do not output any additional information (output "None" if no label mentioned in the description)
-2. the output should strictly exclude labels not mentioned in the description.
```
