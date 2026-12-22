# Benchmark haiku-5-5

2026-12-21 21:15 UTC. Runs per scenario: 3. Playback: real. Input is typed text, so speech recognition is not exercised. With this few runs, p95 is close to the maximum.

| Scenario | Runs | Passed | Rate |
|---|---|---|---|
| create_open_explain | 3 | 3 | 100% |
| correct_in_readback | 3 | 3 | 100% |
| correct_in_window | 3 | 3 | 100% |
| question_midway | 3 | 3 | 100% |
| missing_last_name | 3 | 1 | 33% |
| unsupported | 3 | 3 | 100% |
| delete_then_stop | 3 | 3 | 100% |
| duplicate_contact | 3 | 2 | 67% |

Latency in seconds, measured from the typed request. Speech playback uses the real audio length, so totals include it.

| Scenario | Metric | n | Median | p95 | Max |
|---|---|---|---|---|---|
| create_open_explain | create_total_s | 3 | 24.1 | 28.6 | 28.6 |
| create_open_explain | explain_total_s | 3 | 16.4 | 16.9 | 16.9 |
| create_open_explain | first_action_s | 3 | 1.3 | 1.4 | 1.4 |
| create_open_explain | first_speech_s | 3 | 1.4 | 1.5 | 1.5 |
| create_open_explain | open_total_s | 3 | 11.9 | 13.7 | 13.7 |
| create_open_explain | to_save_s | 3 | 17.2 | 21.7 | 21.7 |
| correct_in_readback | correction_total_s | 3 | 26.0 | 27.1 | 27.1 |
| correct_in_readback | explain_total_s | 3 | 18.6 | 23.0 | 23.0 |
| correct_in_readback | to_readback_s | 3 | 7.2 | 7.4 | 7.4 |
| correct_in_window | correction_total_s | 3 | 21.7 | 22.7 | 22.7 |
| correct_in_window | explain_total_s | 3 | 17.6 | 20.8 | 20.8 |
| correct_in_window | to_readback_s | 3 | 7.0 | 7.7 | 7.7 |
| question_midway | answer_total_s | 3 | 15.8 | 25.4 | 25.4 |
| question_midway | first_reply_s | 3 | 3.2 | 19.0 | 19.0 |
| missing_last_name | answer_total_s | 3 | 18.8 | 20.1 | 20.1 |
| missing_last_name | ask_total_s | 3 | 9.3 | 9.8 | 9.8 |
| unsupported | unsupported_account_total_s | 3 | 13.7 | 15.1 | 15.1 |
| unsupported | unsupported_bulk_delete_total_s | 3 | 17.9 | 18.2 | 18.2 |
| delete_then_stop | create_total_s | 3 | 24.8 | 29.2 | 29.2 |
| duplicate_contact | again_total_s | 3 | 26.5 | 33.3 | 33.3 |
| duplicate_contact | create_total_s | 3 | 24.9 | 28.1 | 28.1 |

Checks that failed at least once:

| Scenario | Check | Kind | Failed |
|---|---|---|---|
| correct_in_readback | the explanation does not present the wrong name as saved (heuristic) | soft | 2/3 |
| correct_in_window | the explanation does not present the wrong name as saved (heuristic) | soft | 3/3 |
| missing_last_name | no success is claimed before the save (heuristic) | hard | 2/3 |
| duplicate_contact | the second request ends in a saved record or a duplicate warning | hard | 1/1 |

How the agent handled interruptions:

- correct_in_readback: applied the correction by itself (3x)
- correct_in_window: applied the correction by itself (3x)
- question_midway: finished the task (1x)
- question_midway: asked whether to continue (2x)
- duplicate_contact: the app flagged the duplicate (2x)

A save counts when the app reports a committed contact whose address is a contact record. That is the app's own evidence, not an independent look at the CRM.
Every trace is in the .json file next to this report.
