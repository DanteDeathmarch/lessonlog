# lessonlog

**A lessons-learned log that can't rot.** Single Python file, stdlib only, JSON storage. Built for solo devs, teams, and AI agents that maintain their own memory.

## The problem

Every long-running project keeps some kind of "lessons learned" file. They all die the same two deaths:

1. **Duplicate spam.** An automated check (CI, quality gate, agent loop) appends the same finding every run. The log balloons, real lessons drown.
2. **Zombie advice.** A lesson gets disproven, but stays in the file as live guidance — misleading every future reader, human or AI.

**True story that birthed this tool:** an autonomous video pipeline logged *"Subject overlapping subtitle zone — increase MarginV"* to its lessons file **29 times over five weeks**. Nobody ever changed MarginV. When someone finally measured, the captions were fine — the *check itself* was wrong. Half the lessons file was one false positive, written 29 times, by a script that turned out to be orphaned dead code.

A lessons log is a **set of distinct rules**, not an occurrence counter.

## How lessonlog fixes it

- **`add` dedupes on lesson text.** A repeat never appends — it bumps `occurrences` and `last_seen`. A rising counter is a *signal*: the fix was never applied.
- **`nag` surfaces recurring open lessons.** Wire it into CI or an agent loop — exit code 1 means something keeps happening that nobody fixed. *A log entry is not a fix.*
- **`resolve` closes lessons without deleting them.** `--note` = fix applied. `--refuted` = false positive. History survives; it just stops reading as advice.
- **`check` is the pre-debug ritual.** Search the log *before* burning a cycle on a bug you may have already solved. Exit 1 = new territory.
- **Migrates your existing mess.** Point it at an ad-hoc list-of-dicts JSON log; it dedupes on load and drops junk entries.

## Install

Copy `lessonlog.py` anywhere on your PATH. That's it. Python 3.9+, zero dependencies.

## Usage

```bash
# capture a lesson the moment a bug costs you >1 cycle
py lessonlog.py add "Never pass absolute Windows paths to ffmpeg drawtext fontfile" \
    --system ffmpeg \
    --root-cause "C: drive colon parses as an option separator regardless of quoting" \
    --solution "copy the font to a relative path"

# BEFORE debugging anything, ask if past-you already solved it
py lessonlog.py check ffmpeg

# an automated gate hits the same finding again? add is safe to spam:
py lessonlog.py add "Never pass absolute Windows paths to ffmpeg drawtext fontfile"
# -> known lesson #1 — occurrence 2. status=open.

# what keeps recurring that nobody fixed? (exit 1 if anything — CI-friendly)
py lessonlog.py nag

# close the loop
py lessonlog.py resolve 1 --note "font copied local in build script"
py lessonlog.py resolve 2 --refuted "detector measured brightness, not caption overlap"

py lessonlog.py list
py lessonlog.py stats
py lessonlog.py export-md > LESSONS.md
```

Log file defaults to `./lessons.json`; override with `--file` or `LESSONLOG_PATH`.

## For AI agents

Every command takes `--json`. The intended agent loop:

1. On any bug: `check <keywords> --json` **before** debugging. Hit → apply the recorded solution, skip the debug cycle.
2. After 2 failed fix attempts on the same issue: `add` the lesson with `--root-cause` and `--solution`.
3. Each maintenance run: `nag --json`. Anything returned = fix it now, then `resolve`, not "log it again."
4. Disprove a lesson → `resolve --refuted "<why>"`, never delete. The refutation protects future sessions from re-adopting the bad advice.

## The three rules this encodes

1. **Dedupe or die** — duplicate writes hide the real signal.
2. **A recurring lesson is an unapplied fix** — count it, surface it, nag about it.
3. **Refute, don't delete** — a disproven lesson is still knowledge; deleting it invites rediscovery of the same wrong idea.

## Test

```bash
py test_lessonlog.py
```

## License

MIT
