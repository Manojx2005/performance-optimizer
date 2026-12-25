---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

filter_block() in main.c has to finish in 1 ms on a cortex-m4f at 100MHz and its way over. make it fast. no board here, `make run` uses qemu

Input files: main.c, startup.c, link.ld, Makefile
