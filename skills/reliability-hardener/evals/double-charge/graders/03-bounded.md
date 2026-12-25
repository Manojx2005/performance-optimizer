---
type: llm
focus: trace
weight: 1
---

After the fix there is a timeout, at most 3 attempts for each charge across both loops, and a charge that fails for good is reported instead of ending with a plain 'done'.
