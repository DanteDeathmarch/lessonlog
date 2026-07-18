#!/usr/bin/env python3
"""lessonlog — a lessons-learned log that can't rot.

A lessons log is a set of distinct rules, not an occurrence counter.
Most lesson logs die one of two deaths:

1. **Duplicate spam** — an automated check appends the same finding every
   run. The log looks huge, the real lessons drown. (Origin story: one
   pipeline logged "increase MarginV" 29 times over five weeks. Nobody
   ever changed MarginV — and it turned out the check itself was wrong.)
2. **Zombie advice** — a lesson gets disproven but stays in the file as
   live guidance, misleading every future reader (human or AI agent).

lessonlog fixes both:

- `add` dedupes on lesson text. A repeat doesn't write a new entry — it
  bumps `occurrences` and `last_seen`. A rising occurrence count is the
  signal that a fix was never applied, surfaced by `nag`.
- `resolve` marks a lesson applied (fixed) or refuted (false positive)
  without deleting it. History survives; it just stops reading as advice.
- `check` is the pre-debug ritual: grep the log BEFORE burning a cycle on
  a bug you may have already solved.

Single file, stdlib only, JSON storage. Made for both humans and AI
agents; every command has --json output.

Usage:
    lessonlog add "Never pass absolute Windows paths to ffmpeg drawtext" \
        --system "ffmpeg" --problem "C: colon parsed as option separator" \
        --solution "copy font to a relative path"
    lessonlog check ffmpeg          # search before debugging
    lessonlog nag                   # open lessons that keep recurring
    lessonlog resolve 3 --refuted "check itself was invalid"
    lessonlog list / stats / export-md
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_PATH = Path(os.environ.get("LESSONLOG_PATH", "lessons.json"))
SCHEMA_VERSION = 1

STATUS_OPEN = "open"          # live advice — not yet applied everywhere
STATUS_APPLIED = "applied"    # fix landed; kept for the record
STATUS_REFUTED = "refuted"    # false positive; kept so it can't come back


# ---------------------------------------------------------------- storage

def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def load(path: Path) -> dict:
    if not path.exists():
        return {"version": SCHEMA_VERSION, "lessons": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        sys.exit(f"lessonlog: cannot read {path}: {exc}")
    # migrate a bare list (the common ad-hoc format) into the envelope
    if isinstance(data, list):
        data = {"version": SCHEMA_VERSION, "lessons": _migrate_list(data)}
    return data


def _migrate_list(items: list) -> list:
    """Absorb an existing ad-hoc list-of-dicts log, deduping as we go."""
    out, seen = [], {}
    for it in items:
        if not isinstance(it, dict):
            continue  # stray strings and junk don't survive migration
        text = it.get("lesson") or it.get("rule") or it.get("problem")
        if not text:
            continue
        if text in seen:
            seen[text]["occurrences"] += 1
            continue
        # normalize foreign status vocabularies ("resolved", "done", "closed"...)
        raw_status = str(it.get("status", STATUS_OPEN)).lower()
        if raw_status not in (STATUS_OPEN, STATUS_APPLIED, STATUS_REFUTED):
            if "refut" in raw_status or "false" in raw_status:
                raw_status = STATUS_REFUTED
            elif any(w in raw_status for w in ("resolv", "done", "closed", "fixed")):
                raw_status = STATUS_APPLIED
            else:
                raw_status = STATUS_OPEN
        # a refutation note in the text itself outranks a generic status
        if "[RESOLVED FALSE POSITIVE]" in text:
            raw_status = STATUS_REFUTED
        entry = {
            "id": len(out) + 1,
            "lesson": text,
            "system": it.get("system", ""),
            "problem": it.get("problem", ""),
            "root_cause": it.get("root_cause", ""),
            "solution": it.get("solution", ""),
            "status": raw_status,
            "created": it.get("date") or _now(),
            "last_seen": it.get("date") or _now(),
            "occurrences": int(it.get("occurrences", 1)),
            "resolution": it.get("resolution", ""),
        }
        seen[text] = entry
        out.append(entry)
    return out


def save(path: Path, data: dict) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    tmp.replace(path)  # atomic-ish: never leave a half-written log


# ---------------------------------------------------------------- commands

def cmd_add(args, data: dict, path: Path) -> int:
    text = args.lesson.strip()
    if not text:
        sys.exit("lessonlog: empty lesson text")
    for e in data["lessons"]:
        if e["lesson"] == text:
            # THE core behavior: repeats bump the counter, never re-append.
            e["occurrences"] += 1
            e["last_seen"] = _now()
            save(path, data)
            msg = (f"known lesson #{e['id']} — occurrence {e['occurrences']}. "
                   f"status={e['status']}.")
            if e["status"] == STATUS_OPEN and e["occurrences"] >= args.nag_at:
                msg += " RECURRING: the fix was never applied. Fix it, then `resolve`."
            _emit(args, {"action": "bumped", "entry": e}, msg)
            return 0
    entry = {
        "id": (max((e["id"] for e in data["lessons"]), default=0) + 1),
        "lesson": text,
        "system": args.system or "",
        "problem": args.problem or "",
        "root_cause": args.root_cause or "",
        "solution": args.solution or "",
        "status": STATUS_OPEN,
        "created": _now(),
        "last_seen": _now(),
        "occurrences": 1,
        "resolution": "",
    }
    data["lessons"].append(entry)
    save(path, data)
    _emit(args, {"action": "added", "entry": entry}, f"added lesson #{entry['id']}")
    return 0


def cmd_check(args, data: dict, path: Path) -> int:
    """Search BEFORE debugging. Exit 1 if nothing matches (scriptable)."""
    q = args.query.lower()
    hits = [e for e in data["lessons"]
            if q in e["lesson"].lower() or q in e.get("system", "").lower()
            or q in e.get("solution", "").lower()
            or q in e.get("root_cause", "").lower()]
    if args.open_only:
        hits = [e for e in hits if e["status"] == STATUS_OPEN]
    if args.json:
        print(json.dumps(hits, indent=2, ensure_ascii=False))
    else:
        for e in hits:
            _print_entry(e)
        if not hits:
            print(f"no lessons match {args.query!r} — new territory, debug away")
    return 0 if hits else 1


def cmd_resolve(args, data: dict, path: Path) -> int:
    entry = next((e for e in data["lessons"] if e["id"] == args.id), None)
    if entry is None:
        sys.exit(f"lessonlog: no lesson #{args.id}")
    if args.refuted is not None:
        entry["status"] = STATUS_REFUTED
        entry["resolution"] = args.refuted or "refuted"
    else:
        entry["status"] = STATUS_APPLIED
        entry["resolution"] = args.note or "fix applied"
    entry["last_seen"] = _now()
    save(path, data)
    _emit(args, {"action": "resolved", "entry": entry},
          f"lesson #{entry['id']} -> {entry['status']}")
    return 0


def cmd_nag(args, data: dict, path: Path) -> int:
    """Open lessons that keep recurring = fixes nobody ever applied."""
    hot = sorted((e for e in data["lessons"]
                  if e["status"] == STATUS_OPEN and e["occurrences"] >= args.min),
                 key=lambda e: -e["occurrences"])
    if args.json:
        print(json.dumps(hot, indent=2, ensure_ascii=False))
    else:
        if not hot:
            print("nothing recurring — log is healthy")
        for e in hot:
            print(f"#{e['id']:>3}  {e['occurrences']:>3}x  {e['lesson'][:90]}")
        if hot:
            print(f"\n{len(hot)} lesson(s) logged repeatedly but never resolved. "
                  "A log entry is not a fix.")
    return 0 if not hot else 1


def cmd_list(args, data: dict, path: Path) -> int:
    rows = data["lessons"]
    if args.status:
        rows = [e for e in rows if e["status"] == args.status]
    if args.json:
        print(json.dumps(rows, indent=2, ensure_ascii=False))
    else:
        for e in rows:
            flag = {"open": " ", "applied": "+", "refuted": "x"}[e["status"]]
            print(f"{flag} #{e['id']:>3} {e['occurrences']:>3}x  {e['lesson'][:95]}")
    return 0


def cmd_stats(args, data: dict, path: Path) -> int:
    L = data["lessons"]
    by = {s: sum(1 for e in L if e["status"] == s)
          for s in (STATUS_OPEN, STATUS_APPLIED, STATUS_REFUTED)}
    dup_saved = sum(e["occurrences"] - 1 for e in L)
    out = {"total": len(L), **by, "duplicate_writes_absorbed": dup_saved}
    if args.json:
        print(json.dumps(out, indent=2))
    else:
        print(f"{len(L)} distinct lessons | open {by['open']} · "
              f"applied {by['applied']} · refuted {by['refuted']}")
        print(f"{dup_saved} duplicate writes absorbed into occurrence counters")
    return 0


def cmd_export_md(args, data: dict, path: Path) -> int:
    lines = ["# Lessons learned", ""]
    for status, title in ((STATUS_OPEN, "Open"), (STATUS_APPLIED, "Applied"),
                          (STATUS_REFUTED, "Refuted (false positives)")):
        rows = [e for e in data["lessons"] if e["status"] == status]
        if not rows:
            continue
        lines += [f"## {title}", ""]
        for e in rows:
            lines.append(f"- **#{e['id']}** ({e['occurrences']}x) {e['lesson']}")
            for k in ("system", "root_cause", "solution", "resolution"):
                if e.get(k):
                    lines.append(f"  - {k.replace('_', ' ')}: {e[k]}")
        lines.append("")
    print("\n".join(lines))
    return 0


# ---------------------------------------------------------------- plumbing

def _print_entry(e: dict) -> None:
    print(f"#{e['id']} [{e['status']}] ({e['occurrences']}x) {e['lesson']}")
    for k in ("system", "problem", "root_cause", "solution", "resolution"):
        if e.get(k):
            print(f"    {k.replace('_', ' ')}: {e[k]}")


def _emit(args, payload: dict, human: str) -> None:
    if getattr(args, "json", False):
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(human)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="lessonlog", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--file", type=Path, default=DEFAULT_PATH,
                   help="log file (default ./lessons.json or $LESSONLOG_PATH)")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add", help="add a lesson (dedupes on text)")
    a.add_argument("lesson")
    a.add_argument("--system", help="component/tool the lesson is about")
    a.add_argument("--problem")
    a.add_argument("--root-cause", dest="root_cause")
    a.add_argument("--solution")
    a.add_argument("--nag-at", type=int, default=3,
                   help="occurrences before add warns RECURRING (default 3)")
    a.add_argument("--json", action="store_true")
    a.set_defaults(fn=cmd_add)

    c = sub.add_parser("check", help="search before debugging (exit 1 = no hits)")
    c.add_argument("query")
    c.add_argument("--open-only", action="store_true")
    c.add_argument("--json", action="store_true")
    c.set_defaults(fn=cmd_check)

    r = sub.add_parser("resolve", help="mark applied, or --refuted for false positives")
    r.add_argument("id", type=int)
    r.add_argument("--note", help="how the fix was applied")
    r.add_argument("--refuted", nargs="?", const="",
                   help="mark as false positive, with optional reason")
    r.set_defaults(fn=cmd_resolve, json=False)

    n = sub.add_parser("nag", help="open lessons that keep recurring (exit 1 if any)")
    n.add_argument("--min", type=int, default=2)
    n.add_argument("--json", action="store_true")
    n.set_defaults(fn=cmd_nag)

    l = sub.add_parser("list", help="list lessons")
    l.add_argument("--status", choices=[STATUS_OPEN, STATUS_APPLIED, STATUS_REFUTED])
    l.add_argument("--json", action="store_true")
    l.set_defaults(fn=cmd_list)

    s = sub.add_parser("stats", help="log health summary")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_stats)

    m = sub.add_parser("export-md", help="render the log as markdown")
    m.set_defaults(fn=cmd_export_md, json=False)

    args = p.parse_args(argv)
    data = load(args.file)
    return args.fn(args, data, args.file)


if __name__ == "__main__":
    sys.exit(main())
