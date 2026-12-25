---
name: behavior-lock
description: Prove that a change did not alter what a program does. Records real output (command stdout, exit codes, written files, HTTP responses) before the change, then compares after it and lists every difference down to the field. Use this skill before any refactor, optimization, dependency or framework upgrade, migration, rewrite or cleanup of code whose tests are missing or thin, and whenever the user says "don't break anything", "it should behave the same", "same output", "is this refactor safe", or asks for characterization, golden, snapshot or regression checks. Not for writing a feature's unit tests, for checking that new behaviour is correct, or for visual comparison of screenshots.
license: MIT
compatibility: Works in any agent that reads Agent Skills. The bundled script needs Python 3.8+ (standard library only).
metadata:
  version: "1.0"
---

# Behavior Lock

Record what the program does now, change it, prove that it still does the same.

Existing tests show what somebody thought of testing. A lock shows what the program really does, including the odd cases that users already depend on. It says nothing about whether that behaviour is *right*, so a lock is a safety net for a change and not a replacement for tests.

`SKILL_DIR` below means the folder containing this file. On Windows use `python` or `py` where commands say `python3`.

## 1. Choose what to lock

Lock at the outside edge (a command, an endpoint, an output file), because the inside is what you are about to change.

Pick 5-15 cases that reach the code being changed. Read that code and take one case per branch: a normal input, empty, one item, many, the largest realistic, special characters and non-ASCII, zero, negative, missing or null, duplicates and ties in a sort, and the errors that callers rely on. Ties and nulls are where rewrites most often differ.

**Prove that a case reaches the code**: use coverage, or break the code for a moment and see the check fail. A lock that cannot fail protects nothing.

## 2. Record, before the first edit

```bash
python3 SKILL_DIR/scripts/lock.py record report-normal --cmd "python report.py data.csv" --file out.csv
python3 SKILL_DIR/scripts/lock.py record orders-many --url http://localhost:3000/customers/1/orders
python3 SKILL_DIR/scripts/lock.py record orders-none --url http://localhost:3000/customers/9999/orders
python3 SKILL_DIR/scripts/lock.py record bad-input --cmd "python report.py missing.csv" --expect-error
```

It runs each case twice and refuses to save when the two runs differ. Prefer to remove the cause: a fixed clock, a seed, an `ORDER BY`. Only then use `--ignore '$[*].created_at'` or `--ignore-re`, as narrowly as possible, since every ignored field is a hole. Tell the user what you ignored.

If the code is already changed, record from the old commit in a separate `git worktree`.

**Side effects happen for real, and more than once.** Use a test database or a reset step, never production. For code that writes to a database, lock a query of the rows afterwards. For code that sends email or charges cards, point it at a fake.

## 3. Change, then check

```bash
python3 SKILL_DIR/scripts/lock.py check
```

Run it after every step, not only at the end, so that the step which broke something is known. Run the project's own tests too.

- **Identical**: carry on.
- **CHANGED, not intended**: fix the code. Do not touch the lock, the case or the ignore list to make it pass.
- **CHANGED, intended**: show the user the difference and get their agreement, then `lock.py accept NAME`. "The new output looks better" is still a change that somebody has to agree to.

Found a bug in the old behaviour? Keep it for now, report it, and fix it as a separate change.

## 4. Finish

Locks live in `.behavior-lock/`, and git ignores them because they can contain real data. Offer to turn the two or three most valuable cases into normal tests in the project's own framework, with made-up data. Then delete the folder if the user agrees.

Report in this form:

```markdown
**Same behaviour**: <n> of <n> cases identical after <change>, plus <test suite result>
**Covered**: <cases, one line>
**Not covered**: <what you did not or could not lock: stderr, timing, side effects, inputs>
**Ignored**: <fields, and why>
```

Never write "nothing broke". Write what was compared.

## Without the script

If Python is not available, save each output to a file before the change and use `diff` after it. The rules are the same: record first, twice, and never edit the saved file to match.
