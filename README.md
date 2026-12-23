# AI agent desk: one agent at a time on the browser, the phone or the database

When two AI agents work on one computer, they reach for the same things. One is filling a form in the browser when the other opens a new page in the same tab. This tool works like a front desk that both ask first. The first one gets the browser, the second one is told who has it and until when, and gets its turn next.

It is one Python file. It works with any agent that can run a command, such as Claude Code, Cursor or Codex, and with your own scripts. You need Python 3.8 or later. There is nothing else to install.

## Quick start

On macOS and Linux, write `python3` wherever this page says `python`, also in the instructions and the hook below.

1. Copy `desk.py` to one folder your agents can reach, such as `/tools`. Use its full path in every command.
2. Before an agent uses the browser, it asks:

   ```
   python /tools/desk.py take browser --who "agent 1" --minutes 20
   ```

3. When it has finished, it gives the browser back:

   ```
   python /tools/desk.py give browser --who "agent 1"
   ```

Give each agent its own name in `--who`. Two agents with one name count as one agent, and both are told yes.

`browser` is only a name. Use your own, such as `test-phone`, `staging-db` or `port-3000`, in English letters, numbers, dots, dashes and underscores. Nothing has to be set up first.

## What the second agent sees

```
browser is held by agent 1 until 14:20. You are number 1 in the queue. Do other work and ask again within 3 minutes to keep your place.
```

To see everything at once, run `python /tools/desk.py status`:

```
browser: agent 1 until 14:20; waiting: agent 2
```

## Tell your agents

Put this in the file your agents read at the start, such as `CLAUDE.md` or `AGENTS.md`:

```
At the start, make up a name for yourself that no other agent will have, such as "agent 4821", and keep it.
Before you use the browser, run: python /tools/desk.py take browser --who "<your name>" --minutes 20
Exit code 0 means it is yours. Any other code means do not touch it: do other work and ask again.
Give it back when you finish: python /tools/desk.py give browser --who "<your name>"
```

## Make Claude Code ask every time

An instruction can be forgotten. A hook is a command Claude Code runs by itself before it uses a tool. This one asks the desk before each browser action, and stops the action when another session has the browser. Use the hook or the instruction above for one thing, not both, because the hook has its own name for each session. Copy `desk.py` into `.claude/hooks/` in your project and add this to `.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "mcp__playwright__.*",
        "hooks": [
          {
            "type": "command",
            "command": "python",
            "args": ["${CLAUDE_PROJECT_DIR}/.claude/hooks/desk.py", "hook", "browser"]
          }
        ]
      }
    ]
  }
}
```

Change `mcp__playwright__.*` to the tools you want to guard. Only the tools you name here are stopped, so name every tool that reaches the browser. Each action gives the session 10 more minutes, so the browser is free 10 minutes after its last action. A helper agent inside a session counts as a separate agent.

## The rules it keeps

- **One holder.** If eight agents ask at the same moment, one gets it.
- **First to wait, first served.** When a thing is given back, it is kept for the agent at the front of the queue.
- **A stopped agent does not block the others for long.** Every turn ends, after 10 minutes unless you ask for more, up to 240. An agent that stops asking for 3 minutes loses its place in the queue.
- **Only the holder can give it back.**
- **When in doubt, no.** If the desk's file is damaged, it says so and exits with code 2. It never guesses that a thing is free.

| Exit code | Meaning |
| --- | --- |
| 0 | It is yours |
| 1 | Not now |
| 2 | The desk could not answer, so treat it as not now |

Add `--wait 60` to `take` to keep asking for a minute.

## Limits

- It is an agreement, not a lock on the browser itself. An agent that never asks is not stopped, unless you use the hook.
- The hook needs `python` to start. If Claude Code cannot start it, the action goes ahead. Check it once: hold the browser from a terminal with `take`, then ask Claude Code to open a page.
- It covers one computer and one user account. The list is kept in `.ai-agent-desk` in your home folder. Set `AGENT_DESK_DIR` to keep it somewhere else, but not in a synced or network folder.
- Work that runs longer than the minutes you asked for can overlap with the next agent. Ask for enough, or ask again to get more.
- It goes by the computer's clock. If the clock jumps while something is held, that turn can end early.

## Tests

`python -m unittest discover -s tests`

MIT. See [LICENSE](LICENSE).

Made by [Hardbound Studio](https://hardboundstudio.com/?utm_source=github&utm_medium=readme&utm_campaign=ai-agent-desk), private apps bought once.
