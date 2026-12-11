### The bot runs as a systemd user unit on Linux

- On Linux with systemd running, `sessionphone bot install`, `bot uninstall`
  and `bot status` now work: the bot is a systemd user unit,
  `~/.config/systemd/user/dev.sessionkit.phone.bot.<agent>.service`, with
  the same interpreter, environment and log files as the macOS launchd job.
- Before, these verbs refused on Linux and the bot ran only in the
  foreground (`sessionphone bot run`). A host with neither launchd nor
  systemd --user still refuses, in one line, exit 2.
