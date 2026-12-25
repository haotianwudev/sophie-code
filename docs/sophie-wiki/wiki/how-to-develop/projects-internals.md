---
path: how-to-develop/projects-internals
title: "Projects internals"
field: how-to-develop
type: component
date: 2026-12-24
summary: "How projects are built: the store, rebuilding the agent on a switch, auto-save, numbered lists, runs tagged many-to-many, the viewer page."
topics: ["projects", "ProjectStore", "autosave", "open_project", "run_projects"]
related: [how-to-develop/architecture, how-it-works/projects-and-progress]
---

## Overview
The code side of [[how-it-works/projects-and-progress|projects]].

## Projects
(`sophie_code/projects/`, `/project`, the built-in `project` plugin).

A project is a folder of plain files, so nothing depends on a conversation surviving:

```
/project <name> ─► ProjectStore.find / create (folder = current workspace)
                 └► app.open_project(slug): build_agent(settings.with_(project=slug), cwd=project folder)
                      ├─ skill_sources: projects/<slug>/skills/ first, then personal, then the workspace's
                      ├─ project plugin: prompt = description + default skills (paths) + latest progress
                      │                  tools  = project_progress, project_update, project_skill_save*
                      ├─ quant plugin: make_tools(home, project=slug) -> every run / sweep tagged
                      └─ a new conversation; each turn's thread recorded in project.json
next session: the same prompt is rebuilt from the files, so the model starts from the default skills and
the last "Next" list ("continue" is enough)
```

- **Auto-save after every turn** (`projects/autosave.py`): if the turn did not call
  `project_progress`, the session model with thinking off summarises the conversation into the same
  fields. An auto entry ends with `_thread <id> · auto-saved_`; the next auto save of that
  conversation replaces it if it is still the latest entry, so the log keeps the model's own saves
  plus one current auto entry per conversation.
- **Numbered lists** (`/project`, `/resume`, `/skills`, `/model` with `model_listing`): the command keeps what it showed on the app
  (`project_listing`, `resume_listing`, `skills_listing`), so `/project delete 3` means the third row
  shown even if the order changed since (an auto save restamps `updated`). All-digit project names
  are refused at create.
- **Progress is the model's job**, prompted three ways: the prompt says when to save (a piece of work
  done, before stopping, when asked), `/project save` asks explicitly, and the tool's arguments
  (summary, done, next_steps, notes) force the shape a next session needs. Entries point to run ids
  and files instead of copying numbers that would go stale.
- **Switching rebuilds the agent** (`open_project`, `leave_project`) rather than patching the live
  one: the prompt, tools and skills all derive from `Settings.project`, and `/reload` keeps it. A
  model passed in from outside (tests) is kept across the switch; SOPHIE's own is rebuilt.
- **Runs belong to projects many-to-many** (`run_projects` in runs.sqlite): runs are
  content-addressed, so the same spec opened in two projects is one run with two tags.
- `Settings.project` never comes from `.env`: a new window starts outside any project
  (`sophie --project <name>` opens one at launch, in its folder).
- **Opening a project opens its page in the viewer** (`app.show_project_viewer` →
  `viewer.open_project_viewer`, `/projects?slug=`), from `/project <name>` and from
  `sophie --project` once the UI is ready; `SOPHIE_PROJECT_VIEWER=0` turns it off. Tests can never
  open a real browser: `tests/conftest.py:no_browser` (autouse) records `webbrowser.open` calls.

## Related
- [[how-to-develop/architecture|Architecture]]
- [[how-it-works/projects-and-progress|Projects (how it works)]]
