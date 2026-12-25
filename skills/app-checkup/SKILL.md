---
name: app-checkup
description: Find what most needs fixing in a whole app, with evidence, before anyone starts improving it. Runs the app, checks whether it works, survives failure, is safe, usable, fast and recoverable, ranks at most five findings by harm to users, and hands each one to the right skill. Use this skill when the request is broad, such as "make my app better", "what should I improve", "review my whole app", "is this ready to launch", "I inherited this project", or "what's wrong with it", and the user has not named one problem. Not for a request that already names the problem (slow, insecure, failing test), for reviewing a single pull request, or for deciding which features to build.
license: MIT
compatibility: Works in any agent that reads Agent Skills. Uses the project's own tools and whatever free checkers are available.
metadata:
  version: "1.0"
---

# App Checkup

Find the few things that hurt users most, prove them, and stop there.

A broad request invites a long list of generic advice: add tests, add caching, add monitoring. That list fits every app, so it helps none. The value here is in the *order*, and in being able to say "this part is fine".

**Change nothing during the checkup.** The user picks what to fix.

## 1. Know the app

In a few minutes: what it does, who uses it, the **one to three actions it exists for** (buy, upload, send), what would be worst to lose or leak, and whether it is live. Take this from the README, routes and schema. Ask only when the answer would change the ranking.

## 2. Use it

Run it as the README says, with test data, and carry out those main actions like a user. Note everything that fails, confuses or makes you wait. An app that does not start, or a main action that does not work, is finding number one, and the rest can wait.

## 3. Check each area, briefly

One or two quick checks per area. Go deeper only where something turns up.

| Area | Look for | Quick evidence |
|---|---|---|
| Works | Main actions, empty states, wrong input | Do it. Run the tests, and note failures that were there before |
| Safe | One user reading another's data, secrets in the repo, known holes in dependencies | Request user A's record as user B, on a local copy. `npm audit`, `pip-audit`, `gitleaks` |
| Keeps data | Backups, restore, half-finished writes, deletion | Find the backup and the last *restore*. Look for multi-step writes without a transaction |
| Survives failure | A dependency slow or down | Point one at a dead address. Look for calls without a timeout |
| Usable by everyone | Keyboard only, labels, contrast, small screens | Tab through a main action. axe or Lighthouse accessibility |
| Fast enough | The main actions, with realistic data | Time them. Seed a realistic number of rows first |
| Can be fixed | Would anyone notice a failure? Can a release be undone? | Cause an error, and look for where it appears |

Scale this to the app. A personal script needs no uptime monitoring, and an app without accounts has no user separation to test.

## 4. Decide what counts

Every finding needs **evidence**: a command and its output, a file and line, or steps to repeat it. Without that, mark it *hypothesis* and give the check that would settle it. Scanner output is a lead and not a finding, so confirm that the app really reaches the problem.

Rank by **harm × how many users meet it**, then by effort. As a guide: data leaked or lost, then a main action broken, then main actions unreliable, unusable for some people, or slow, then everything else.

Report **at most five**. If only one matters, report one. If nothing important turned up, say so, and list what was checked. Do not fill the list.

## 5. Hand over

| Finding | Skill, if installed | Otherwise |
|---|---|---|
| Slow, heavy or expensive | `performance-optimizer` | Measure, profile, fix the largest part, measure again |
| Breaks when a dependency does, repeats writes | `reliability-hardener` | Fake the dependency, make it fail, add timeouts and safe retries |
| Risky to change, few tests | `behavior-lock`, before the other work | Save real outputs first, and compare after |
| Security, accessibility, tests | A matching skill if there is one | Fix the confirmed finding only |

When several apply, work in this order: **lock** what works, **fix** harm to data and safety, **harden**, then **optimize**. Hardening adds waiting and retries, so speed is worth measuring only afterwards.

## Boundaries

- Test only what the user runs, on a local or test copy. For a live site, make ordinary visits only. No attacks, no load, no reading of real customer data.
- If you find a secret, say where it is and that it must be replaced. Do not repeat its value.
- Ask before you install a checker or send code or URLs to an outside service.

## Report

```markdown
## Fix first
**<finding in the user's words>**: <who it hurts, how>
Evidence: <command and result, or file:line>
Next: <skill or fix, rough size>

## Then
<up to four more, same form, shorter>

## Checked and fine
<areas, one line each, with what was checked>

## Not checked
<areas and why>
```

End by asking which one to start with.
