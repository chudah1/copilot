# penKeep

penKeep records why an investor owns a position, checks new evidence against that written case, and preserves the decisions made afterwards.

## Language

**Written case**:
The investor's recorded reason for owning a position and the evidence that would change their mind.
_Avoid_: AI thesis, generated thesis

**Decision state**:
The current relationship between a position's written case and relevant evidence: Calm, Changed, Needs a decision, or Needs a written case.
_Avoid_: Health score, pulse score, thesis quality

**Case quality**:
How specific, monitorable, and current a written case is, independent of whether new evidence has changed it.
_Avoid_: Decision state, stock quality

**Review overdue**:
A case-quality condition indicating that the written case has not been revisited within its review policy.
_Avoid_: Changed, broken

**Reported figure**:
A value tied to a source quote, its unit and its reporting period. In a table, the row and column headings are part of that evidence.

**Semantic extraction**

For a numerical exit described in prose, a reader identifies the written test, reporting period, population, source figures, exclusions and operations. It does not supply a calculated value or decide whether to alert.
_Avoid_: Model estimate, derived result

**Calculation receipt**:
The source quotes, figures, arithmetic and written limit behind a verified numerical breach.
_Avoid_: Model estimate, confidence score

**Calculation contract**:
The written limit, permitted factors and source figures for one calculation. Readers can describe how the figures fit together, but cannot supply their own numbers or choose the limit.
_Avoid_: Predicted outcome, investment recommendation

## Relationships

- A position has at most one active **Written case**.
- A **Written case** has one **Decision state** and one **Case quality**.
- New relevant evidence may move the **Decision state** from Calm to Changed or Needs a decision.
- A **Calculation receipt** ties each **Reported figure** to a **Written case**. If an unfamiliar calculation cannot be independently reproduced, the evidence can still be reviewed without claiming the limit was crossed.
- A **Calculation contract** can produce a **Calculation receipt** only when both readings agree on the sources and arithmetic and the calculated result crosses the written limit.
- When **Semantic extraction** is needed, a second reader independently reconstructs the test from the original case and report. The calculator verifies both readings against the same source values. A failed or disputed proof stays a warning, without a claimed result.
- **Review overdue** affects **Case quality** but does not imply that evidence changed.

## Example dialogue

> **Dev:** "This case is overdue. Should its Decision state become Changed?"
> **Domain expert:** "No. Keep the Decision state Calm unless evidence changed; show Review overdue as Case quality."

## Flagged ambiguities

- "Thesis health" previously mixed evidence state with writing quality. These are now **Decision state** and **Case quality** respectively.
