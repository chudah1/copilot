# Measuring the decision loop

The private `GET /api/monitoring/activation?days=30` report keeps the original
research funnel and adds `decision_loop` and `useful_returns`. The unit is an opted-in **browser** first
observed in that window (1–90 days), not an investor, investment or session.

## Rollout

1. Run `alembic upgrade head` before starting the updated API and worker, then
   deploy the frontend. The four migrations through `20261231_next_check`
   add nullable return counters, the last foreground visit, a failed-check time
   and private next-check notes. None of these is backfilled.
2. Keep `METRICS_TOKEN` private on the API and run [one scheduler](../README.md#operating-the-backend)
   for daily expiry, filing checks and email retries. An empty token disables collection
   and the report. Without the right `X-Metrics-Token` the report is forbidden.
3. Review the updated usage notice and `/privacy#usage`. To offer the choice,
   build with `NEXT_PUBLIC_ACTIVATION_METRICS=true` (default off). Prior permission
   does not cover repeat actions: a new opt-in creates a fresh random ID. A previous
   decline is respected until expiry. Declining, DNT and GPC stop collection.
4. Read the report from a trusted terminal, with the token in the environment:

   ```sh
   curl -fsS -H "X-Metrics-Token: $METRICS_TOKEN" \
     "https://api.penkeep.io/api/monitoring/activation?days=60" | jq '{useful_returns, seven_day_return, decision_loop}'
   ```

## Did they come back to do something?

`useful_returns` only counts browsers that accepted the new notice (`returns-v3`).
Older IDs never join this cohort. The original `seven_day_return` still counts
foreground visits, and `decision_loop` still counts first milestones.

Each browser can start three independent clocks: `after_follow` on the first
new company follow, `after_idea_follow` on the first saved idea that starts
tracking figures, and `after_save` on the first active written reason.
Saving an answer is not following it. Repeats do not restart the clocks.
Each clock has three windows measured from that action:

- `week_1`: 24 through 168 hours, inclusive.
- `week_2`: after seven days through day 14, inclusive of the end.
- `week_4`: after 21 days through day 28, inclusive of the end.

Read `eligible` and `pending` first. A browser is eligible only once the
whole window has passed. A null `rate` means there is no mature cohort.
For week four, use a report range longer than 28 days; the range is based
on first visit, not first follow. Later windows may have smaller cohorts.

| Field | Browsers counted in that window |
| --- | --- |
| `visited` | A foreground visit, visible result or qualifying action. |
| `useful` | At least one comparison with results, verified update review or recorded decision. |
| `passive` | Visited without any of those actions. Reading alone may still be valuable. |
| `rate` | `useful / eligible`, not just a share of returning browsers. |
| `comparison`, `update_reviewed`, `decided` | Visible comparison results, a committed review of unread company or idea figures, or a committed decision as defined below. |
| `seen_update`, `seen_quiet`, `seen_gap` | The browser displayed an update, a quiet result or incomplete coverage. No recorded view is not a quiet result. |

The public endpoint accepts views, never decisions, follows or update reviews.
Views are browser-reported; product actions count only after a successful
write. Reviewing only last-known figures after a failed refresh or a check older than 48 hours does not count
as reviewing an update. A confirmed change to another figure still counts.
Each count is distinct within its clock and window. Actions and visible
states can overlap: don't sum them or infer that a particular update or email
caused a decision. No company, question, message ID or individual visit history
is added. Three fixed-size sets of flags expire with the existing browser record.

## Interpreting the counts

Each browser contributes once per milestone. `all` includes `thesis_driven`,
`hearsay_driven` and `unknown`. The first explicit investing style observed in
onboarding or its saved state is used; the wizard default, writing style and
portfolio never decide someone's group. Unclassified browsers can enter a
group later. Legacy browser records count only in the original funnel.

| Field | What counts |
| --- | --- |
| `activated` | Saved a nonempty active reason, including a draft becoming active. |
| `monitored` | A visible position view fetched a completed or partial live check for an active or review-pending reason. The check must finish after measurement starts. Historical lookbacks, failures and unobserved scheduled runs don't count. |
| `evidence_reviewed` | Dismissed an item as irrelevant or submitted a check-in against verified outstanding evidence. Opening the page is not a review. |
| `decided` | Submitted a check-in or quarterly answer, reaffirmed or invalidated a reason, or returned a pending case to active. A dismissal alone isn't a decision. |
| `followup_closed` | Resolved an actionable check-in or pending case, or completed a quarterly review with the reason active. A rewrite awaiting edits, uncertainty, snooze or automatic outcome check doesn't count. |
| `ordered_loop` | First observed milestones above occurred in order. One check-in can review evidence, decide and close at once. |
| `seven_day_return_after_save` | A foreground visit 24 hours to 7 days after activation. Only browsers with a full week of observation are eligible. A null rate means no mature cohort yet. |

Compare return rates and `ordered_loop / activated` alongside the raw counts
and the unknown share. Use comparable windows and wait at least a week;
an investor may have had no alert to review. The stages are independent unless
marked ordered. An ordered sequence **does not prove** that all actions
concerned one company, or even one person on a shared device. The usage table
has no account, holding, company, evidence or decision identifiers or text.
Changing devices, clearing storage, opting out or a failed background write
can break a sequence. All records expire 90 days after first observation.
