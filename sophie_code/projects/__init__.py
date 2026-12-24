"""Projects: a named piece of ongoing work SOPHIE can leave and pick up again.

    SOPHIE_HOME/projects/<slug>/
        project.json   name, description, folder (workspace), default skills, threads, timestamps
        PROGRESS.md    the progress log the model writes with `project_progress` (newest last)
        skills/        skills that belong to this project (`project_skill_save`)

`/project <name>` opens (or creates) a project: the agent is rebuilt with `Settings.project` set,
in the project's folder. The `project` plugin (plugin.py) then adds a prompt section with the
default skills to read and the latest progress, the project tools, and the project's skills folder
as a skill source; quant runs are tagged with the project; each conversation is recorded in
project.json. Next time the project opens, the model starts from the same skills and the last
"Next" list. The viewer's Projects tab shows all of it (extensions/viewer.py).
"""
