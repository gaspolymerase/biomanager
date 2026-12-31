# The AI remembers only what the person keeps, and the lab's records are its memory

Each conversation in the AI panel used to start from nothing: the model knew
only what it read with the tools during a turn. People asked for the AI to
know their past experiments when they design the next one, and to remember
how they work without being told each time.

Two kinds of memory, kept apart:

- **The lab's work is remembered by the records, not by the AI.** An
  experiment keeps a **Conclusion** (`experiments.conclusion`, revision
  0067), written by hand or from the AI's draft, which the person approves
  as any proposal. The tool `past_experiments` (`/api/v1/experiments/archive`,
  `assistant_compute.experiment_archive`) reads every experiment the person
  may read, with its groups, procedures, changes from the plan, conclusion
  and what its notebook pages say under Results, and the notebook's own
  experiment pages. The instructions tell the AI to call it before planning
  and to name the experiment each choice comes from. Nothing about the lab
  is copied into a memory, so it can't go stale or show someone a record
  they may no longer read.
- **What a person keeps** (`ai_memories`, revision 0068): a preference or a
  fact about how they work, one line each. The model can only offer one
  (the panel-only `remember` tool, which saves nothing); the panel asks
  **Remember this?** and only **Remember** keeps it. Their later
  conversations get them in the system prompt: all while they are few,
  else those sharing words with what is asked, up to about 1,000 tokens.
  Settings → AI → **What the AI knows about you** lists them to change,
  forget one (with Undo) or **Forget everything**, also while the lab has
  the panel off.

Memories are private as conversations are (ADR 0009): only their person
reads or changes them, and no lab copy or server backup holds them
(`lab_copy.NEVER_COPIED`, `deploy/backup/backup.sh`).

## Consequences

- A lab server's memories are lost with the server if it is lost, as its
  conversations are; a person writes them again.
- The model never writes a memory by itself, so a wrong guess about the
  person can't build up unseen.
- An experiment without a conclusion still appears in the archive with what
  its records say; the AI offers to draft the conclusion when one is done.
