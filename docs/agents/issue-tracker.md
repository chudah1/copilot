# Issue tracker: GitHub

Issues and PRDs for this repository live in GitHub Issues. Use the `gh` CLI when available. If no authenticated integration is available, return a draft and say what still needs publishing.

## Conventions

- Create an issue with `gh issue create --title "..." --body "..."`.
- Read an issue with `gh issue view <number> --comments`.
- List issues with `gh issue list`, including the fields and label filters needed for the task.
- Comment with `gh issue comment <number> --body "..."`.
- Apply or remove labels with `gh issue edit`.
- Close an issue with `gh issue close <number> --comment "..."`.

Infer the repository from `git remote -v`; `gh` does this automatically inside the clone.

Drafting a PRD, breaking it into tickets, or recommending labels does not authorize a GitHub write. Only publish or modify issues when the user requests that action. Approval of the wording alone is not a request to publish.
