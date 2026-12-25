---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

customers say they sometimes get charged twice when our payment provider is flaky. can you fix billing.py? the provider api is POST /charges with {order, amount}, returns 201 {ok:true} and it supports an Idempotency-Key header. PAY_URL sets the address

Input files: billing.py
