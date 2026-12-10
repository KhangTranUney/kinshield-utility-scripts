---
name: mobile-technical-discussion
description: Prepare or publish a Confluence mobile sprint technical discussion from Jira tickets.
---

# Mobile technical discussion

Read `sprint`, `date` (YYYY-MM-DD) and one or more `tickets` from `discussion.yaml`. Tickets can be Jira keys, numeric Jira IDs or Jira browse URLs. The Python helper uses the shared repository `.env` and requires PyYAML. Run it from the repository root as `python3 .codex/skills/mobile-technical-discussion/scripts/_discussion.py`.

Each entry under `tickets` defines one section. Put comma-separated tickets in the same entry to share a section, for example `"SAF-9129, SAF-9131"`. The first ticket supplies the section title. Tickets appear on separate lines in the same Tickets cell, with one shared estimate and remark. Duplicate Jira tickets keep their first occurrence. Existing configurations with an explicit `groups` list continue to work with a flat ticket list.

Run the helper with `preview` and present the validated output. Follow the grouping in the user's YAML.

Publish only when the user explicitly requests publication. Run `publish` with the same YAML as the final preview. The helper checks for an existing title in the destination space, creates the page under 7. Meeting Minutes and reads it back to verify parent, sections, Jira macros and formatting. Report the page link and any verification failure. If creation is ambiguous, check for the page before retrying.
