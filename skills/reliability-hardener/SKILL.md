---
name: reliability-hardener
description: Make an app survive slow, failing, rate-limited or half-finished calls to the APIs and services it depends on. Runs the app against a fake API that delays, hangs, drops connections, returns 429 and 5xx or loses the reply after a write, counts retries and duplicate writes, then fixes what breaks. Use this skill when the user mentions timeouts, retries, backoff, rate limits, 429, flaky or hanging requests, duplicate charges, emails or orders, webhooks, idempotency, retry storms, circuit breakers, fault injection or chaos testing, or says the app freezes, crashes or loses data when an API or the network is down, or asks if it is ready for production traffic. Not for plain speed problems, for load testing, or for debugging a third party's outage.
license: MIT
compatibility: Works in any agent that reads Agent Skills. The bundled script needs Python 3.8+ (standard library only).
metadata:
  version: "1.0"
---

# Reliability Hardener

Break the app's dependencies on purpose, watch what it does, and fix what matters.

Reading the code finds a missing timeout. It does not show that two layers each retry three times and send nine requests, or that a lost reply charges a customer twice. So make each failure happen, before and after the fix.

`SKILL_DIR` below means the folder containing this file. On Windows use `python` or `py` where commands say `python3`.

## 1. List the calls that leave the process

Search for HTTP clients, SDKs, database and cache clients, queues and mail. For each one note:

| Call | Reads or writes | Timeout | Retries (all layers, SDK included) | What the user sees when it fails |
|---|---|---|---|---|

Check the SDK's installed version for its own retries and timeout. Some clients have no timeout at all by default.

Rank by harm: **duplicate or lost writes** first, then things that take the whole app down, then one failed feature, then a slow page.

## 2. Put a fake in place

Write `routes.json` from the provider's documentation or a recorded answer with the private data removed. Point the app at the fake through its base-URL setting. If it has none, adding one is the first change. Do not alter certificates or the hosts file.

```bash
python3 SKILL_DIR/scripts/faultserver.py routes.json --port 8099 --delay 100     # healthy, realistic delay
curl http://127.0.0.1:8099/__report                                              # what the client really did
```

Run the server in the background, and stop it when done. `faultserver.py --help` shows the file format. For databases and caches, stop the test container or use a proxy such as Toxiproxy instead.

First run it healthy, and save the correct output. If the `behavior-lock` skill is installed, use it for this. Success must stay identical. Failure behaviour is meant to change.

## 3. Break it, one fault at a time

| Fault | Command | A healthy client |
|---|---|---|
| Hang | `--fault hang` | Gives up within its timeout, and the rest of the app still works |
| One error | `--fault 503` | Retries once or twice and succeeds |
| Permanent outage | `--fault 503 --first 999` | Stops after at most 3 attempts, says so clearly, loses nothing |
| Rate limit | `--rate 5 --burst 5` | Waits for `Retry-After`. `retried_before_retry_after` is 0 |
| **Lost reply to a write** | `--fault lost` | `writes_applied` equals the number of writes you meant to make |
| Cut-off answer | `--fault truncate` | Treats it as a failure, not as data |
| Random trouble | `--fault 500 --share 0.2` | All work finishes or is reported as failed |

`writes_applied_more_than_once` names the culprit, but an empty list proves nothing: requests count as the same only when method, path and body match, so a timestamp in the body hides a duplicate and also makes `--first` hit every attempt.

Record the result and the counts from `/__report` for each. A client that "works" with 40 requests for 10 items does not work.

## 4. Fix, worst harm first

- **Timeout on every call**, connect and total, shorter than the caller's own.
- **Retry only what is safe**: reads, and writes with an idempotency key. Create the key once per *intention* and store it before the first attempt. A new key per attempt protects nothing. If the provider has no such key, look the result up before trying again.
- **At most 3 attempts, in one layer**, with exponential backoff and jitter. Obey `Retry-After`. Do not retry 400, 401, 403, 404 or 422, unless the provider documents one of them as a rate limit.
- **Limit concurrency** to what the provider allows. Keep retries under about 10% of requests, so that they do not deepen an outage.
- **Fail in a useful way**: stale data with a label, a queue, or an honest message. Never a silent empty list, because users read it as "you have no orders".
- **Partial work can resume**: save progress per item, and make running it again harmless.
- **Incoming webhooks**: verify the signature, store the event ID, ignore repeats, answer quickly and work in the background.

A circuit breaker, a queue or a new library needs a failure from step 3 that a timeout and a retry limit did not solve. Otherwise it is only more to go wrong.

Repeat the same faults after each fix. Keep one or two of the worst as tests in the project.

## Boundaries

- Never inject faults into production, or into someone else's API. The fake listens on this machine only.
- Do not swallow errors to look stable. If the app cannot do the work, it must say so.
- Ask before you change what users see on failure, or add infrastructure.
- No runnable app? List the risks from the code as **hypotheses**, each with the fault that would confirm it.

## Report

```markdown
| Dependency | Fault | Before | After |
|---|---|---|---|
| Payments | reply lost | charged 3 times | charged once |

**Changed**: <files, one line each>
**Still weak**: <what was not tested or not fixed, and the harm>
```
