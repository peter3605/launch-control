---
name: next
description: Pull the next story to work on from the Launch Control backlog
---

Pick up the next piece of work for this project.

1. Read `.claude/launch-control.json` for the project key, the story-ID prefix, and the board URLs.
2. If `.claude/.current-story` exists and is non-empty, a story is already bound. Say which, and stop — offer `/lc:done` or an explicit `/lc:start <other-id>` rather than silently switching.
3. Query this project's **next** view (`views.next`) in **view mode**, with `filter_properties` set to `["Story ID", "Name", "Seq", "Status", "Estimate", "Blocked by"]` and the same list on every follow-up page. It holds this project's Ready, agent-doable stories and nothing else, so its rows need no filtering. You read these rows yourself, and a row with every property runs to about 2,900 characters, mostly Done when, Notes and traps and Last session, which step 6 fetches for the one story it presents. View mode is unmetered on the free Notion plan; SQL mode is billed, so do not reach for it. Do not read the shared `ready` view instead: it holds every project's Ready rows, and on a board with several projects one read of it overflows the tool's output limit.
   - **No `views.next` in the config** (a board provisioned before 0.10.0): say so, and that `/lc:doctor` prints the view to create. For now read **`views.road`** in view mode with `filter_properties` set to `["Story ID", "Name", "Seq", "Status", "Estimate", "Agent can do this", "Blocked by"]`, every page until `has_more` is false, and keep the rows with Status `Ready` and **Agent can do this** checked. The road holds every story the project ever had, so read whole it is the costliest thing this command does.
   - **The user named another project**: read the shared `ready` view with `filter_properties` set to `["Story ID", "Name", "Seq", "Status", "Estimate", "Agent can do this", "Blocked by"]`, every page, and keep that project's prefix.
4. Every row should carry this repo's prefix. One that does not means the view's filter is wrong: say so, point at `/lc:doctor`, and do not hand that row out.
   Then record the rows in the story index, so that a later `/lc:start <ID>` - in this session or a fresh one - can find its story with a `fetch` and no query: `python3 <base directory>/../doctor/ids.py remember <page files...>`, with the inline page given as `--inline-page <rows on that page> <its has_more> --row <Story ID> <Status> <page url> <Blocked by URLs comma-separated, or ->` exactly as `/lc:start` gives it. Leave out any row step 4 just refused. A failure here is a warning, never a reason to stop: the index is only a hint.
5. Take the first row by **Seq**. `Status = Ready` already means unblocked — `/lc:done` promotes dependents from Backlog to Ready as their blockers close — but verify before starting: if the row's **Blocked by** relation is non-empty, fetch each linked page and confirm every one is Done. If any is not, that is a bug in the board: fix the story's Status to Backlog, say so, and move to the next candidate.
6. `fetch` the chosen story's page (its row's `url`) and present the story: Story ID, name, Estimate, **Done when**, and **Notes and traps** in full. Read the traps out — that field is where the expensive mistakes are recorded, not decoration.
7. Ask before starting. On confirmation, run the `/lc:start` flow for that story.

An argument narrows the candidates first — a project key, an epic, or an estimate (`XS`).

This command only ever returns work a session can actually do. For the tasks that need a human — a GUI build, a login, a legal filing — run `/lc:mine`.
