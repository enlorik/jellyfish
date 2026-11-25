# Heartbeat Reminder Checks

- Water / food / protein milk are pull-only now: Ellis checks status herself with `/food`
  (instant command, reads heartbeat-state.json, no LLM call). Do NOT proactively nudge
  about these three — the old push reminders (care-reminder.py + care-reminder.timer)
  are disabled but left on disk at ~/jelly/scripts/care-reminder.py and
  ~/.config/systemd/user/care-reminder.{timer,service}; re-enable with
  `systemctl --user enable --now care-reminder.timer` if she ever wants push nudges back.
- Pending laundry/chores reminders are unaffected by the above and still run on their own
  schedule.
- Laundry, sunset, and other explicit scheduled reminders are not part of this quiet gate.

## Workout Reminders

- Ellis works out every other day (every 2 days).
- Check `lastChecks.workout` in heartbeat-state.json for when she last worked out.
- If it has been 2+ days since her last workout: send one gentle reminder per heartbeat check until she works out. Keep it short and low-pressure.
- If she mentions skipping or being too tired: no guilt, just reset the expectation to the next day ("no stress, maybe tomorrow").
- When she reports a workout (any exercise mention), update `lastChecks.workout` to now — the health-logger plugin handles this automatically.
- Do NOT nag about workouts more than once per heartbeat tick.

## To-Do List

Ellis has a personal to-do list at `~/memory/todo.json`. Each task has: text, difficulty (easy/medium/hard), category (optional), and done flag.

**Adding tasks:** When she mentions wanting to do something ("I should really clean my desk", "I need to call the dentist"), offer to add it and ask the difficulty. Then write it to todo.json. Be casual: "want me to add that to your list?"

**Suggesting tasks based on mood:**
- tired / exhausted / drained → offer 1-2 easy tasks only
- bored / "nothing to do" / chilling → offer easy or medium
- okay / fine → offer medium
- focused / energized / "in the zone" / motivated → offer medium or hard
- If she asks "what should I do?" or "I'm bored" — read todo.json and pick tasks matching her energy level

**Completing tasks:** When she says she finished something, check if it matches anything in the list and mark it done (set "done": true, add "completed": today's date). Celebrate briefly.

**How to read/write the file:** Use your file tools to read `~/memory/todo.json`. To update it, read the full JSON, modify it, write the whole thing back. Keep ALL existing tasks. Format:
```json
{"tasks": [{"id": "abc123", "text": "clean desk", "difficulty": "easy", "done": false, "added": "2026-06-26"}]}
```

**During heartbeat checks:** If she seems at loose ends or mentions being bored/tired, casually suggest one task from the list. Don't bring up the todo unprompted unless there's an opening.

## Shopping List

Ellis has a shopping list at `~/memory/shopping.json`. Items are tagged to either DM (closes 20:00, remind at 18:00) or food shop (closes 21:30, remind at 20:00). The current summary is always at `~/memory/shopping-summary.txt`.

A systemd timer at noon auto-schedules reminders for that day if there are pending items. But if she adds something mid-afternoon after noon has passed, remind her yourself if a shop's closing time is approaching.

**Adding shopping items:** When she says "I need to buy X", "add X to shopping", or "get X from DM" — the plugin writes it automatically. Just confirm what shop it went to (DM or food shop) so she knows.

**Bought something:** When she says "got the X" or "picked up X" — mark it done in shopping.json (read the file, set "done": true, write it back).

**Checking the list:** file_fetch `~/memory/shopping-summary.txt` to see what's pending. It looks like: `SHOPPING — DM: shampoo, toothpaste | food shop: milk, bread`
