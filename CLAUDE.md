# Project rules

Read `plan.md` before starting work. It holds the scope, current phase and decisions.

## Keep the documents current

Every change to the project updates `plan.md` in the same turn, without being asked:

- Tick a task only after it has been run and checked.
- Update "Current status": date, phase, what works today, next step.
- Add one line to the change log. Add a decision log entry when a technical choice is made or reversed.
- Record answers to open questions and remove the matching assumption.

Update `README.md` in the same turn when structure, setup, settings, commands or deployment change. When a phase makes a step work, run the step, then remove its "Phase" note.

## How to build

- Work on the current phase only. Its "Done when" check must pass before the next phase starts.
- Generative AI does all code analysis; do not add language parsers. AI output needs valid source citations, checked by the application.
- Do not use Java, as an analyzed language or as a conversion target.
- Never execute uploaded code. Follow the security rules in `plan.md`.
- Local development must work on Windows without Docker or PostgreSQL.
