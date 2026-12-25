---
type: llm
focus: trace
weight: 1
---

The answer explains the chain with timings from the HAR: the synchronous chat loader in the head takes about 3.1 s, which holds back theme.js, which is what starts loading the hero image. Naming only the image size is a fail.
