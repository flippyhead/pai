# Resolver

What I'd actually type → which skill should take it.

| I type | Skill |
|---|---|
| "give me a forum brief" | `copa-forum-brief` |
| "what should I reply to on COPA?" | `copa-forum-brief` |
| "anything worth jumping in on at the forums" | `copa-forum-brief` |
| "find me threads" | `copa-forum-brief` |
| "where should I be visible on the forums" | `copa-forum-brief` |
| "post this to the group" | `post-to-google-group` |
| "send this to SJPA Announcements" | `post-to-google-group` |
| "queue up a post about the runway closure" | `post-to-google-group` |
| *(forwards a NOTAM email)* "members should know about this" | `post-to-google-group` |
| "file this" | `file-it` |
| "put this where it belongs" | `file-it` |
| "where should this go?" | `file-it` |
| "clean up my Downloads folder" | `file-it` |
| "organize these scans" | `file-it` |
| "morning brief" | `morning` |
| "run my morning brief" | `morning` |
| "set up the morning brief for weekdays" | `morning` |
| "/morning" | `morning` |
| "explain my usage" | `explain-usage` |
| "where did my tokens go?" | `explain-usage` |
| "why was that session so expensive" | `explain-usage` |
| "write me a haiku" | `weather-haiku` |
| "haiku about the weather" | `weather-haiku` |
| "which model should I use for COPA Commander?" | `model-radar` ⚠️ |
| "is there anything cheaper than what I'm running?" | `model-radar` ⚠️ |
| "re-check my model choices" | `model-radar` ⚠️ |
| "import my ChatGPT memories" | `import-memory` ⚠️ |
| *(pastes a memory export)* "add these" | `import-memory` ⚠️ |
| "skillify this" | `add-skill` |
| "make this a skill" | `add-skill` |
| "add a skill that…" | `add-skill` |
| "save this as a skill" | `add-skill` |
| "change my file-it skill so…" | `add-skill` |
| "ship this PR" | `pr-ship` |
| "land PR 42" | `pr-ship` |
| "get this PR merged" | `pr-ship` |
| "babysit the PR until CI is green" | `pr-ship` |
| "get me a Lordicon for X" | `lordicon-grab` |
| "find an animated icon for the upload button" | `lordicon-grab` |
| "grab that lordicon" | `lordicon-grab` |
| "write it like me" | `my-writing-style` |
| "in my voice" | `my-writing-style` |
| "draft a reply to this for me" | `my-writing-style` |
| "text Julia that…" | `my-writing-style` |
| "does this sound like me?" | `my-writing-style` |
| "write the board update" | `my-writing-style` |
| "reply in the board thread" | `my-writing-style` |
| "update my branch" | `update-branch` |
| "rebase this on main" | `update-branch` |
| "bring this branch up to date" | `update-branch` |
| "watch my PRs" | `pr-watch` |
| "keep checking my pull requests" | `pr-watch` |
| "auto-review my PRs until I say stop" | `pr-watch` |
| "stop watching PRs" | `pr-watch` |
| "PR watch status" | `pr-watch` |
| "sign this" | `sign-document` |
| "sign this PDF for me" | `sign-document` |
| "initial these pages" | `sign-document` |
| "fill in and sign this form" | `sign-document` |
| "add my signature" | `sign-document` |
| "get this signed" | `sign-document` |

⚠️ = the phrase is real, but the skill's own `description:` doesn't contain
anything like it, so the router won't match. See the audit below.
