# Local-only fork

This fork of [kinlace/parent-recap](https://github.com/kinlace/parent-recap) (from 0.29.0) keeps the family's data on its own network. Where another document here says otherwise, this one is right.

## What still leaves the network

Only the sign-ins and requests needed to read each Source you connect, to that Source:

| Source | Goes to | What is sent |
| --- | --- | --- |
| Wilma | your school's Wilma | your login; opening a message marks it read |
| WhatsApp | `whatsapp.com`, `whatsapp.net` | the linked-device session, with its delivery receipts |
| Gmail | `imap.gmail.com` | your App Password; read-only |
| MyClub, calendar links | the club's server | the link, with its personal token |
| Eepos, eVaka, Konnect, Social Schools | that service | your login |
| Weekend Picks | `api.hel.fi` | nothing about the family |

Installing also downloads Python, Node and pinned packages (GitHub or Astral, nodejs.org, PyPI, npm). That sends nothing about the family. A link you click in a Brief opens in your browser as any link does.

## What upstream sends, and what happens here

| Upstream | Here |
| --- | --- |
| The messages, filtered, go to Claude, ChatGPT or the maintainers' gateway | Only a model on your own network, through Ollama. Its cloud models are refused |
| The Brief is mailed through the maintainers' gateway, or your Gmail | Saved to `~/ParentRecap/briefs/`; `latest.html` is the newest |
| The installer adds an Agent Connector to Claude Code, Claude Desktop and Codex, through which they can read the messages | Not added; the command is refused |
| A Run Report goes to the maintainers after each run | Never sent, whatever the config says |
| A new release installs itself each evening, and before some `setup` steps | Never: it would replace this fork |
| Optional: Google Calendar, iMessage, Agent Relay, Problem Report, demo | Refused |

## How it's enforced

`local_only.py` adds a Python audit hook when the package is imported, so every way into the program has it. It refuses name lookups and connections to anything but private and Tailscale addresses and the Sources, and refuses to start other programs, `claude`, `codex` and `curl` among them. The two Node programs run with `local_only_guard.cjs`, which holds the Wilma CLI to the Wilmas you signed in to, and the WhatsApp bridge to WhatsApp. No setting turns either off.

It guards against the program's own features and mistakes. It isn't a sandbox against malicious code running as you: for that, add a per-app firewall such as LuLu or Little Snitch.

## Setting it up (Mac)

The setup page only offers cloud AIs, so it's off, and setup is done in Terminal.

1. Install [Ollama](https://ollama.com) and run `ollama pull gemma4:12b-it-qat` (7.2 GB). Another computer on your network can run it: set `llm.local_url`.
2. From your copy of this fork, run `./install.sh`. Don't use `get.sh` or the install line in the README: they install upstream.
3. Write `~/.family/config.yaml`:

   ```yaml
   kids:
     - name: Full name as in Wilma
       everyday_name: First name
   summary_language: en
   wilma: { enabled: true }
   ```

4. `parent-recap setup wilma`, and if you use them `setup myclub`, `setup gmail`, `setup evaka`, `setup eepos`, `setup calendar-link`.
5. `parent-recap doctor`, then `parent-recap run --dry-run`, then `parent-recap schedule install`.

WhatsApp can't be paired yet without the setup page (first improvement below).

## Taking in upstream's changes

`git fetch upstream && git merge upstream/main`, then review the diff for new hosts and programs, and run `pytest tests/integration/test_local_only.py` from `app/`. A new way out is refused until it's added to `local_only.py`.

## Improvements, most useful first

1. **WhatsApp pairing without the setup page.** A `setup whatsapp` step that shows the QR code in Terminal and lists the groups; or a local AI choice on the setup page.
2. **Score local models.** The project ships about 60 eval cases with a made-up family, many in Finnish: `python -m family_brief.eval --backend local --language en`. Pick the model on those numbers, not on its size.
3. **Shorten the prompt for small models.** One long prompt sorts, dates, translates and writes JSON. Splitting it (sort each message, then write) and giving Ollama a JSON schema instead of plain JSON mode should help a 12B model most.
4. **Read the Brief on the phone.** Serve `briefs/` on the home network or Tailscale behind a login, or send a push that says only that it's ready.
5. **Delete old messages.** Raw messages are kept unencrypted with no end date on a family's own computer; only the hosted version deletes after 30 days (`archive.keep_days`). It should apply here too.
6. **Don't mark Wilma messages read**, or say so per message. A parent who relies on Wilma's unread count can miss one the Brief left out.
7. **Offer upstream a "no cloud" option.** Its AI backends already share one interface, so a local one is a small change that would spare this fork most merges.
8. **Upstream: ask before adding the Agent Connector.** Today the installer registers it without a question.
