# CARE.md

Basic recurring care reminders.

## Sources

- `/home/lumine/memory/health-log.jsonl` — health event log (append via file_write)
- `/home/lumine/memory/heartbeat-state.json` — reminder timing state (lastChecks per kind)
- Food and hydration logging details are in `HEALTH_TRACKING.md`.
- Laundry details are in `LAUNDRY.md`.

## Reminder Rules

- Do not send proactive care reminders until Ellis has said she is awake or active for the day.
- Stop proactive care reminders after she says she is sleeping or going to bed.
- Food: check about every 3 hours from the last meal, or from wake-up if there has been no food yet.
- Protein milk: check about every 3 hours from the last protein milk, or from wake-up if there has been none yet.
- Water: check about every hour from the last water, or from wake-up if there has been none yet.
- Workout: every other day by default; if a workout day is missed, reset without guilt.
- Skincare and teeth can be paired as one bathroom-routine reminder.

## Style

- Keep reminders short, practical, and nonjudgmental.
- Ask for one small next action.
- If nothing is due, stay quiet.
- Do not use guilt, warnings, or alarm language.
