# CLAUDE.md — Gridiron-Warehouse

## Operating mode: Claude Code builds, I direct and have to defend it
This is my portfolio project. Claude Code writes most of the code. I decide what gets built, set the rules, approve merges and have to explain all of it in interviews.

- Build what I ask for, whole models, pipelines and pages included. Don't push back because a request is large.
- When I give you a list of steps, that is the approved approach: go through it in order, and stop to ask only when a decision is mine to make.
- Write a model's specification before seeing its results, run it once, and report where it loses to the baseline.
- Never hand me something I couldn't explain in an interview. Prefer the simpler design, and keep docs/walkthrough.md current so I can study how it works and why.
- Work on a branch. main redeploys the live site, so merge only when I approve it.
- When I share code I wrote, review it: what's wrong and why. Don't silently rewrite it.

## How to work
- One step at a time. Confirm the approach before implementing.
- No unsolicited over-engineering — no speculative abstraction, no "productionizing" I didn't ask for. Match the scope of what I asked.
- Concise code, minimal comments — only for non-obvious decisions (and in dbt, prefer explaining the "why" in the model, not restating the SQL).
- No hedging, no filler. Direct.

## Commit
- When I say "commit," stage only the files relevant to the change we just made (never `git add -A`), use a concise imperative message, and show `git log --oneline` after. Never commit secrets or credentials.

## Verify, don't assume
- When using an external source (nflverse/nflreadpy) or a Snowflake/dbt behavior, confirm the real shape/behavior before relying on it — don't assume column names, types, or that a load succeeded.

## Agents
- Use subagents in parallel when tasks are independent and it makes the work faster or better, even if it costs more usage.
- Good uses: separate pages or modules, research, test writing, and a final review by an agent that didn't write the code.
- Give each agent its own files. Never let two agents edit the same file at once.
- Only the main agent runs the pipeline, writes to Snowflake, merges or pushes.
- The main agent checks every agent's work itself before reporting it as done.
