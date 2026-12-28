---
name: new-year-resolutions-brief
description: Annual homelab New Year resolutions brief — uses chuck's generalized memory and interaction themes to suggest 2–3 new habits or hobbies and 1–2 habits to reduce, with privacy-checked public HTML and no PII.
---

# New Year Resolutions Brief

Use this wrapper to run the skill-runner job `new_year_resolutions_brief` for a
privacy-safe annual resolutions brief. Call `mcp_skills.run_skill` with
`name: new_year_resolutions_brief`; scheduled runs pass `user: chuck` and
`publish: true`.

The job reads memory and profile data read-only, generalizes interests and
interaction themes, and suggests 2–3 new habits/hobbies plus 1–2 habits to
stop or reduce. Raw memory/transcript text is not sent to the synthesis model;
only fixed theme labels are used. It refuses service or unconfigured identity
and withholds publication if its privacy check detects identifying or
sensitive information.

The scheduled job runs at 09:30 CT on December 31. Latest and dated pages are
published under `/files/briefs/`; no raw transcript or personal details are
included.
