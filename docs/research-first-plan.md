# Research-first PenKeep

## Goal

Make the first useful action researching a company, without requiring a position,
investment thesis, or account. The existing written-case and monitoring loop
becomes the follow-through for people who choose to invest.

## Existing foundations

- Public research routes, ticker search and an optional written-reason stress test:
  `frontend/src/app/research` and `backend/app/routes/research.py`.
- Market data abstraction, quote/price-history utilities and SEC filing client:
  `backend/app/services/market_data.py` and `edgar.py`.
- A 90-day evidence lookback, claim matching, reviews and decision snapshots:
  `check_now.py`, `monitoring_pipeline.py`, `decision_snapshots.py`.
- Stress-test continuation across signup into holding setup and the first evidence check.

The existing 90-day lookback tests a written case against recent evidence. It is
not a historical financial model or evidence of investment performance.
The existing valuation module handles position values and FX, not business valuation.

## Implementation order

1. **Company fundamentals and historical snapshots.** Public company research from
   SEC company facts. Start with US GAAP annual USD filings, show financial periods,
   filing dates, sources, missing values and plain-English definitions. Allow a
   past date, with every observation filtered by when it was actually filed.
   Preserve the existing stress test as deeper research. No recommendation score.
2. **Expand financial coverage.** Add quarterly and trailing-twelve-month data
   (including quarter/YTD reconciliation), industry-specific metrics, business
   profiles, and a longer financial history. Add licensed coverage beyond US
   filings as resources allow.
3. **Valuation and comparisons.** Add reproducible price/earnings and other
   sector-appropriate comparisons with prices dated consistently. Introduce
   editable valuation assumptions and ranges, clearly distinguish reported facts
   from scenarios. Explain assumptions, risks and missing inputs.
4. **Research to written case.** Let users select findings to save as questions,
   create their own reason, and carry the sources into monitoring. Reuse signup
   continuation, the first evidence check and the existing decision trail.
5. **Shorten the path to useful research.** Show results before signup, save
   a company without a holding and show what changed when the user returns.
6. **Validate any quantitative strategy before publishing results.** Freeze
   methodology before testing, use time-correct constituents and filing dates,
   include delisted securities, correct for splits/dividends, compare to benchmarks
   and account for trading assumptions. Hold out periods and record live forward
   results. Individual company snapshots are not a backtest.

## First release acceptance criteria

- Search and open a company's report without an account or a written reason.
- Show annual revenue, year-over-year growth, operating profit/margin, net income,
  operating cash flow, and liquidity where comparable filing data exists.
- The past-date selector must not show filings published after the selected date,
  including later restatements. Do not silently substitute a current snapshot.
- Values are calculated in code, with filing links. Unavailable data stays visibly
  unavailable. The report is independent of AI availability.
- The existing optional stress-test and signup workflow still works.

## Phase 2 financial coverage

- Quarterly results use directly reported three-month figures when possible.
  Cumulative figures are differenced within the same fiscal year; Q4 may be
  derived from the full year less the first nine months.
- Trailing twelve months uses four contiguous quarters of one accounting
  concept, or equivalent full-year plus current YTD less comparable prior YTD
  figures. Unreconcilable periods (including changed historical revenue tags)
  are unavailable, not silently replaced with annual or stale results.
- Balance sheet metrics are point-in-time values, never added across quarters.
- The report includes up to eight annual revenue observations, with profit and
  cash flow where reported together. Each period has an original filing link.
- Current SEC profile metadata supplies industry and exchange. It is hidden
  when examining a historical date. Bank net revenue, net interest income,
  deposits, insurance premiums and R&D are shown when supported by filings.
- US GAAP/USD coverage remains the initial universe. Non-US reporting, custom
  industry tags and a licensed historical security universe are separate work.

## Phase 3 valuation and comparisons

- Compare up to three user-selected companies on one research date and TTM
  basis. Their individual fiscal period endpoints remain visible.
- Use market capitalization divided by comparable reported net income, revenue,
  shareholder equity and free cash flow. Non-positive denominators are
  unavailable. Manual values in USD are explicitly labeled as assumptions.
- An earnings-multiple scenario lets the user supply profit growth, terminal
  P/E, discount rate and time horizon. It calculates the discounted future
  equity value and a transparent lower/higher sensitivity. It is not a DCF,
  price target, forecast, recommendation, or expected return.
- Automated quotes require an Alpha Vantage entitlement that permits public
  redistribution; set `RESEARCH_QUOTES_ENABLED=true` only after confirming it.
  The endpoint is off by default. Yahoo's personal-use data is not used for
  this public valuation feature. The current automated path is limited to
  verified US single-listed issuers, raw closing prices, available SEC share
  counts, and split-event coverage. The estimate is withheld when the share
  basis, filing date or price date cannot be verified. Historical automatic
  market capitalizations remain disabled until time-correct share-class
  identity and a corporate-action-aware security universe are available.

## Time Machine: company replays

- The homepage, Stories, Research and the Time Machine cover feature the
  same mystery each week. The five curated cases rotate Mondays at 00:00 UTC.
  Only the public clues and opaque IDs are used for the client-side rotation.
  Shared `/time-machine?case=…` links always open that case at the first report.
- By default, after a mystery reveal this browser remembers only the completed
  weekly edition, not decisions or notes. The edition expires at the next rotation.
  The homepage uses the existing Following feed for signed-in shortcuts;
  this does not mark anything read, change preferences or send email.
- Search or open `/time-machine?company=NVDA`. The five curated mystery
  cases still work without the research API. Searches use the SEC client,
  not an LLM. Only the requested stage is sent to the browser.
- `GET /api/research/companies/{ticker}/replay` starts with the latest
  eligible opening filing. Pass its ISO filing date as `start` for
  `step=next` or `step=final`. The dates in `starts` are filing dates,
  not fiscal year ends. Each worker caches the archive for one hour.
- Each replay needs four consecutive original US GAAP/USD 10-Ks with
  comparable revenue, net income and operating cash flow. The opening
  comparison comes from that filing, not from today's restated chart.
  The archive covers current SEC tickers; it isn't a historical stock
  universe or a backtest.
- `step=return` is optional. Leave `RESEARCH_QUOTES_ENABLED=false` unless
  the Alpha Vantage plan permits public display and full daily adjusted
  history. With that flag and `ALPHA_VANTAGE_API_KEY`, a matching single
  US listing can show a hypothetical $1,000 outcome using adjusted closes
  strictly after the opening and final filings. No same-day prices,
  raw-price fallback or extrapolation across gaps longer than a week.
  Symbol matching cannot guarantee historical listing continuity.

### Practice history

After a reveal, players can explicitly save both calls, their notes and
three filing snapshots in this browser. All cases shows these independently
of sign-in. Anyone sharing the browser can view or remove them. A replay
never overwrites the first save for the same ticker and opening filing.
Practice calls stay out of shared links, portfolio decisions and account data.
The prompts compare business figures, not stock returns or investment skill.

## Phase 4 research to written case

- Pick up to three filing-backed figures per save and edit the questions to
  revisit. Each keeps its own reporting period, research date and SEC links.
  Unavailable figures, valuation assumptions and scenarios cannot be selected.
- Keep a pending selection in the same browser tab for up to 24 hours across
  registration or sign-in. The URL never contains the user's question text.
- Reuse a matching holding. If it has no case, collect the user's own reason
  and break condition, then open the first evidence check. For an existing
  case, append a note without replacing the reason or running another check.
- Verify the selected period, value and filings on the server before saving.
  Store the snapshot on the decision trail and show the current case's questions
  in Monitoring. These are reference points, not alerts or new evidence.

## Phase 5: first report and first follow

- Open a report without signing in. Follow up to three figures for a company
  from the report's date and period, or pick and edit questions individually.
  Sign in or register in the same tab within an hour to complete the save.
  Signing in to an existing follow never silently replaces its questions.
- Following is separate from holdings. It does not change portfolio totals,
  send trade alerts or require a broker, share count or written case. If the
  user owns shares, carry the saved figures into the existing case workflow.
- The daily job fetches filings once per ticker and compares like periods.
  Research and Portfolio show changes since the last review, with filing links.
  Marking a change reviewed preserves the original questions and figures.
  Historical reports link to current updates instead of mixing them in.
- Targets to test with users: under 30 seconds to see a report and under 90
  seconds to follow a company. For opted-in browsers only, the first successful
  report and follow in a one-hour tab session log `research_timing` with stage
  and elapsed milliseconds, separately from the browser ID.
  These events do not measure abandonment or whether the user understood the report.

### Deployment

- Run `alembic upgrade head` (already in the Docker launch command). Enable
  `ENABLE_SCHEDULER=true` on the scheduler instance for daily checks.
- Keep `ENABLE_PUBLIC_REGISTRATION` and `NEXT_PUBLIC_REGISTRATION_OPEN` aligned.
  Email registration works independently of Google.
- For optional Google sign-in, register each frontend origin on a Google Web
  OAuth client. Set the same client ID in `GOOGLE_CLIENT_ID` on the backend and
  `NEXT_PUBLIC_GOOGLE_CLIENT_ID` at frontend build time. Do not use a client
  secret. Use same-site frontend and API hosts for the sign-in challenge cookie.
  Existing email accounts sign in with their password; they are not auto-linked.

## Discovery roadmap

### Phase 7: personalised discovery

- Reorder the existing Business stories library and the three story slots in
  Research. Keep the editorial defaults when there is no match. Search and
  the topic filters always cover the full library.
- “Choose interests” is optional. Guests save topics in this browser. Signed-in
  readers save them to customer preferences through a partial `/api/settings`
  update. Never copy guest choices into an account automatically. Clearing
  interests leaves follows, notifications and practice notes untouched.
- Show chosen topics first, then editorial connections to other businesses
  (e.g. Nvidia and Amazon through cloud computing), then stories that track
  a figure the reader follows. Explain matches. Rotate within each group on
  Monday UTC when there is more than one match. Use no holdings, private
  notes, browsing history, model calls or additional market-data requests.
- Test with returning readers: can they explain why a story appeared, find
  a business they didn't know, and follow one useful figure? Compare second
  story opens and seven-day returns against the editorial default before
  expanding the catalogue or adding more personalisation.

### Phase 8: company comparisons

- Open Compare on a company report, or follow a pair link such as
  `/research/V?compare=MA#compare`. Search for up to two other companies.
  The URL keeps tickers and any research date, never manual market values.
- Growth uses the previous four quarters as its baseline. Profit and Cash
  show net income and free cash flow per $100 of revenue. Preserve losses;
  never calculate a ratio from missing or non-positive revenue.
- Reuse the valuation endpoint. Include each reporting window and the SEC
  concepts for revenue and net income. Explain differences without ranking
  companies. Keep the filing links and market-value assumptions available.
- Current reports offer context for four pairs: Visa/Mastercard, Nvidia/Amazon,
  Costco/Netflix and McDonald’s/Starbucks. Historical comparisons omit current
  descriptions and pair suggestions.

### Phase 9: weekly briefing

- The same digest schedule covers holdings, followed companies and followed
  ideas. Company and idea email choices are independent. For ideas, choose
  in-app updates, change emails or digest updates. If ideas are the only
  content, skip the email when there are no changes. Choosing topics never
  enables email.
- Lead with unread filing comparisons, except when a position needs review.
  Compare against the last figures the reader reviewed, not the last email.
  Keep the reporting dates, source links and gaps in coverage visible.
- Include at most one related business story. Use the same topic, company
  and metric connections as Research, skipping the last emailed pick. Omit
  the story when nothing fits. Previewing saves a copy without sending it
  or marking any figures as reviewed, even when email or digests are paused.
- When stories or connections change, run `node scripts/digest-stories.mts`
  from `frontend` and commit the generated index with the editorial changes.
  The frontend test checks that the separately deployed worker has the same
  titles, links and connections. No model or market data call is needed.

### Phase 10: decision journal

- Open Journal to see your evidence reviews, check-ins and quarterly answers
  across positions. Filter by company or follow-up status. Time Machine practice
  stays separate.
- Save the written reason and check-in action with each new decision. Show
  what was recorded, not today's edited reason or a presumed trade.
- Show up to two later evidence items tied to the same case and, where
  applicable, the reviewed assumption or signal. Exclude dismissed items and
  older articles picked up by a lookback. Stop at the follow-up date.
- Reuse the earnings or 90-day follow-up and show comparable position figures
  when available. A completed check is not a grade on the decision.

### Phase 11A: measure the first visit and return

**Question:** Where do people stop between researching a business and coming
back to check their reason? Count opted-in browsers, not accounts, clicks or
page views. A browser can use the product without answering the prompt.

1. Deploy the backend migration (`alembic upgrade head`, automatic in Docker).
   Set a private `METRICS_TOKEN` on the API and run one scheduler with
   `ENABLE_SCHEDULER=true` for daily expiry. Never put that token in the frontend.
2. Review the usage notice and privacy page before rollout. Build the frontend
   with `NEXT_PUBLIC_ACTIVATION_METRICS=true` to offer the choice; default is off.
   Decline, Do Not Track and Global Privacy Control prevent funnel collection.
   Users can change their choice at `/privacy#usage`, in the site footer or in Settings.
3. Read the aggregate from a trusted terminal with the token in the environment:

   ```sh
   curl -fsS -H "X-Metrics-Token: $METRICS_TOKEN" \
     "https://api.penkeep.io/api/monitoring/activation?days=30" | python3 -m json.tool
   ```

- `visitors`: first observed in the trailing 1–90 days (default 30). One random
  browser ID expires after 90 days. No account, ticker, URL, search term or note
  is stored in the funnel. Clearing storage or switching browsers breaks continuity.
- `ordered_funnel`: first search or report attempt → available report shown →
  new follow committed → nonempty reason activated. Each conversion is a fraction
  of the previous step. `lost` means not yet observed in this order, not permanent
  abandonment. Failed searches and unsupported reports still count as attempts.
- `milestones` counts each action independently, including new signups, so a
  person who saves a reason first isn't missed. `follow_auth` shows how many
  browsers were sent to sign in or register from Follow and how many later
  registered or created a follow. A login is not a signup. These are browser-level
  sequences, not proof that the follow and reason concern the same company.
- `seven_day_return`: a foreground visit 24–168 hours after first visit, first
  follow, first save, or a save in the ordered funnel. Only a full week of observation enters
  the denominator. `pending` is still waiting; a null rate means no eligible
  browsers. Use a window longer than seven days. Background jobs don't count.

### Phase 11B: first useful report

- Keep the homepage search and one-click examples. Exact matches for familiar
  names and tickers resolve locally. Submit skips the typing delay. If lookup
  fails, the reader can explicitly open a ticker; don't guess a share class.
- Start the filing request on selection, not on hover or while typing. Reuse
  that request on the report. Load valuation, comparison and risk tools on demand.
- Lead with the change in sales and net profit or loss per $100 of sales, using
  sourced figures from the selected period only. Label banks' net revenue.
  Keep the company description expandable and name the figures Follow will save.
- Only the default undated report requests `period=ttm&fallback=annual`. If a
  full 12 months cannot be verified, show the verified financial year with its
  date and an explanation. Keep manual periods and dated requests exact.
- Check first-report time alongside research attempts → reports and reports →
  follows. A faster local test does not establish a change in real conversion.

### Phase 11C: first follow

- On a report, name the figures Follow will compare when the company reports
  again. Start with the report defaults or use up to three edited questions.
- Show the selected figures, values and reporting periods on both sign-up and
  sign-in. Keep personal questions in this tab, not in the URL. Return to the
  same report date and manual period. A copied, invalid or expired request
  cannot follow a company by itself.
- After a successful save, show the figures the server returned and link to
  the expanded company in Following. Existing questions are never silently
  replaced. A failed save keeps the selection for retry. Email stays optional.
- Compare the ordered report → follow rate, Follow → auth completion and time
  to first follow with the 11B baseline. Check seven-day returns once a full
  week has elapsed. No new telemetry, model calls or email jobs are required.

### Phase 11D: from following to a first reason

- After a follow, offer owners a way to write their reason beside the link to
  Following. Use the saved questions and original dated figures, not a newer
  comparison. Following on its own never adds a position.
- Look up the exact position before writing. Ask for shares and average cost
  only if the company is missing. Stop on an ambiguous match. If a reason or
  draft already exists, offer to attach the questions as a note instead.
- Show both prompts together, with the original questions and filings available
  on demand. Keep unfinished answers in this tab by holding. Going back to the
  report does not skip onboarding. A successful save opens the first evidence
  check; a failed save keeps the answers for retry.
- Compare the ordered follow → reason rate and seven-day returns with 11C.
  Notes and draft edits are not activations. The funnel cannot tell us which
  followers own shares, so a follow without a reason is not necessarily a loss.

### Phase 11E: returning after a first follow

- On the homepage, show a figure from an unread filing alongside the last
  reviewed value and latest reporting period. Prefer changed values over
  unchanged new periods. Open the company in Following, with a separate link
  to all updates when more than one company has reported.
- When there are no unread filings, offer one comparison on the homepage and
  in Following. Rotate existing editorial pairs weekly. Open Growth, Profit
  or Cash as appropriate. No match means no suggestion. Don't fetch either
  report until the reader chooses the comparison.
- After a successful follow, offer to include all followed companies in the
  existing digest. Only change `following_digest` on explicit opt-in. If email
  or digests are disabled, link to Settings. No new alert or email job.
- Apply `20261222_follow_return` before serving the new API. Read
  `seven_day_return.after_follow` for opted-in browsers, including people who
  never add a holding. It measures a return to the app, not a click on a
  particular company or email. Follows before rollout are excluded, and
  repeat follows never restart the window.

### Phase 12A: launch checks

Use a test environment and an inbox you control. Don't use a tester’s account.

1. **Privacy.** Check the footer and signup links to `/privacy` on phone and
   desktop. Verify that `privacy@penkeep.io` receives mail. Before public
   release, confirm the operator’s identity, retention of logs and backups,
   and provider locations and transfer safeguards against the actual contracts.
2. **Signup.** Apply migrations and match the two registration flags above.
   When open, follow a company from a signed-out report, register and verify
   the follow survives signing out and back in. When closed, check waitlist
   submission, rejection of new registrations by the API, and that existing
   users can sign in and return to their report. Google is optional.
3. **Measurement.** Keep it off until the notice is ready. In a fresh browser,
   check for no activation or timing requests before consent or after declining.
   Allow, open a report and follow a company. Check the private aggregate in
   Phase 11A for one new visitor, report and follow, and a signup only if you
   created an account. A new opt-in after declining starts a new browser ID.
   Check that the daily expiry job is running. Never put the report token in
   frontend code or a public URL.
4. **Email.** Set the API’s `FRONTEND_URL` to the deployed frontend origin and
   configure `RESEND_API_KEY` with a verified penkeep.io sender domain. Request
   a password reset and opt in to a Following digest. Check provider acceptance,
   inbox arrival, the reset link and the digest’s company and settings links.
   A provider message ID means accepted, not delivered. A saved waitlist entry
   also does not prove the confirmation arrived.

### Phase 12B: ten first visits

After the [launch checks](#phase-12a-launch-checks), open the
[moderator scorecard](pilot/index.html) locally in a browser. Send people the
ordinary homepage, not the scorecard. It works offline and never calls the
product API. Use one private browser profile, one tab and the same file path.
Back up the ten slots outside the repository after each session. Clear the
local copy and delete backups when the pilot is over.
Run the scoring checks with `node --test docs/pilot/scorecard.test.cjs`.

**Recruit.** Find ten people who haven't tried penKeep and have a real company
in mind. Include people who are still deciding as well as people who own
shares. Don't preselect companies with good coverage. Get permission to take
anonymous notes and to ask one question a week later. Don't record screens,
contact details, tickers, holdings or account information in the scorecard.

**Invite:** “Could I watch you try penKeep for ten minutes? Bring a company
you’ve actually been thinking about. I want to see where the site helps and
where it gets in your way. There’s nothing to prepare, and you don’t need to
connect a broker or share what you own. Can I check back once next week?”

**During the session**

1. Start at [penkeep.io](https://penkeep.io). Say: “Use this to decide what
   you’d want to know about that business. Tell me when you’d normally stop.”
   Start timing when they see the homepage. Don't steer their usage choice.
   Record when the first usable report appears and when a follow is confirmed,
   both from the same start. A click or signup alone isn't a follow. Use
   **Mark now** for unaided results or select “with help” first. Stop the clock
   when they finish. Use the same slot for the follow-up.
2. Stay quiet until they stop. Ask: “What did you learn? What could go wrong?
   What on the page tells you that?” Count two distinct, accurate findings and
   one specific risk they can explain in their own words. Don't supply examples.
   If the original company isn't covered, record that before trying another.
3. Ask what, if anything, they'd want to check next time. Only then, if useful,
   ask how they'd keep track of it. Mark a prompted or assisted follow separately.
   Recording a written case is optional and only relevant to owners. Don't ask
   anyone to share their password, balances or notes. Record the first obstacle.
4. Don't send a reminder during the observation week. After seven full days ask:
   “Since we spoke, did you use penKeep again? If so, what brought you back,
   and did you look at another business?” Count a different company on a later
   visit, not a second tab in the original session. No reply is unknown.

**Decide what to fix.** Review after five sessions for blockers, then again
after ten and the last follow-up. Keep the same task for both groups. If the
same obstacle stops two people, reproduce it before changing the product.
Separate missing coverage, comprehension, sign-in and reasons not to come back.
Time targets are diagnostics, not substitutes for understanding. Report counts
and missing observations, not a population conversion estimate. Use the
[opt-in funnel](#phase-11a-measure-the-first-visit-and-return) only as context:
it can't isolate these ten people or tell which business they researched.

### Voice experiment (not scheduled)

First test “Ask about this report” with text and citations to the displayed
filing. Then offer short, opt-in push-to-talk sessions with the same sources,
an obvious stop control and a text alternative. The reader confirms any
question before it is saved. Don't retain raw audio or provide trade advice.
Compare comprehension, saved questions and cost per completed session with
the text version. Only extend to Time Machine if the model can be restricted
to the reports available at the current step without revealing the outcome.

## Idea-first research

Someone who notices a trend may not know which company to look up. Let them start with
“Who supplies the electricity and equipment AI data centres need?” and leave knowing
which businesses to investigate, how they earn money and what evidence to check.

1. **Start without a ticker.** Offer a question alongside company search on the homepage
   and in Research. Open a complete example without registration or a model call. For
   other questions, verify company identities against the SEC directory. Allow at most
   one extra model call for a correction or provider fallback within the same deadline.
   Reject unsupported questions rather than substituting a popular idea.
2. **Make the answer testable.** Stay with one company for a focused question. For trends
   or comparisons, show two or three distinct roles. Include a counterargument and
   one thing to check per business. Separate interpretation from dated company-wide figures.
   Link to the original filings for prepared examples and reuse company reports and comparisons.
   Never infer exposure, rank stocks or manufacture a figure if a report is unavailable.
3. **Come back to the question.** Save the original wording and outline privately in Research.
   Refresh company figures on open. Keep this separate from following a figure, recording
   a holding or opting into notifications. Keep free text out of URLs and usage events.
4. **Follow the idea.** Pick one reported figure per company and skip any that don't fit.
   Use the existing daily filing check. Show changes together in Research, with the last
   reviewed value, new value, reporting periods, sources and the original question to check.
   Surface unread comparisons on the portfolio as research, never as a thesis warning.
   Stopping keeps the saved outline. Removing an idea also removes its comparisons.
5. **Test understanding.** Watch first-time users try their own idea. Can they explain
   who gets paid, name one reason the idea might fail and check a source without help?
   Can they tell a change in a company-wide figure from proof of a trend? Can they
   find an update, review it, and tell which comparison will be used next time?

From an idea, take one company's dated figure and edit the question before adding
it to a written case. A followed figure keeps its metric and reporting period.
If fresh data isn't available, the handoff labels the saved figure. A different
issuer with the same ticker can't replace it. This doesn't buy shares, follow
the company, or mark an update as reviewed.

Run `alembic upgrade head` from the backend before release. The existing
`research_follows` job must be running on the [scheduler](../README.md#operating-the-backend).
It shares SEC requests across all users and ideas but keeps review history separate.
A later reporting date alone does not create an idea update. Failed checks retain the
last verified data and show a gap. Checks older than 48 hours are also incomplete.
The [weekly decision queue](stickiness-phases.md) is separate.

New followers see updates in the app unless they choose email. People who already
received combined company and idea alerts keep that choice. A company digest
alone never opts anyone into idea emails. Changing the delivery option starts
with the figures already on screen, without emailing a backlog. The daily alert
and scheduled digest share a delivery record; sending a figure does not mark it
reviewed. A queued email that no longer matches the person's choices or figures
is cancelled. The saved report stays in the archive.

Before the pilot, check the deployed `FRONTEND_URL`, the existing mail configuration
and the scheduler. Use a test mailbox to check one filing in both a followed
company and a followed idea, then pause mail and preview the digest in the app.
Keep the [return measures](decision-metrics.md) separate from email delivery;
no email-open tracking is required.

### How public questions are answered

Anyone can ask without signing in (six requests per minute, twenty per hour).
Saving and following require an account. The three prepared guides need no model
call. Other questions use the OpenAI fast model (Luna by default) with one extra
attempt for a correction or Anthropic fallback. The app loads the SEC issuer
directory in the background at startup and retries on demand. It checks the
identity of each example company, not the truth of every generated sentence.

For a filing or quote, the model copies the company words from the question
separately from its proposed registered name and ticker. For a filing it also
identifies one metric, the reporting period and any explicit target year. The
server checks what remains after removing those exact company names. It can
accept "bottom line" as net income, but cannot drop a qualifier such as
"per share" or "in Europe". A single growth rate can name two adjacent
years; the filing must establish both periods. Quote requests still need
one verified listing and a recent closing price. Only business explanations
need a full written draft.

For figures and quotes, an unusable ticker can be recovered from the original
question. Check the current SEC directory first. If necessary, consult the
[SEC historical company name index](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data)
and verify the match against the current issuer’s filings. The index is downloaded
on demand and shared until the directory refreshes. No user text is sent to
the index. If a former name maps to one issuer with several listings, its
filings can still answer a company-wide question. For a share price, ask
which ticker the user means. A brand name alone doesn't establish that the user wants the parent
company's totals. Ask for a clearer name or ticker when the match is uncertain.

- **How a business works:** explain the business or trend, even without a ticker.
  Show one to three relevant listed companies and questions to check in their reports.
- **News and events:** use OpenAI Responses web search with the existing
  `OPENAI_API_KEY`. Return a dated paragraph with clickable provider citations.
  Don't fall back to an unsourced explanation if the search fails. A check date
  tells you when the search ran, not when the event happened. Set
  `RESEARCH_WEB_SEARCH_ENABLED=false` to disable the paid search calls.
- **Reported figures:** use SEC company facts and the financial report calculations.
  Match one company-wide metric for the latest annual, quarterly or trailing period,
  or a specified annual period. Don't substitute a company total for a product or
  region, or a different period when a filing is missing.
- **Share prices:** only the last available unadjusted close for a verified single
  US listing. Leave `RESEARCH_QUOTES_ENABLED=false` unless the required market-data
  rights and `ALPHA_VANTAGE_API_KEY` are in place. Web search isn't a quote feed.

Back and sign-in restore the same draft (up to five drafts in this tab for an
hour). Resubmitting a dated question checks again. Saving retains the first
answer for that question and any existing watches. A server signature covers
the text, companies, date and citations of a dated answer. There is no shared
cache of user questions. Daily filing comparisons don't use a model.

This does not change Gemini/Google Search monitoring. From `backend`, run
`python -m scripts.search_comparison` to preview three public cases offline.
Add `--live` for paid OpenAI searches or `--live --case ceg` for just one.
Compare the claims and periods manually with the reference filings; a matching
URL alone doesn't show the answer is correct. Review coverage, response time
and cost against the existing alert workflow before changing providers.

### Research question scorecard

From `backend/`, run `python -m tests.eval.research_runner`. To reproduce one case,
add `--case taser-legal`. The JSON report groups failures by issuer, former name,
phrasing, events, ambiguity and safety. A failed answer or provider error exits nonzero.

- **Offline replay** runs the real Research service with scripted model replies,
  including deliberate mistakes. The SEC directory, filings, closing prices and
  news are fixed fixtures. All figures are fictional. This tests the application,
  not the accuracy of a live model. It also runs in the normal offline pytest suite.
- **Live model, fixed evidence:** `python -m tests.eval.research_runner --live --case axon-receipts`
  uses the configured OpenAI fast model and requires `OPENAI_API_KEY`. Omit
  `--case` to run all eligible public questions. Synthetic issuers and injected
  bad replies are excluded. Each question can incur up to two model calls.
  No fallback provider, live search or market data is used. The SEC name index
  and the submission records are built from the same fixed fixture issuers.

`overall` scores the final result. Check the source type, current company name,
ticker and SEC identifier, and, for sourced answers, the dated text and citations.
A refusal must have the expected reason; the model can also explicitly decline
an ambiguous question. An outage or generic failure doesn't count.

`outline.zero_call_cases` counts questions that skipped the model, including
early refusals. `outline.total_attempts` sums each row's `attempts`, including
failures and retries. Offline these are simulated calls, not paid requests.
For answerable questions that attempted a live outline, `first_intent` scores
the first choice of source and metric before any retry or correction. Skipped
outlines are excluded; a failed first attempt still counts as a miss. The
scorecard doesn't judge free-form prose or establish that real-world news is true.

The [50-question benchmark](../backend/tests/eval/RESEARCH.md) runs with
`python -m tests.eval.research_holdout`.
This first checks that every dated fixture can supply the expected evidence
using canonical requests. Add `--live` for a paid pass on the original wording.
The last output line is the JSON scorecard; preceding lines are per-case
diagnostics. After using failures to improve the application, treat this set
as a regression test. Use new questions to measure generalisation.

### Testing an idea before the next filing

Open the [moderator scorecard](pilot/index.html) locally and select **Idea first**.
Use the [first-visit protocol](#phase-12b-ten-first-visits) with ten new participants.
Ask them to explore a trend or product of their own choosing. Don't suggest a ticker
or tell them where to click. When they stop, ask who gets paid, what could go wrong,
where a figure came from and what they think Save and Follow each do.

Before they follow, ask them to show how they'd review an update. **Try an example
update** uses the latest two comparable financial years for the first eligible
company on the page, with links to the filings. It doesn't save or review anything.
Can they explain why the change doesn't prove their idea, and which figure the
next result would be compared with? If they've already followed or no example
is available, mark those tasks **Not assessed**. Record a real follow only once
confirmed. Ask about a return to the idea after seven days. The two studies use
separate local records and backups; don't record participants' questions.

## Boundaries and validation

Do not imply that historical returns predict future returns or that a company
snapshot represents an investment recommendation. No personalized buy/sell
signals or rankings before a qualified regulatory review. Verify data
redistribution/licensing before adding paid commercial providers.

Test with ten investors: ask them to research a stock they were actually
considering, explain two findings and identify a risk without founder assistance.
Measure whether they return to research a second company and whether they save
their own reason and monitoring checks.

References: [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces),
[FCA advice/information guidance](https://handbook.fca.org.uk/handbook/perg8/perg8s29).
