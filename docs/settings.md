# Settings

Every key sessionphone reads: its name, type, default and what it does.

- **The bot reads its `DC_*` settings from its environment.**
  `sessionphone bot install` copies each `DC_*` set in your shell into the
  bot's launchd job, and the bot reads them once, when it starts. To change
  one, set it in your shell and run `sessionphone bot install` again.
- **`bot install` remembers them in the phone tool's host settings file,
  `~/.sessionkit/phone/settings/phone.json`.** Once the job is loaded, it
  saves each `DC_*` and `SESSIONPHONE_ROOT` your shell gave, under
  `bots.<agent>`, so a later install from an empty shell installs the same
  job. See [What bot install remembers][what-bot-install-remembers].
- **There is no seat or agent override.** One bot has one set of `DC_*`, the
  set its job was installed with. The three download keys go further: they
  are read from the host settings file alone, never from any shell. See
  [Host-only keys][host-only-keys]. The kit's guide to the cascade is
  [the kit's settings guide][kit-settings], `docs/settings.md` in the
  sessionkit repo.
- **A separate Claude profile rides along.** When the installing shell's
  `CLAUDE_CONFIG_DIR` names a profile other than `~/.claude`, the job carries
  it: on the mail drop, a seat's live session is found in that profile's
  `sessions/`, and without it the bot's mail reached no session. It comes
  from the shell on each install and is not remembered in `phone.json`.
- **sessionmail's mail-route settings ride along.** `bot install` also
  carries six `SESSIONMAIL_*` keys, which say how the bot's mail travels.
  They are sessionmail's, not sessionphone's. See [Mail route][mail-route].
- **Recording is the exception: it lives in a file.** The `record*` keys are
  read from ears' `ears.json`, which the bot follows while it runs. See
  [Recording][recording].
- **`PIP_CHAT_<NAME>` is a deprecated alias** for each `DC_<NAME>`. It is
  still read, with a warning on stderr. Rename it.
- **An empty value counts as unset.**

Where each piece lives, and what it is for, is on the
[Configuration][configuration] page.

The keys, by what they set:

- [Identity and mail][identity-and-mail]
- [Host-only keys][host-only-keys]
- [Mail route][mail-route]
- [Paths][paths]
- [Chat][chat]
- [Calls][calls]
- [Hearing][hearing]
- [Voice][voice]
- [Recording][recording]
- [The web call][the-web-call]
- [The dc-* tools][the-dc-tools]
- [Read from the environment only][read-from-the-environment-only]

`<root>` is the bot's root: `DC_ROOT`, else `SESSIONPHONE_ROOT`, else the
root `bot install` keeps in `phone.json` (below), else `~/.sessionkit/phone/state`.
Until a Mac's old root is moved, that last default is the old `~/.sessionphone`
when it is the only one there, and every verb says so on stderr:
[`sessionphone bot migrate`](../README.md#moving-the-root-with-bot-migrate)
moves it.
`<home>` is the bot's home: `<root>` itself for the default profile, and
`<root>/<profile>` for a bot run with `DC_PROFILE` (see
[Two profiles on one root](#two-profiles-on-one-root)).
`<agent>` is `DC_AGENT` as below. `<Name>` is the name the bot greets by:
`DC_AGENT_NAME`, else `DC_NAME`, else the account's display name (the name
`setup --name` gave it), else `<agent>`, capitalised.

## Identity and mail

| Key | Type | Default | What it does |
| --- | --- | --- | --- |
| `DC_AGENT` | name | as **Which bot** below, for `bot install`, `bot run` and the `dc-*` tools alike | who the bot speaks for, in lower case. It names the launchd job |
| `DC_AGENT_NAME` | text | `<agent>`, capitalised | the name in the mail's From. Set, it is also the name in the greetings; unset, they use the display name |
| `DC_NAME` | text | `<agent>`, title-cased, unless the account has a name set by hand | the bot's Delta Chat display name, the name people see. The bot sets it at its start and writes the saved invite again, so `invite` and `qr` show it. Unset, it is the agent's name over an empty name or the name of the agent the bot is or replaced (`--replace`); any other name was set by hand and is kept. See [The bot's name][bots-name] in the README |
| `DC_HOST` | host | sessionmail's host: `SESSIONMAIL_HOST`, else the `host` in sessionmail's `mail.json`, else the first part of this machine's name | the domain the default addresses are built on. The bot refuses to start when it is unset and that host is empty or `localhost` |
| `DC_ADDR` | address | `<agent>-chat@<host>` | the bot's own From seat. Its local part is the seat the key signs as. Do not set it to the agent's box: the signer and the From would be different seats, and the bot refuses |
| `DC_MAILTO` | box | `<agent>` (bare) | where Delta text goes: the agent's box, where chat and call turns are mailed. A bare name is a box on this host (sessionmail adds the host, so it survives a rename); `box@host` is kept as given, for a box on another host |
| `DC_MESSAGE` | path | `message` on `PATH` | sessionmail's `message` binary. `bot install` pins it to an absolute path: launchd's `PATH` is short |
| `DC_SIGNER_SOCK` | path | `SEAT_SOCKET` from `message seat agent --install` | the socket of the seat's key agent. Unset on the mail drop, the bot does not sign. When it signs (an MTA, or `--registry`) with neither `DC_SIGNER_*` set, `bot install` runs that command and uses what it prints (saved only with `--registry`); a sessionmail without `Capability: install` refuses instead |
| `DC_SIGNER_PUB` | path | `SEAT_PUB` from `message seat agent --install` | the seat's `.pub`, or a copy kept apart from the key. Set both `DC_SIGNER_*` to use a seat agent you run yourself |
| `DC_BOT_BOX` | path | the box `message path <agent>-chat` names | the bot's own mailbox, which it reads for mail into a call. Unset, sessionmail says where it is; with no such box the bot reads no mail into calls and makes none |
| `DC_SAY` | command | this install's `dc-say`, by its absolute path (the bare `dc-say` when it has none) | the reply command a bridged mail suggests. Set, it is used exactly as given |

## What bot install remembers

The file is `~/.sessionkit/phone/settings/phone.json`: the host layer of the
tool `phone`, in the kit's `phone` package. It is written 0600, in a folder
made 0700, and only after the job is loaded, so a refused or failed install
leaves the last settings that worked.

```json
{"bots": {"ada": {"DC_HOST": "mac.example.net", "DC_VOICE": "af_sky"}}}
```

- **One map per bot**, keyed by the setting's own variable name.
- **Each value resolves in the family's order:** your shell, then the file,
  then the default. An empty value in your shell is no value.
- **A value your shell gives is saved**, and replaces the saved one. The
  `settings:` block says `this shell (saved; was ...)`.
- **What is never saved:** `DC_AGENT` (it is the map's key), `DC_CALLERS`,
  a `DC_MESSAGE` pinned from your `PATH`, a `DC_EARS_SRC` found from the ears
  uv tool, and sessionmail's mail-route settings (below).
- **`bot install --forget KEY`** drops a saved value, for this run and every
  later one. It is repeatable.
- **Which bot:** `DC_AGENT`, else the seat sessionmail says the installing
  session has (`message subscription list`), when a later session can be
  started as it, else the one bot the file records, else the harness
  vendor's word (`session agent default`, from sessiontools 0.3.1), else
  `claude`. A session id or a `+` address never names the bot, so a plain
  `claude` or a task seat (whose `CLAUDE_CODE_AGENT` is a role) gets the
  recorded bot, else that same default. Only when sessionmail gives no
  answer is `CLAUDE_CODE_AGENT` taken instead. With two or more recorded
  and no name in your shell, install refuses (exit 2) and names them.
- **One bot to a root:** a root is one Delta Chat account. When the files
  record another bot whose root (`DC_ROOT`, else `SESSIONPHONE_ROOT`, else
  `~/.sessionkit/phone/state`) or account folder (`DC_ACCOUNTS`, else
  `<root>/accounts`) is this bot's, install refuses (exit 2, writing
  nothing) and names it. **`bot install --replace NAME`** retires it: its
  launchd job is booted out and its plist removed, before the new job is
  started, and `phone.json` forgets it once the new job is loaded. It is
  repeatable. A `--replace` of this bot itself, of a bot on another root, or
  of one a drop-in records or a `_locked` path holds, is refused. If launchd
  still lists the old job after its bootout, the new job is not started
  (exit 1): run install again.
- **Drop-ins:** `phone.d/*.json` beside the file are read after it, in name
  order, a later file winning. Install never writes them. A value your shell
  gives for a key a drop-in sets is used for that run and not saved.
- **`_locked`**, in any of the files, is a list of dotted paths
  (`bots.<agent>.<KEY>`, or `bots.<agent>`). A locked key is ignored in every
  file read after it, and install refuses a different value from your shell.
- **Refused (exit 2, writing nothing):** a file that cannot be read or is not
  this shape, and a saved `DC_SIGNER_SOCK` or `DC_SIGNER_PUB` whose path is
  gone. Give it again in your shell, or `--forget` it. When your sessionmail
  has `Capability: install` and your shell sets no `DC_SIGNER_*`, the refusal
  also names `--forget DC_SIGNER_SOCK --forget DC_SIGNER_PUB`: with neither
  saved, install runs `message seat agent --install` itself. A lock on a key no
  file gives a value still holds: the bot takes its default, and install
  refuses a value from your shell.
- **Not saved after all:** if the file cannot be written once the job is
  loaded, install still prints every line, with `(NOT saved)` in the
  `settings:` header, then says why and exits 1. The bot is running; the next
  install will not remember this run's values.

### Who else reads it

Install is not the only reader. Each of these takes the same order (your
shell, then the file, then the default) and says which it took:

- **`bot status` and `bot uninstall`** act on the bot install would pick,
  asking sessionmail for the session's seat as install does.
  When your shell names none, a `bot:` line says which, and where from. A name in your
  shell is taken before any file is read, so `DC_AGENT=NAME sessionphone bot
  uninstall` works past a file that cannot be read. With no name in your
  shell, a file that cannot be read, or two bots recorded, refuses (exit 2).
- **`bot run`** runs the bot install would pick, in the foreground, and
  says which with a `bot:` line when your shell names none.
- **The `dc-*` tools** (`bin/dc-env`) and the bot's own settings module
  (`bridge/dc_env.py`) pick the same bot. With no `DC_AGENT` in your shell,
  each tool says which on stderr (`dc-say: bot ada (...)`). The bot's
  launchd job always carries `DC_AGENT`, so the bot never asks.
- **The root** (`SESSIONPHONE_ROOT`), for every verb and the `dc-*` tools:
  your shell's, else the one the file keeps for the bot install would pick,
  else `~/.sessionkit/phone/state`. sessionmail is asked only when the file
  records a bot, since with none the name changes nothing. A lock is not enforced
  here: only install, which writes, refuses a value your shell gives.

## Host-only keys

The bot's download policy: the largest file it downloads and passes on by
itself, the kinds it passes on, and the folder it saves them to. These
three keys are read from `phone.json` and its `phone.d/*.json` drop-ins
alone, under `bots.<agent>`, and never from the environment.

| Key | Value (a JSON string) | Default (key absent) | What it does |
| --- | --- | --- | --- |
| `download_limit` | bytes, decimal digits; `"0"` for no limit | `"16000000"` (16 MB) | the largest file passed on without being asked. Delta Chat is told it too, so a big encrypted file sent in two parts stays on the server |
| `download_types` | kinds, comma-separated: `image`, `sticker`, `voice`, `audio`, `video`, `file`, `webxdc`, `vcard`; or `"none"` | every kind | the kinds passed on without being asked. `image` covers GIFs; `file` is any other file. A kind is judged by what Delta Chat says the message is, never by the MIME type the sender gave |
| `save_dir` | an absolute path, `~` allowed | `<home>/attachments` | where a passed-on file is copied, as `chat-<chat id>/<msg id>-<NAME>`; a stranger's under `untrusted/chat-<chat id>/` |

```json
{"bots": {"ada": {"DC_HOST": "mac.example.net",
                  "download_limit": "16000000",
                  "download_types": "image,voice,file",
                  "save_dir": "~/ada-files"}},
 "_locked": ["bots.ada.download_limit"]}
```

- **Host-only: an agent may not change them.** No shell sets them, an
  agent's included: a `DC_DOWNLOAD_LIMIT`, or a `download_limit` in the
  environment, does nothing. No agent, seat or session settings layer is
  read for them. Whoever can write `phone.json` can change them, as for
  every key in that file. This holds until the kit's settings let a host
  mark a key that an agent may change.
- **The names are plain snake_case, never `DC_*`.** A `DC_*` name is an
  environment setting that `bot install` carries from the shell into the
  job. These keys are never carried, and install no longer prints them as
  `ignored`.
- **Every value is a JSON string**, as for every key in the file:
  `"16000000"`, not `16000000`. A number or a list makes the whole file a
  shape error, which install refuses (exit 2). The bot itself logs it and
  runs on the three defaults.
- **`bot install --set KEY=VALUE`** writes one of the three into
  `phone.json` under this bot's map, keeping its other keys. It is
  repeatable, and checked before anything is written: a bad value, or a key
  a file's `_locked` holds at another value, is refused (exit 2, writing
  nothing), naming the file. A hand-written value is kept across installs.
- **`_locked`** holds them as it holds any key: a drop-in read after the
  lock cannot change a locked key, and `--set` cannot either. A lock cannot
  stop an edit to `phone.json` itself.
- **A value the bot cannot use takes its default, alone**: a limit that is
  not decimal digits, an empty `download_types` or one that names no known
  kind, or a `save_dir` that is not absolute. An unknown kind among known
  ones is dropped and the rest are kept. Each is logged at start, naming the
  file and the key. A setting never stops the bot.
- **Read once, at start.** The bot logs one line, `download policy: limit
  16000000 (16 MB) (the default), types all (the default), save_dir ...`,
  and `sessionphone bot status` prints one line for each key, with the file
  that set it or `the default`. Restart the bot after a change (`bot
  install` does).
- **The schema.** `bot install` installs the package's JSON Schema for the
  file beside it, as `.phone.schema.json`. The package owns that copy:
  never edit it.
- **A kind that is off is not saved or passed on.** Delta Chat cannot tell a
  file's kind before it downloads it, so the account may already hold its
  bytes. The agent is mailed a `[partial, not downloaded yet ...]` line
  with the reason and `dc-fetch N`. See the README's
  [agent contract](../README.md#the-agent-contract-what-reaches-your-agent-and-how).

## Mail route

These are sessionmail's own settings. sessionphone does not read most of
them: `bot install` carries each one your shell sets into the job, so the
bot's `message send` sees them. To change one, set it and run `bot install`
again. No other `SESSIONMAIL_*` is carried, and neither is the old
`SESSION_MAIL_*` spelling.

`bot install` does not save them in `phone.json`: sessionmail keeps them in
its own `~/.sessionkit/mail/settings/mail.json` (`sendmail`, `root`, `host`,
`postfix.relay_domain`). Install asks the installed sessionmail whether it
reads that file. For each one your shell set, its `settings:` block names the
`mail.json` key to write, or says that this sessionmail reads it from the
environment only. `SESSIONMAIL_HOME` has no key: export it again at each
install.

| Key | Default | What it does |
| --- | --- | --- |
| `SESSIONMAIL_SENDMAIL` | unset: the `sendmail` key in sessionmail's `mail.json` (a key named `carrier` is not read), else sessionmail's own default (`drop` today); a sessionmail that reads the environment only uses `/usr/sbin/sendmail` | the carrier, which also decides whether the bot signs ([Bot mail signing][bot-mail-signing]). `drop` writes straight into this host's mailboxes, with no MTA. A Mac with no postfix needs `drop` |
| `SESSIONMAIL_ORIGIN` | unset | the domain postfix appends to a bare address. NOT carried into the job: the reader verifies against its own, so set it in sessionmail's settings key `postfix.origin` |
| `SESSIONMAIL_RELAY_DOMAIN` | unset | the relay for general delivery |
| `SESSIONMAIL_HOME` | unset | this host's seat-files root |
| `SESSIONMAIL_ROOT` | unset: the `root` in sessionmail's `mail.json`, else sessionmail's default | the mail root, the folder sessionmail keeps its boxes under (sessionmail 0.3.3; before, it named the boxes folder itself). sessionphone never reads it: it carries it to `message`, and asks `message path` for every box |
| `SESSIONMAIL_HOST` | the `host` in sessionmail's `mail.json`, else this machine's short name | the sender's host, and the host of the bot's Message-IDs. sessionphone reads it too |

The defaults are sessionmail's; its own docs are the authority on them.

sessionphone never opens `mail.json` itself. When the job carries no
`SESSIONMAIL_HOST` or `SESSIONMAIL_SENDMAIL`, the bot asks its own `message`
(the sessionmail it sends with) what it reads, once at start, and names the
answer on its start line in `bot.log`: `ids at <host>, from <where>` and
`carrier <carrier> (<where>)`. `bot install`'s `mail:` line names the same
carrier. A change in `mail.json` reaches the bot at its next start.

## Paths

Each one is a path, and each defaults to a place under `<home>`, except the
root itself, `DC_VOICES`, which every profile shares under `<root>`, and
`DC_LOG`, which is in the bot's own log folder, out of the root.

| Key | Default | What it holds |
| --- | --- | --- |
| `SESSIONPHONE_ROOT` | the root `bot install` keeps, else `~/.sessionkit/phone/state` | the root, for every verb and the bot |
| `DC_ROOT` | `SESSIONPHONE_ROOT`'s root | the bot's root, when it differs |
| `DC_ACCOUNTS` | `<home>/accounts` | the Delta Chat account and its keys |
| `DC_OUTBOX` | `<home>/outbox` | the jobs the `dc-*` tools leave for the bot |
| `DC_ACKS` | `<home>/acks` | where the tools wait for the bot's answer to a job |
| `DC_LOG` | `~/.sessionkit/phone/log/<agent>/bot.log`, or `<agent>/<profile>/bot.log` for a named profile | the bot's log |
| `DC_SEEN` | `<home>/bridged-ids.txt` | the message ids already mailed, so a restart never mails one again |
| `DC_UNDELIVERED` | `<home>/undelivered` | agent mail that failed to send, waiting for a retry |
| `DC_CALLERS_FILE` | `<home>/callers.txt` | who may ring the bot: one `ADDR  key:FPR` line per caller, bound to a key |
| `DC_CHANNELS_FILE` | `<home>/channels.txt` | where the bot may send; an address is bound to a key (`NAME ADDR key:FPR`) |
| `DC_GUESTS` | `<home>/call-guests.txt` | who may mail into a call |
| `DC_VOICES` | `<root>/voices.json` | which voice reads each sender's mail into a call |
| `DC_CALLS_DIR` | `<home>/calls` | one directory per call |
| `DC_LIVE` | `<home>/call-live.json` | the live call's state |
| `DC_PID_FILE` | `<home>/bot.pid` | the running bot's pid, start time, command line and root, written once it holds the account and removed at its clean exit. `dc-live` reads it to know the bot is running |
| `DC_EARS_SOCK` | `<home>/call-ears.sock` | the socket the ears open a call on. The bot serves the call's audio there at every setting, not only with `DC_EARS=1`. Linked under `~/.sessionkit/phone/run/` (see Calls) |
| `DC_MOUTH_SOCK` | `<home>/call-mouth.sock` | the socket the mouth speaks into a call on. Linked under `~/.sessionkit/phone/run/` (see Calls) |
| `DC_INVITE` | unset | a file the bot writes its live invite link to at start |
| `DC_PROFILE` | unset | a second profile's name, such as `public`. Everything per-account then goes under `<root>/<profile>/`, its home |
| `DC_OUTBOX_PUBLIC` | `<root>/public/outbox` | the public profile's outbox, read by `sessionphone channels`. Its list sits beside it |

### Two profiles on one root

One root can run two bots, each its own Delta Chat account: the default
profile, and a named one (`DC_PROFILE=public`). Chat ids belong to one
account (chat 12 on one is another chat on the other), so each bot keeps
everything about its account in its own home: the default profile in
`<root>`, a named one in `<root>/<profile>/`. That is its channels list,
callers, outbox, seen ids, acks, undelivered mail, calls, live call,
sockets and (with no `DC_ACCOUNTS`) its account. Its logs are in its own
folder too, out of the root: `~/.sessionkit/phone/log/<agent>/<profile>/`.
A named profile with no
`callers.txt` of its own refuses every call and says so at start, naming
the file. An explicit `DC_<NAME>` still wins.

The bot refuses to start (exit 2, one line naming the path and the fix) when:

- a named profile's channels list or callers file is the default
  profile's own (`<root>/channels.txt`, `<root>/callers.txt`), say by a
  `DC_CHANNELS_FILE` pointing there. The files are compared by real path,
  so a link to the root's file, or a profile folder that links to the root,
  counts too. `bot install` refuses the same job first (exit 2, the same
  line), before it writes or loads anything;
- another bot already runs on the same home: each bot holds
  `<home>/.bot.lock` while it runs, and the refusal names the holder's pid;
- its outbox holds jobs older than `DC_OUTBOX_STALE_S`, queued while no bot
  read it. The line gives the count, the oldest one's age and how to drop
  them (`rm`) or send them (`touch`, then start again).

`bot install` counts two profiles on one root as two homes, so they are not
rivals; two bots on one home still are.

`bot status` on a named profile's job reads that profile's own log,
`~/.sessionkit/phone/log/<agent>/<profile>/bot.log`, so its `last:` line
quotes a refusal and its fix. Both of a profile's logs are in that folder,
never the default profile's.

### A profile's own callers file and list

- **Each profile reads its own copy.** A named profile reads
  `<root>/<profile>/callers.txt`, a separate file. Once it has one, an edit
  to `<root>/callers.txt` no longer reaches it, and the reverse.
- **Edit a profile's file with the profile named,** so the callers verbs
  reach its file and not the root's:

  ```bash
  DC_PROFILE=<profile> sessionphone callers add ADDR --key FPR
  ```

- **To start a profile with the default profile's callers, copy the file.**
  A callers line names a caller and a key, which mean the same on every
  account. `-p` keeps its mode, 0600 as sessionphone writes it. Keep it
  0600: README.md, "Before you upgrade, check each list" under Callers,
  says why:

  ```bash
  cp -p <root>/callers.txt <root>/<profile>/callers.txt
  ```

- **Never copy a channels list that has `chat:N` lines.** A chat id belongs
  to one account; on the profile's account the same number is another chat.
  Build the profile's list with the profile named:

  ```bash
  DC_PROFILE=<profile> sessionphone channels seed
  ```

- Then list each further channel:

  ```bash
  DC_PROFILE=<profile> sessionphone channels add NAME TARGET
  ```

- **Moving a profile off the root's files** (it ran on them before each
  profile kept its own, and now refuses to start): make the callers copy
  first, then drop `DC_CALLERS_FILE`. With the setting gone and no copy, the
  bot starts but refuses every call.
- **A job `bot install` made:** it keeps the settings it was given, so
  forget the setting, unset in the shell. Name the profile's bot with
  `DC_AGENT`: install keeps its `DC_PROFILE`, and with no name install may
  pick the other bot on the root.

  ```bash
  DC_AGENT=<agent> sessionphone bot install --forget DC_CALLERS_FILE
  ```

- **A launchd job written by hand:** remove the setting from the job's
  environment and load it again.
- `DC_CHANNELS_FILE` is dropped the same way, then the list is built as
  above.

## Chat

| Key | Type | Default | What it does |
| --- | --- | --- | --- |
| `DC_ACCEPT_REQUESTS` | `on`/`off` | `off` | accept a stranger's contact request. Off, it is mailed in as a flagged notice and never answered |
| `DC_IMAGE_TEXT` | `on`/`off` | `on` | read the text in a posted image (macOS Vision) and mail it with the image, fenced as untrusted |
| `DC_XDC_IN` | path | unset | a file each app tap is written to, one JSON line each. Unset, each tap is mailed |
| `DC_XDC_RT_IN` | path | unset | a file for an app's realtime data. Unset, the data is counted and dropped. Never the same file as `DC_XDC_IN` |
| `DC_XDC_MATCH` | `key=value,...` | unset | only a JSON payload that matches ANY listed pair is a tap. Values compare as strings |
| `DC_XDC_FEED_CHATS` | chat ids, comma-separated | none | the chats the heard log may be read out into. List only your own 1:1 chat |
| `DC_XDC_FEEDS_MAX` | number | `2` | how many feeds may run at once |
| `DC_OUTBOX_STALE_S` | seconds | `3600` | a job older than this in the outbox when the bot starts makes it refuse to start, so a backlog is never sent late without a person's word |

## Calls

| Key | Type | Default | What it does |
| --- | --- | --- | --- |
| `DC_CALLS` | `on`/`off` | `on` | answer and place calls. Off, the bot is chat only and needs no media pack |
| `DC_ANSWER` | `auto`/`ring` | `auto` | `auto` answers at once. `ring` mails the agent and waits for `dc-answer`; with no answer, it answers as voicemail |
| `DC_RING_WAIT` | seconds | `25` | how long `ring` waits for the agent |
| `DC_GREETING` | text | `<Name> here. Go ahead.` | said when a call is answered |
| `DC_GREETING_OUT` | text | `Hi, <Name> here, ringing you back.` | said when the bot's own call is answered |
| `DC_GREETING_VOICEMAIL` | text | `<Name> can't pick up right now. Leave a message and it reaches <Name> as mail.` | said when a call goes to voicemail |
| `DC_NO_REPLY_S` | seconds | `0` (off) | after this long with no reply to a turn, say the holding line, once |
| `DC_HOLDING_LINE` | text | `I heard you, give me a moment.` | the holding line |
| `DC_FLOOR_GAP` | seconds | `0.8` | a reply (a `dc-say`, a mail into the call, a mouth line) does not start while the caller is speaking: it waits until the caller has been quiet this long. `0` turns it off |
| `DC_FLOOR_CAP` | seconds | `6` | how long a reply waits for that quiet on the voice detector alone. Past it, the reply plays anyway, so noise on the line cannot silence the agent, unless the caller's words are still arriving: while words of theirs reached the call's transcript in the last 5 seconds (chunk transcripts that are words, not an echo or a `[COUGH]`; with ears, its finals), the reply keeps waiting for the quiet. Without the ears leg, words arrive about a second after each pause of 0.35 seconds, so a caller who talks for more than about 4 seconds without such a pause can still be talked over at the cap |
| `DC_FIRST_CALL_WAIT` | `on`/`off` | `on` | while the speech models are still downloading, a call hears a line saying so, then the music file, until it can hear. Off, that first call is silent until the models are in |
| `DC_WAIT_MUSIC` | path | `<root>/wait-music.opus` | the music for that wait: any audio file the bot can decode. Missing or unreadable, the line repeats every 20 s with the download's progress instead |
| `DC_HOLD_TURN` | `1`/`0` | `1` | keep a turn open while the caller is still speaking. `0` lets a turn go out while they talk on |
| `DC_PREVIEWS` | `1`/`0` | `0` | mail the turn so far as a preview while the caller speaks. Needs ears |
| `DC_BARGE_IN` | `1`/`0` | `1` | stop speaking when the caller talks over the bot: once their words are heard, the line playing is cut. A short murmur such as "yeah" does not cut, though "stop" or "wait" does. Words that sound like the bot's own voice coming back do not cut either. `0` turns it off. Does nothing with `DC_EARS=1` |
| `DC_BARGE_IN_KEEP_TEXT` | `1`/`0` | `1` | on a cut, post the unspoken rest into the chat as text |
| `DC_HEARD` | `1`/`on`/`true`/`yes` | off | write a call's words into VoiceMode's heard log, for the chats `DC_HEARD_CHATS` lists |
| `DC_HEARD_CHATS` | chat ids, comma-separated | none | the chats whose calls may write the heard log |
| `DC_HEARD_PY` | path | `~/.voicemode/bin/voicemode-heard-hook` | the hook that writes the heard log |
| `DC_STUN_RTO` | seconds | `2.0` | the STUN retry timeout. A public relay's round trip needs more than the library's own 0.5 |
| `DC_ANSWER_DTLS` | `passive` / empty | empty | `passive` answers an incoming call as the DTLS server (`a=setup:passive`). Empty keeps the library's choice, the DTLS client. Set it when incoming calls reach ICE but never connect, as with a caller whose answer the library cannot reach as client |

`DC_BARGE_IN` and `DC_BARGE_IN_KEEP_TEXT` have no `PIP_CHAT_` alias.

## Hearing

| Key | Type | Default | What it does |
| --- | --- | --- | --- |
| `DC_STT_URL` | URL | `mlx-audio+http://127.0.0.1:8890/v1/audio/transcriptions` | the speech-to-text server for voice notes and calls. Any OpenAI-compatible `/v1/audio/transcriptions` |
| `DC_STT_MODEL` | text | unset: suits the URL's kind | the model asked for. `bot install` refuses a URL of unknown kind without it |
| `DC_EARS` | `1`/`0` | `0` | hear calls through ears, in the bot's own process, instead of chunks. The ears on `DC_EARS_SOCK` get the call either way. With it, `DC_BARGE_IN` does nothing: only the mouth cuts a line |
| `DC_EARS_BACKEND` | `auto`/`apple`/`nemotron`/`whisper` | `auto` | the ears' recogniser |
| `DC_EARS_TURNS` | `silence`/`smart` | `silence` | how the ears decide a turn has ended |
| `DC_EARS_SRC` | path | set by `bot install` when ears is a uv tool | where the bot imports ears from |

## Voice

| Key | Type | Default | What it does |
| --- | --- | --- | --- |
| `DC_VOICE` | voice | `af_sky` | the bot's voice: a Kokoro id, or a clone directory under `DC_VOICES_ROOT`. Unset, `bot install` and `bot status` say on their `speaking:` line that the bot speaks in the default, which on a shared Mac may be another agent's voice |
| `DC_VOICES_ROOT` | path | `~/.voicemode/voices` | where clone voices live |
| `DC_TTS` | `auto`/`server`/`apple` | `auto` | `auto` uses the speech server when it answers, else macOS `say`; on Linux, `apple` and the fallback speak by `espeak-ng` (or `piper`), through `ffmpeg` |
| `DC_KOKORO_URL` | URL | `http://127.0.0.1:8890/v1/audio/speech` | the server for a Kokoro voice |
| `DC_KOKORO_MODEL` | text | `mlx-community/Kokoro-82M-bf16` | the Kokoro model |
| `DC_TTS_URL` | URL | `http://127.0.0.1:8890/v1/audio/speech` | the server for a clone voice |
| `DC_TTS_MODEL` | text | `mlx-community/Qwen3-TTS-12Hz-1.7B-Base-bf16` | the clone model |
| `DC_APPLE_VOICE` | text | the system voice | the voice macOS `say` uses |
| `DC_PIPER_MODEL` | path | none | Linux only: the `.onnx` voice model `piper` speaks with; without it, `piper` is not used |
| `DC_FFMPEG` | path | `ffmpeg` on `PATH`, else the Homebrew paths | the `ffmpeg` binary |

## Recording

These are ears' keys, shared with the microphone. The bot reads them from
the first layer that is set: its own `--record`/`--no-record`, then the
environment, then `ears.json` (`$EARS_CONF`, else
`~/.sessionkit/voice/settings/ears.json`), then the default. `bot install`
does not carry `EARS_*`, `EARS_CONF` included, so a bot under launchd skips
the environment and reads `~/.sessionkit/voice/settings/ears.json`.

| `ears.json` key | Environment | Type | Default | What it does |
| --- | --- | --- | --- | --- |
| `record` | `EARS_RECORD` | boolean | `false` | keep each call's audio. An invalid value keeps nothing |
| `record_days` | `EARS_RECORD_DAYS` | whole number | `7` | how many days kept audio stays. `0` keeps it for good |
| `record_notice` | `EARS_RECORD_NOTICE` | boolean | `true` | post a line in the call's chat saying whether it is kept |
| `record_spoken_notice` | `EARS_RECORD_SPOKEN_NOTICE` | boolean | `true` | on a kept call, say so before the greeting |

In the file the values are JSON booleans and integers. In the environment,
`1`, `true`, `on`, `0`, `false` or `off`, in any case.

## The web call

`sessionphone web` reads its own shell, not the bot's job. Each of these is
also a flag, and the flag wins.

| Key | Flag | Default | What it does |
| --- | --- | --- | --- |
| `DC_MAILTO` | `--mail-to` | the bare `<DC_AGENT>`; with neither set, `--legs` is refused | the seat each finished turn is mailed to, with `--legs` |
| `DC_CALLER_NAME` | `--caller-name` | `owner` | the caller's name, and a new passkey's label. It grants nothing |
| `EARS_HEARD_DIR` | `--heard-dir` | `$VOICEMODE_BASE_DIR/logs/conversations`, else `~/.voicemode/logs/conversations` | the heard log the turns are read from |
| `SESSIONPHONE_ROOT` | `--root` | `~/.sessionkit/phone/state` | the root. The web state goes in its `web/` |

## The dc-* tools

The `dc-*` tools run in your own shell, not the bot's job, and read these
from it. They also read the paths above (`DC_ROOT`, `DC_OUTBOX`, `DC_LOG`,
and so on), to find the bot's root. With no `DC_AGENT`, or neither
`DC_ROOT` nor `SESSIONPHONE_ROOT` set, they ask the package which bot
`bot install` would pick and the root it keeps for it, so they and the bot
read one name and one root. If that question fails, they use `claude` and
`~/.sessionkit/phone/state`, and say so.

| Key | Type | Default | What it does |
| --- | --- | --- | --- |
| `DC_TAKEN_WAIT` | seconds | `10` | how long a tool waits for the bot to take its job. `0` does not wait, except for a job the bot gates, which is always waited for |
| `DC_XDC_SUMMARY` | text | unset | `dc-xdc-update`: the short text shown beside the app's icon in the chat |
| `DC_WEB_OUT` | path | `<root>/calllog.html` | `dc-log-web`: the page it writes |
| `DC_WEB_LINES` | number | `120` | `dc-log-web`: how many log lines the page shows |
| `DC_PYTHON` | path | set by the console script | the Python a tool runs its package code on. Each `dc-*` command an install puts on the PATH is a console script that sets it to its own interpreter, the one that holds sessionphone, then runs the tool. A checkout's `.venv` comes first, so a tool run from a checkout's `bin/` ignores it. You do not set it |
| `DC_BOT` | text | unset | deprecated and ignored. `dc-live` once searched every process's command line for it; it now reads the bot's pid file (`DC_PID_FILE`). When it is set, `dc-live` says on stderr that it is ignored |

## Read from the environment only

These are read from the process's own environment. `bot install` does not
carry them.

| Key | Default | What it does |
| --- | --- | --- |
| `SESSION_MAIL_HOST` | this machine's short name | the old spelling of `SESSIONMAIL_HOST`, read after it. Not carried, so a bot under launchd never sees it |
| `EARS_CONF` | `~/.sessionkit/voice/settings/ears.json` | the ears settings file. Not carried, so a bot under launchd reads `~/.sessionkit/voice/settings/ears.json` |
| `ECHO_SPOOL` | `~/.voicemode/playout.jsonl` | where any process may say it is about to play audio, so a call drops it as echo |
| `ECHO_VOICEMODE_EVENTS` | `~/.voicemode/logs/events` | VoiceMode's event log, read for the same reason |

[kit-settings]: https://github.com/sessionkit/sessionkit/blob/HEAD/docs/settings.md
[configuration]: configuration.md
[recording]: #recording
[identity-and-mail]: #identity-and-mail
[paths]: #paths
[chat]: #chat
[calls]: #calls
[hearing]: #hearing
[voice]: #voice
[the-web-call]: #the-web-call
[mail-route]: #mail-route
[what-bot-install-remembers]: #what-bot-install-remembers
[host-only-keys]: #host-only-keys
[the-dc-tools]: #the-dc--tools
[read-from-the-environment-only]: #read-from-the-environment-only
[bot-mail-signing]: bot-mail-signing.md
[bots-name]: ../README.md#the-bots-name
