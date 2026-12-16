# What the ICML 2026 award-winning position papers do (2026-12-16)

Source: https://icml.cc/virtual/2026/awards_detail. ICML 2026 gave two position-paper awards, and I
read both in full text (arXiv):

- **Outstanding Position Paper.** "Position: The Alignment Community is Unintentionally Building a
  Censor's Toolkit" (Ball & Hackemann, arXiv 2608.12346).
- **Honorable Mention.** "Position: AI/ML Deepfake Research is Misaligned with AI-Generated
  Non-Consensual Intimate Imagery (AIG-NCII)" (Li, Santo, Schoenebeck & Gilbert, arXiv 2607.18263).

## Wording

| | Censor's Toolkit | Deepfake / AIG-NCII |
|---|---|---|
| Who the title addresses | A named community ("the alignment community") | A named research area ("AI/ML deepfake research") |
| What the title claims | The community's own work has an unintended consequence | The area's effort is aimed at the wrong harm |
| Thesis sentence | "modern AI alignment methods … are dual-use technologies that may easily be misused … for censorship and manipulation" | "there is a structural misalignment between AI/ML research agendas and the reality of AI-generated media" |
| Tone | "We in the alignment community": an insider criticising its own field | Outsider-to-insider, backed by data |

Common pattern: **"Community X is aiming its effort at the wrong target, and here is the evidence."**
The title alone tells the reader who should change what. Neither title is a scientific finding;
each is a claim about where a field spends its effort.

## Clarity devices

- **A boxed "How is this new?" paragraph** that names prior work and says exactly what it lacked
  (Censor's Toolkit).
- **A boxed "In a Nutshell" paragraph** that says what the paper does *not* argue ("We do not argue
  for halting alignment research … Rather, we contend …"). It disarms the obvious objection on page
  1.
- **A numbered contribution list** (i–iv; 1–3).
- **Numbered recommendations** (R1–R6) addressed to named actors: researchers, conference
  organisers, practitioners.
- **Alternative views as objection-and-response.** "AV1: … Response: We agree that …, but we reject
  the premise that …". Each objection gets a partial concession, then a rebuttal. There is also a
  section on why the paper does not go further ("Why we do not call for stopping alignment
  research").
- **A "why now" section** (Censor's Toolkit, Section 4): adoption, market concentration, political
  shift.

## Evidence

- **Deepfake paper: a systematic landscape analysis of the literature.**
  - A fixed Google Scholar query gives 965 papers. Filtering to top venues gives 379, and the top
    100 by citations minus off-topic papers gives 39.
  - Each paper is coded into 3 levels (not mentioned / mention only / technical implementation),
    with the term list stated. The result: **0 of 39** implement an AIG-NCII threat model.
  - That number turns "the field ignores X" into a measured fact, with a reproducible method and an
    appendix table of all 39 papers.
  - A 2×2 conceptual figure (synthetic/authentic × safe/harmful) shows the two kinds of harm are
    orthogonal.
- **Censor's Toolkit: a structured mapping plus documented cases.**
  - A table maps each alignment stage (pre-training filtering, post-training, inference-time) to
    dual-use characteristics: access needed, compute, expertise, ease and depth of modification.
  - Real cases show the misuse is already happening.
  - It has no experiments; the evidence is the mapping, the cases and the trend data.

Neither runs new ML experiments. They win on a crisp claim, a measured gap between the field's
effort and the reality, and careful handling of objections.

## What this means for our paper

1. **Retitle around the community and its misdirected effort.** Our current title, "Wasted Effort
   Is a Property of the Agent, Not of the Run", is a finding. The award pattern names a community
   and says its effort is misaimed. Candidates:
   - *Position: Agent Failure Monitors Are Watching the Wrong Unit: Wasted Effort Belongs to the
     Agent, Not the Run*
   - *Position: The Agent-Monitoring Community Is Measuring Waste at the Wrong Level*
   - *Position: Stop Building Run-Level Waste Monitors; Wasted Effort Is a Property of the Agent*

   Keep "property of the agent, not of the run" as the thesis sentence.
2. **Add our own landscape analysis.** This is the cheap, award-style experiment we are missing.
   Run a fixed arXiv query for coding/LLM-agent failure prediction, early stopping, monitoring and
   waste, then filter to papers that evaluate a run-level signal. Code each paper on:
   - (a) the unit of evaluation: pooled, within task, or within agent and task;
   - (b) whether it reports repeated attempts;
   - (c) whether it reports waste or efficiency per agent.

   Expected result: most evaluate pooled, few within agent and task, and almost none report waste
   per agent. That measures the gap our thesis says exists.
3. **Add the clarity devices:** a "How is this new?" box (vs 2610.05572, 2610.35971 and 2611.07238),
   an "In a Nutshell" box ("We do not argue that waste is harmless or that monitoring is useless;
   rather …"), numbered recommendations to named actors (benchmark maintainers, leaderboard
   operators, monitor builders, agent developers), and objection-and-response alternative views.
4. **"Why now":** agent leaderboards now publish full trajectories at scale (SWE-rebench, the
   Terminal-Bench leaderboard, the Nebius corpus), and run-level monitors are being proposed
   quickly (2026 papers in our review).
5. **Our edge over both winners is real experiments.** Keep the empirical core small and decisive
   (one main figure, one quasi-experiment, one replication on the critics' corpus), so the claim
   stays crisp.
