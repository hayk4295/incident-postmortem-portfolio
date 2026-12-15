# Incident Postmortem Portfolio

Generate a shareable, blameless Markdown postmortem or a JSON report from a
local incident draft. This is a retrospective tool, not a live incident timeline
or paging system. Python 3.10+; standard library only.

    python postmortem.py queue-delay.json
    python postmortem.py queue-delay.json --format json

A draft includes a unique incident ID, title, severity, summary, impact,
milestones, additional observations, a root-cause assessment and follow-up
actions. The fixture documents the exact schema. Milestones use an ISO date
and time with seconds and an explicit offset; output is UTC. Milestone order is
validated and observations must fall inside the stated incident window. Equal
adjacent milestone times are valid when precision doesn't separate events.

A confirmed cause requires supporting evidence. Suspected or unknown causes
are labeled as such rather than silently treated as facts. Actions have unique
IDs, named accountable team/owner, due date and status. Closure as done needs
a verification note. Durations describe this single timeline; don't call them
organization-wide averages. The CLI prints to stdout and exits 2 on invalid
input. It does not send reports or modify the draft.

Use fictional incidents in a public portfolio. With authorized real material,
remove names, credentials, sensitive infrastructure, and customer details
before anyone else can read it.

## Exercise

Render the sample, then edit a copy so detection is before the start. Confirm
the generator rejects it. Restore the order, set an action to done without
verification, and explain why the second validation rule matters. Compare the
duration between the two valid mixed-timezone milestones.

    python -m unittest discover -v
