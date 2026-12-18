# Cadence design

## Who and where
- **Candidates**: students and early-career engineers, at home or a hostel, on a laptop, often in daylight, often nervous,
  speaking in English or Hindi. The room must be calm, legible and quiet. It must never look like it is judging them.
- **Recruiters**: in an office, scanning many interviews, deciding quickly, then defending the decision. They need the
  answer first and the evidence one click away.

Hence a **light** interface on warm paper, not a dark "tech" one.

## The world, in four contributions
- **Type**: Bricolage Grotesque for headings (a grotesque with a human, spoken quality); Inter for text and data, with
  Noto Sans Devanagari so Hindi captions sit at the same weight. Numbers are tabular. No monospace costume.
- **Palette**: paper `#F3EFE7`, surface `#FCFAF6`, ink `#1C1A16`. Two voices, used only to mean who is speaking:
  **Maya** burnt orange `#B3410E`, **candidate** deep teal `#0B6477`. States: advance `#2B6A3D`, hold `#8A5A00`,
  reject `#B0261C`. The recruiter shell is an ink bar. Every text colour is at least 4.5:1 on paper.
- **Density**: candidate side is spacious, one thing at a time. Recruiter side is dense: tables, aligned numbers.
- **Signature move: the tape.** An interview drawn as a strip of time, Maya's turns in orange and the candidate's in teal,
  width proportional to how long each spoke. Live, it grows across the time budget in the candidate room. On the review
  it carries the evidence: each score's quote is a pin at the second it was said; click it to hear it.

## Rules
- No eyebrow labels above headings, no section numbers, no grids of identical cards, no gradient text or buttons, no glow.
- Buttons are 8 px rounded rectangles that name their action. Status chips are small rectangles, not glowing pills.
- One motion moment: the live tape and Maya's voice line. Everything else is still. `prefers-reduced-motion` stops it.
- Every claim on a page is real. Sample data is labelled as a sample.
- Every state is designed: loading, empty, error, ended, withdrawn.
