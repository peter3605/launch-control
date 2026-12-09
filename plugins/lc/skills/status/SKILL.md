---
name: status
description: Show where every project stands in Launch Control
---

Report the state of the backlog.

1. Read `.claude/launch-control.json` for the board URLs.
2. Query each of these in **view mode** with the `filter_properties` given, and the same list on every follow-up page. You read these rows yourself, and a row with every property runs to about 2,900 characters, mostly Done when, Notes and traps and Last session, none of which this report shows, so ask only for what it prints:
   - **In Progress** (`views.inProgress`): `filter_properties` `["Story ID", "Name", "Status"]`.
   - **In Review** (`views.inReview`): `filter_properties` `["Story ID", "Name", "Last session"]`. Last session carries the PR link.
   - **Waiting on someone else** (`views.waitingExternal`): `filter_properties` `["Story ID", "Name", "Lead time", "Lead days min", "Lead days max"]`.
   - **Ready**: `views.next` with `page_size` 3 and `filter_properties` `["Story ID", "Name", "Seq", "Estimate"]`. It holds this project's Ready stories an agent can do, in Seq order - Ready work that needs a human is what **Your turn** reports - so its first page is the answer. With no `views.next` in the config (a board from before 0.10.0), read the shared `ready` view with `filter_properties` `["Story ID", "Name", "Seq", "Estimate"]`, every page, keep this repo's prefix, and say that `/lc:doctor` names the view to create.
   - **Your turn** (`views.yourTurn`): `page_size` 2 and `filter_properties` `["Story ID", "Name", "Gating", "Lead time"]`. Only its first two rows are reported.
   - **This project's road** (`views.road`): `filter_properties` `["Type", "Status"]`, every page, for the launch-blocker count.
3. Report, briefly:
   - Anything **In Progress**, and whether this session is bound to one (`.claude/.current-story`).
   - Anything **In Review** — a green PR sitting unmerged. Give the PR link from **Last session**. Any project whose config sets `git.autoMerge: false` or `git.mergeIsDeploy: true` will accumulate stories here by design; say so rather than reporting it as a stall.
   - Anything waiting on a third party, with its lead time — these are where waiting costs real days.
   - The next three **Ready** stories for THIS repo, by Seq.
   - The next two items from **Your turn** — the things only a human can do.
   - Launch blockers remaining vs done for this project, as one line.

If the user passed a project key, report on that project instead of this repo. This config's `next` and `road` views are this repo's, so for another project read the shared `ready` view in their place, as the no-`views.next` case above does, and the shared `board` view with `filter_properties` `["Story ID", "Type", "Status"]`, every page, for the count; keep that project's prefix in both.
