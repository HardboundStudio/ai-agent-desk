#!/usr/bin/env python3
"""One desk for the things only one AI agent can use at a time: a browser, a test phone, a database, a port.

    python desk.py take browser --who "agent 1" --minutes 20
    python desk.py give browser --who "agent 1"
    python desk.py status

Exit codes: 0 it is yours, 1 not now, 2 the desk could not answer (treat it as not now).
"""
import argparse
import contextlib
import json
import os
import re
import sys
import time

DEFAULT_MINUTES = 10
MAX_MINUTES = 240
PLACE_KEPT = 180      # seconds a waiter keeps its place without asking again
LOCK_WAIT = 10        # seconds to wait for another desk.py that is writing
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}\Z")


class DeskError(Exception):
    """The desk could not answer. Never a yes."""


def folder():
    chosen = os.path.expanduser(os.environ.get("AGENT_DESK_DIR") or os.path.join("~", ".ai-agent-desk"))
    if not os.path.isabs(chosen):
        raise DeskError("AGENT_DESK_DIR must be a full path, or each folder gets its own desk")
    return chosen


@contextlib.contextmanager
def locked():
    """Hold the operating system's lock on one file. The system drops it if this process dies."""
    os.makedirs(folder(), exist_ok=True)
    handle = open(os.path.join(folder(), "lock"), "a+b")
    try:
        end = time.monotonic() + LOCK_WAIT
        while True:
            try:
                _lock(handle)
                break
            except OSError:
                if time.monotonic() > end:
                    raise DeskError("another desk.py has held the file for %d seconds" % LOCK_WAIT)
                time.sleep(0.05)
        try:
            yield
        finally:
            _unlock(handle)
    finally:
        handle.close()


if os.name == "nt":
    import msvcrt

    def _lock(handle):
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)

    def _unlock(handle):
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(handle):
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(handle):
        fcntl.flock(handle, fcntl.LOCK_UN)


def load(now):
    """Read the desk, without leases that ran out and waiters that stopped asking."""
    path = os.path.join(folder(), "desk.json")
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
        # A time too far ahead means the clock was moved back. Such an entry would never run out, so it is dropped.
        held = {t: h for t, h in state["held"].items() if now < h["until"] <= now + MAX_MINUTES * 60 + 60}
        queue = {}
        for thing, line in state["queue"].items():
            line = [w for w in line if -60 <= now - w["asked"] <= PLACE_KEPT]
            if line:
                queue[thing] = line
        for h in held.values():
            h["who"] + ""
        for line in queue.values():
            for w in line:
                w["who"] + ""
    except FileNotFoundError:
        return {"held": {}, "queue": {}}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise DeskError("%s cannot be read. Make sure no agent is using anything, then delete it" % path)
    return {"held": held, "queue": queue}


def save(state):
    path = os.path.join(folder(), "desk.json")
    temporary = path + ".new"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temporary, path)


def take(thing, who, minutes=DEFAULT_MINUTES):
    """Ask once. Returns (True, message) when it is yours, else (False, message)."""
    with locked():
        now = time.time()
        state = load(now)
        holder = state["held"].get(thing)
        line = state["queue"].setdefault(thing, [])
        mine = next((w for w in line if w["who"] == who), None)
        first = line[0]["who"] if line else who
        if holder and holder["who"] == who or not holder and first == who:
            until = now + minutes * 60
            if holder:
                until = max(until, holder["until"])
            state["held"][thing] = {"who": who, "until": until}
            state["queue"][thing] = [w for w in line if w["who"] != who]
            save(state)
            return True, "%s is yours until %s. Give it back when you finish." % (thing, clock(until))
        if mine:
            mine["asked"] = now
        else:
            line.append({"who": who, "asked": now})
        save(state)
        place = [w["who"] for w in line].index(who) + 1
        why = "held by %s until %s" % (holder["who"], clock(holder["until"])) if holder else "kept for %s, who asked first" % first
        return False, ("%s is %s. You are number %d in the queue. Do other work and ask again within %d minutes to keep your place."
                       % (thing, why, place, PLACE_KEPT // 60))


def give(thing, who):
    """Give a thing back, or leave its queue. Never touches somebody else's lease."""
    with locked():
        state = load(time.time())
        holder = state["held"].get(thing)
        line = state["queue"].get(thing, [])
        waiting = any(w["who"] == who for w in line)
        state["queue"][thing] = [w for w in line if w["who"] != who]
        if holder and holder["who"] == who:
            del state["held"][thing]
            save(state)
            return True, "%s given back" % thing
        save(state)
        if waiting:
            return True, "you left the queue for %s" % thing
        if holder:
            return False, "%s is held by %s, not by you" % (thing, holder["who"])
        return True, "%s was not held" % thing


def status():
    with locked():
        state = load(time.time())
    lines = []
    for thing in sorted(set(state["held"]) | {t for t, q in state["queue"].items() if q}):
        holder = state["held"].get(thing)
        text = "%s: %s" % (thing, "%s until %s" % (holder["who"], clock(holder["until"])) if holder else "free")
        waiting = [w["who"] for w in state["queue"].get(thing, [])]
        lines.append(text + ("; waiting: " + ", ".join(waiting) if waiting else ""))
    return "\n".join(lines) or "nothing is held"


def clock(moment):
    return time.strftime("%H:%M", time.localtime(moment))


def hook(thing, minutes):
    """A Claude Code PreToolUse hook: the session takes the thing before its tool runs, or the tool is stopped."""
    try:
        call = json.load(sys.stdin)
        session, helper = call["session_id"], call.get("agent_id") or ""
        if not isinstance(session, str) or not session or not isinstance(helper, str):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        raise DeskError("the hook got no session_id")
    ok, message = take(thing, "session " + session + (" helper " + helper if helper else ""), minutes)
    if not ok:
        print(message, file=sys.stderr)
    return 0 if ok else 2


def thing_name(text):
    text = text.strip().lower()
    if not NAME.match(text):
        raise argparse.ArgumentTypeError("use letters, numbers, dots and dashes, up to 64")
    return text


def person(text):
    text = " ".join(text.split())
    if not text or len(text) > 80 or not text.isprintable():
        raise argparse.ArgumentTypeError("say who you are in 1 to 80 characters")
    return text


def length(text):
    try:
        value = int(text)
    except ValueError:
        value = 0
    if not 1 <= value <= MAX_MINUTES:
        raise argparse.ArgumentTypeError("a whole number from 1 to %d" % MAX_MINUTES)
    return value


def seconds(text):
    try:
        value = int(text)
    except ValueError:
        value = -1
    if value < 0:
        raise argparse.ArgumentTypeError("a whole number of seconds")
    return value


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(errors="backslashreplace")
    parser = argparse.ArgumentParser(description="One desk for the things only one AI agent can use at a time.")
    sub = parser.add_subparsers(dest="command", metavar="take | give | status | hook")
    p = sub.add_parser("take", help="ask for a thing; asking again renews it")
    p.add_argument("thing", type=thing_name)
    p.add_argument("--who", type=person, required=True)
    p.add_argument("--minutes", type=length, default=DEFAULT_MINUTES)
    p.add_argument("--wait", type=seconds, default=0, metavar="SECONDS", help="keep asking for this long")
    p = sub.add_parser("give", help="give a thing back, or leave its queue")
    p.add_argument("thing", type=thing_name)
    p.add_argument("--who", type=person, required=True)
    sub.add_parser("status", help="who holds what, and who waits")
    p = sub.add_parser("hook", help="for Claude Code: take the thing before a tool runs")
    p.add_argument("thing", type=thing_name)
    p.add_argument("--minutes", type=length, default=DEFAULT_MINUTES)
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    try:
        if args.command == "status":
            print(status())
            return 0
        if args.command == "hook":
            return hook(args.thing, args.minutes)
        if args.command == "give":
            ok, message = give(args.thing, args.who)
        else:
            end = time.monotonic() + args.wait
            ok, message = take(args.thing, args.who, args.minutes)
            while not ok and time.monotonic() < end:
                time.sleep(min(5, max(0.1, end - time.monotonic())))
                ok, message = take(args.thing, args.who, args.minutes)
        print(message)
        return 0 if ok else 1
    except Exception as error:  # any surprise is a no, because Claude Code lets the tool run on exit code 1
        print("the desk could not answer: %s" % (error or type(error).__name__), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
