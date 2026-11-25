"""
Todo list manager for Jellyfish.
Jellyfish reads/writes ~/memory/todo.json directly via this script or its tools.

Usage:
    python3 todo.py list                         # show all pending tasks
    python3 todo.py list easy                    # show easy tasks only
    python3 todo.py list medium
    python3 todo.py list hard
    python3 todo.py add "text" easy              # add a task (difficulty: easy/medium/hard)
    python3 todo.py done <id>                    # mark done
    python3 todo.py delete <id>                  # delete a task
    python3 todo.py suggest tired                # suggest 3 tasks for mood
    python3 todo.py suggest focused
"""

import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

TODO_FILE    = Path.home() / "memory" / "todo.json"
TODO_SUMMARY = Path.home() / "memory" / "todo-summary.txt"

DIFFICULTY_ORDER = {"easy": 0, "medium": 1, "hard": 2}
MOOD_TO_DIFFICULTY = {
    "tired":      ["easy"],
    "exhausted":  ["easy"],
    "low":        ["easy"],
    "meh":        ["easy", "medium"],
    "bored":      ["easy", "medium"],
    "chilling":   ["easy", "medium"],
    "okay":       ["medium"],
    "fine":       ["medium"],
    "good":       ["medium", "hard"],
    "focused":    ["hard", "medium"],
    "energized":  ["hard", "medium"],
    "productive": ["hard", "medium"],
    "motivated":  ["hard", "medium"],
    "zone":       ["hard"],
}


def load() -> dict:
    if not TODO_FILE.exists():
        return {"tasks": []}
    return json.loads(TODO_FILE.read_text())


def write_summary(data: dict):
    pending = [t for t in data["tasks"] if not t.get("done")]
    if not pending:
        TODO_SUMMARY.write_text("TODOS: none pending\n")
        return
    by_diff: dict[str, list] = {"easy": [], "medium": [], "hard": []}
    for t in pending:
        by_diff.get(t["difficulty"], by_diff["medium"]).append(t["text"])
    parts = []
    if by_diff["easy"]:   parts.append(f"{len(by_diff['easy'])} easy: {', '.join(by_diff['easy'])}")
    if by_diff["medium"]: parts.append(f"{len(by_diff['medium'])} medium: {', '.join(by_diff['medium'])}")
    if by_diff["hard"]:   parts.append(f"{len(by_diff['hard'])} hard: {', '.join(by_diff['hard'])}")
    TODO_SUMMARY.write_text(f"TODOS ({len(pending)} pending): {' | '.join(parts)}\n")


def save(data: dict):
    TODO_FILE.write_text(json.dumps(data, indent=2))
    write_summary(data)


def add_task(text: str, difficulty: str, category: str = "") -> dict:
    difficulty = difficulty.lower().strip()
    if difficulty not in ("easy", "medium", "hard"):
        print(f"Error: difficulty must be easy, medium, or hard (got {difficulty!r})")
        sys.exit(1)
    data = load()
    task = {
        "id": uuid.uuid4().hex[:6],
        "text": text.strip(),
        "difficulty": difficulty,
        "category": category.strip() or None,
        "done": False,
        "added": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
    }
    data["tasks"].append(task)
    save(data)
    return task


def mark_done(task_id: str) -> bool:
    data = load()
    for task in data["tasks"]:
        if task["id"] == task_id or task["text"].lower().startswith(task_id.lower()):
            task["done"] = True
            task["completed"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            save(data)
            return True
    return False


def delete_task(task_id: str) -> bool:
    data = load()
    before = len(data["tasks"])
    data["tasks"] = [t for t in data["tasks"] if t["id"] != task_id]
    if len(data["tasks"]) < before:
        save(data)
        return True
    return False


def list_tasks(difficulty: str = None, include_done: bool = False) -> list:
    data = load()
    tasks = data["tasks"]
    if not include_done:
        tasks = [t for t in tasks if not t.get("done")]
    if difficulty:
        tasks = [t for t in tasks if t["difficulty"] == difficulty.lower()]
    return sorted(tasks, key=lambda t: DIFFICULTY_ORDER.get(t["difficulty"], 1))


def suggest(mood: str, n: int = 3) -> list:
    mood = mood.lower().strip()
    # fuzzy match mood to difficulty list
    difficulties = None
    for key, diffs in MOOD_TO_DIFFICULTY.items():
        if key in mood:
            difficulties = diffs
            break
    if not difficulties:
        difficulties = ["easy", "medium", "hard"]  # fallback: any

    tasks = []
    data = load()
    pending = [t for t in data["tasks"] if not t.get("done")]
    for diff in difficulties:
        bucket = [t for t in pending if t["difficulty"] == diff]
        tasks.extend(bucket)
        if len(tasks) >= n:
            break
    return tasks[:n]


def fmt_task(task: dict) -> str:
    done = "✓" if task.get("done") else "○"
    cat  = f" [{task['category']}]" if task.get("category") else ""
    return f"  {done} [{task['id']}] ({task['difficulty']}{cat}) {task['text']}"


def main():
    args = sys.argv[1:]
    if not args or args[0] == "list":
        diff = args[1] if len(args) > 1 else None
        tasks = list_tasks(diff)
        if not tasks:
            print("No pending tasks." + (f" (filter: {diff})" if diff else ""))
        else:
            label = f" [{diff}]" if diff else ""
            print(f"Pending tasks{label}:")
            for t in tasks:
                print(fmt_task(t))

    elif args[0] == "add":
        if len(args) < 3:
            print("Usage: todo.py add \"text\" easy|medium|hard [category]")
            sys.exit(1)
        task = add_task(args[1], args[2], args[3] if len(args) > 3 else "")
        print(f"Added [{task['id']}] ({task['difficulty']}) {task['text']}")

    elif args[0] == "done":
        if len(args) < 2:
            print("Usage: todo.py done <id>")
            sys.exit(1)
        if mark_done(args[1]):
            print(f"Marked done: {args[1]}")
        else:
            print(f"Task not found: {args[1]}")

    elif args[0] == "delete":
        if len(args) < 2:
            print("Usage: todo.py delete <id>")
            sys.exit(1)
        if delete_task(args[1]):
            print(f"Deleted: {args[1]}")
        else:
            print(f"Task not found: {args[1]}")

    elif args[0] == "suggest":
        mood = args[1] if len(args) > 1 else "okay"
        tasks = suggest(mood)
        if not tasks:
            print("No tasks match.")
        else:
            print(f"Suggested for mood '{mood}':")
            for t in tasks:
                print(fmt_task(t))

    else:
        print(__doc__)


if __name__ == "__main__":
    main()
