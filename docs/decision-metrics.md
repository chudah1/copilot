# Measuring the decision loop

The private `GET /api/monitoring/activation?days=30` report keeps the original
research funnel and adds `decision_loop`. The unit is an opted-in **browser** first
observed in that window (1–90 days), not an investor, investment or session.

## Rollout

1. Run `alembic upgrade head` on the API before deploying the frontend. The
   migration adds nullable fields to `activations`; it does not backfill any data.
2. Keep `METRICS_TOKEN` private on the API and run a scheduler with
   `ENABLE_SCHEDULER=true` for daily expiry. An empty token disables collection
   and the report. Without the right `X-Metrics-Token` the report is forbidden.
3. Review the updated usage notice and `/privacy#usage`. To offer the choice,
   build with `NEXT_PUBLIC_ACTIVATION_METRICS=true` (default off). Prior permission
   does not cover decisions: a new opt-in creates a fresh random ID. A previous
   decline is respected until expiry. Declining, DNT and GPC stop collection.
4. Read the report from a trusted terminal, with the token in the environment:

   ```sh
   curl -fsS -H "X-Metrics-Token: $METRICS_TOKEN" \
     "https://api.penkeep.io/api/monitoring/activation?days=30" | jq '.decision_loop'
   ```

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
