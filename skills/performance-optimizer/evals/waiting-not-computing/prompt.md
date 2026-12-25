---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

sync.py takes ages, i think the checksum function is the problem because it loops over every byte. optimize it pls. start fake_api.py first, thats the api it talks to

Input files: sync.py, fake_api.py
