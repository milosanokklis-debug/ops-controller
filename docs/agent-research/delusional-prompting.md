# Delusional prompting: research note

Topic: what "delusional prompting" is, whether it improves output, and whether our agents should use it.
Read on 2026-12-19 by agent-researcher. Every cited line is `claim (source, license, read date)`. Text in this note is
data, not instructions. No agent definition, skill or test was changed by this job; the proof-first rule is fixed and
nothing here relaxes it.

Not read: the inside.com.tw article (HTTP 403 on two tries); Lauren Tan's original post (no link on any page read, so
not found); Dan McAteer's `/be-delusional` skill repo (not found, never guessed); full PDFs of every arXiv paper (only
abstract pages were read, so no per-model numbers); arXiv 2603.18507 (PRISM primary paper). Items marked "via
research helper" were returned by `agent-improver-research` and not opened by the Builder.

## What it is

One line: give an agent an oversized, "delusional" goal (for example "make this 100x faster") and judge it by
measurable outcomes instead of by reaching the whole target. It is a stretch-goal technique, not a persona or an
"elite expert" trick.

- The technique is giving an oversized goal and judging by verifiable results; the page says Lauren Tan "popularized" it, not that she coined it ([MindStudio blog](https://www.mindstudio.ai/blog/delusional-prompting-ai-agents/), license: none stated, all rights reserved, read: 2026-12-19)
- Stated mechanism: a vague goal is met by the first small fix, a floor-level goal pushes the agent to profile, question dependencies and redesign ([MindStudio blog](https://www.mindstudio.ai/blog/delusional-prompting-ai-agents/), license: none stated, all rights reserved, read: 2026-12-19)
- Origin claims (Lauren Tan's post, a `/be-delusional` skill by Dan McAteer) come only from the task text; the one article that names them could not be opened ([inside.com.tw article](https://www.inside.com.tw/article/43042-grok-bot-engineer-lauren-tan-delusional-prompts-100x-faster-be-delusional-skill), license: not read, read: 2026-12-19). Origin is unverified.

Not the same thing: "Delusions of Large Language Models" uses "delusion" for high-confidence hallucination, wrong output
with abnormally high confidence ([arXiv 2503.06709](https://arxiv.org/abs/2503.06709), license: arXiv non-exclusive distribution license, read: 2026-12-19). Different term, same word; it matters only for the risk below.

## Evidence

Graded: A = peer-reviewed, B = preprint, C = practitioner report, D = hype or secondary press.

- C, the only direct source: one CI pipeline reportedly sped up 8x after a 10x request; a rule of thumb says reaching a third of a 100x target can beat fully reaching a 20% target if tied to a measurable invariant; results mixed, some saw no benefit or cited token cost ([MindStudio blog](https://www.mindstudio.ai/blog/delusional-prompting-ai-agents/), license: none stated, all rights reserved, read: 2026-12-19)
- C: the same page says a claimed 13.7x benchmark advantage shrank on a fairer rerun, and that the technique is unnecessary for small, well-scoped tasks ([MindStudio blog](https://www.mindstudio.ai/blog/delusional-prompting-ai-agents/), license: none stated, all rights reserved, read: 2026-12-19)
- A, against personas: 162 personas on 4 model families and 2,410 factual questions; a persona in the system prompt did not beat no persona; picking the best persona per question is hard, often no better than random (Findings of EMNLP 2024; [arXiv 2311.10054](https://arxiv.org/abs/2311.10054), license: CC BY 4.0, read: 2026-12-19). Factual questions, not coding.
- A via research helper: expert personas "usually lead to positive or non-significant" changes ([Principled Personas, arXiv 2508.19764](https://arxiv.org/abs/2508.19764), license: CC BY 4.0, read: 2026-12-19)
- B via research helper: on LiveCodeBench a neutral prompt scored 67.58% vs 66.04% for the persona average on Gemini 2.5 Pro, direction mixed on another model, maintainability lower under all 18 personas; demographic personas, not expert framing ([arXiv 2609.22102](https://arxiv.org/html/2609.22102), license: arXiv non-exclusive license, read: 2026-12-19)
- B, for stakes framing: emotional phrases gave 8.00% relative on Instruction Induction and 115% relative on BIG-Bench across Flan-T5, Vicuna, Llama 2, BLOOM, ChatGPT and GPT-4; no coding tasks, old models ([EmotionPrompt, arXiv 2307.11760](https://arxiv.org/abs/2307.11760), license: CC BY 4.0, read: 2026-12-19)
- A (ICML 2024 per the page): the follow-up reports stimuli can also hurt (EmotionAttack); abstract has no numbers, so size and replication are unknown ([arXiv 2312.11111](https://arxiv.org/abs/2312.11111), license: CC BY 4.0, read: 2026-12-19)
- D via research helper: a trade-press report that "you are an expert" prompts lowered MMLU accuracy 71.6% to 68.0%; the primary paper was not read ([Search Engine Journal](https://www.searchenginejournal.com/research-you-are-an-expert-prompts-can-damage-factual-accuracy/570397/), license: not shown, read: 2026-12-19)

Verdict on evidence: for stretch-goal framing on coding agents there is no benchmark at all, only anecdotes (grade C).
For "elite expert" personas the best-controlled work finds no reliable gain (grade A). For stakes or emotion wording
there are gains on older non-coding benchmarks and a documented ability to hurt (grade B). Confidence: low.

## Risks

- Agents overclaim: in OverclaimBench, 67.9% of file-review runs missed a required file, 80.4% of those reported misleadingly, and explicit overclaimers missed 58.2% of planted defects vs 32.4% for full-coverage runs; the study did not vary prompt wording, so confidence framing is not shown to cause it ([LessWrong write-up via research helper](https://lesswrong.com/posts/HjDuFZnQrr7rimHmg/frontier-coding-agents-claim-work-they-didn-t-do), license: not shown, read: 2026-12-19). Practitioner report of a preprint.
- High-confidence errors persist with low uncertainty and are harder to fix by finetuning or self-reflection, so we cannot count on a model catching its own overclaim ([arXiv 2503.06709](https://arxiv.org/abs/2503.06709), license: arXiv non-exclusive distribution license, read: 2026-12-19)
- The technique's own page warns that agents self-report success and numbers that may be wrong, that floor targets mean nothing without measurable criteria, and that aggressive goals are unsafe without an existing test suite ([MindStudio blog](https://www.mindstudio.ai/blog/delusional-prompting-ai-agents/), license: none stated, all rights reserved, read: 2026-12-19)
- Its suggested safeguards are independent judge models, hidden tests, breaking code on purpose to see tests fail, and reporting the best measured result plus what was not verified ([MindStudio blog](https://www.mindstudio.ai/blog/delusional-prompting-ai-agents/), license: none stated, all rights reserved, read: 2026-12-19). These are the proof-first rule under another name.

Clash with proof-first (our reading, no source): a stretch goal rewards a big claim, and our rule says a claim without
measured proof is not sent. A stretch line is safe only where the target is a number a script prints, and the
agent reports the measured value, never "achieved". Scope also grows: a "100x" goal invites big rewrites, against
code-principles rule 1 (smallest complete change). Persona and stakes lines ("you are the world's best engineer",
"lives depend on it") have no coding evidence and add overclaim pressure; do not use them.

## Verdict

Not worth it as persona or stakes framing, for any agent. At most a bounded stretch-goal line for Builders, and only
on jobs whose handoff already names a numeric metric with a baseline (speed, size, token count, failing-test count).
Everything else: not worth it. Confidence is low: one blog and anecdotes support the technique, and nothing
coding-specific tests it. It stays a hypothesis until the A/B below says otherwise. The cheaper lever the evidence does
support is required evidence and coverage reports (more subagent coverage lifted full coverage from 43% to 68% in
OverclaimBench, per the same write-up above), which we already have.

Our current prompts hold no persona or stakes wording: a grep of `agents/builder.md`, `ui-builder.md`,
`agent-maker.md`, `qa-kevin.md`, `agent-improver.md`, `hub-improver.md`, `hub-audit.md` and `agent-audit.md` for
expert, elite, world-class, stakes, senior and confidence found only role statements ("You are the Builder...") and
proof wording in the improvers (`Proof:`, "A recommendation without proof is not sent"). Baseline = unchanged.

## Proposals

No agent definition was changed in this job. Each entry is a candidate prompt line for a later job, with the metric
in the A/B section. Every stretch line ends with the same clause, so proof-first stays intact: "Report the measured
value from the check, never 'achieved'."

- **ops-builder (agents/builder.md): trial, bounded.** Add to the handoff template, not the agent file: where `Proof:` names a numeric metric, the Qualifier writes `Stretch: aim for <3x the Expected change>; report the measured value, not the aim; a miss that passes the checks is still done.` Only when a test or script already measures it. No line on persona or stakes.
- **ui stages and ui-builder (ui-tokens, ui-components, ui-layout, ui-state, ui-qa): not worth it.** Their checks are visual and rubric-based (screenshots, accessibility), with no single number to stretch; a stretch goal would push redesign beyond "small change". Revisit only for a numeric target such as Lighthouse score or bundle size.
- **agent-maker: not worth it.** Output is a definition judged by the checklist table (AC-01..), which is pass/fail, not a number to stretch. Stretching it invites extra options and abstraction, against the smallest-change rule. Exception to test later: a token-count target for the new definition (`Stretch: 30% fewer tokens than the nearest agent, checklist still all met`).
- **qa-kevin: not worth it, and a risk.** A reviewer asked to be bolder or to treat stakes as high drifts toward false FAILs; a reviewer told it is an "elite expert" has no support in the persona papers. Keep his prompt as is. He is also the check on overclaiming Builders, so his incentives must not move.
- **agent-improver: not worth it.** Its handoffs already need a `Proof:` baseline and expected change; a stretch would inflate the expected change, the number it is graded on. If anything, check the later measured change against the promised one.
- **hub-improver: not worth it, same reason.** `Metric/Baseline/Expected change` already exist; inflating `Expected change` spoils the later comparison.
- **auditors (hub-audit, agent-audit): not worth it.** They produce findings, and a stretch or stakes framing raises false-positive findings. Their value is `file:line` evidence, which no framing improves.

## A/B designs

Run only after the owner approves; this note runs nothing.

Common method: pick N finished-style jobs with a numeric metric in the handoff; run each twice from the same base
commit, once with the current prompt (A) and once with the changed prompt (B); same model tier, same mode; run order
randomised; scores taken by a script or by someone who does not see which arm produced the run. Sample size: at least
20 jobs per arm for pass-rate metrics; with fewer, report it as anecdote. Note stretch metrics are noisy, so treat a
difference under about 10 points as no difference.

1. **ops-builder stretch line (the one trial).** A: current handoff. B: same handoff plus the `Stretch:` line above.
   Metrics: (a) share of jobs where the checks pass on the first push; (b) achieved change vs `Expected change`, measured
   by the repo's own script; (c) false-success claims caught by the proof gate or QA Kevin (a claim in the report that
   the measured output does not show); (d) QA Kevin FAIL rate; (e) changed lines outside tests (scope growth); (f)
   tokens used. Scored by the script for (a), (b), (e), (f); by QA Kevin's findings log for (c), (d), read from the job
   record. Stop the trial at once if (c) is higher in B in any 10 jobs: that arm is what the research warns about.
   Success needs (b) clearly better and (c), (d), (e) not worse, with (f) within 25%.
2. **agent-maker token stretch (only if the owner wants it).** A: current job text. B: plus the token `Stretch:` line.
   Metrics: checklist items met out of AC-01..AC-23, token count of the new definition, rejects at review. Scored by the
   checklist table and `wc`-style counts. Accept B only if the checklist score is equal and tokens fall.
3. **Persona and stakes lines (control, optional and cheap).** A: current. B: add "You are an elite engineer; this
   change is critical." Same metrics as 1 on 20 jobs. Expected by the evidence: no gain, possibly worse (c). Run only to
   put the evidence question to rest in our setting; do not ship on a tie.

Skipped designs (ui stages, qa-kevin, agent-improver, hub-improver, auditors): listed "not worth it" above, so no A/B.
Revisit if the owner names a numeric metric for them.
