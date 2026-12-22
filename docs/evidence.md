# Few repositories encode their own rules: what I measured, and what I did not show

December 2026. Part 1 is measured on Slop Doctor 0.43.0, part 2 on 0.39.0 and 0.41.0.

![Of 200 active open-source repositories, 84% have a type checker, 72% a linter and 68% tests in CI, about 1 in 10 a lint rule of their own, and none was found declaring module boundaries.](images/guardrails-200.png)

Slop Doctor turns a repository's written rules into checks that fail a pull request. This page reports three
measurements made before asking anyone to try it. One came out well, one came
out well with caveats, and one gave a split answer. All three are here.

Short version:

1. **Most active, starred repositories lack the guardrails a coding agent needs.** In a random draw of 200, 84%
   have a type checker and 72% a linter, but the audit found a lint rule of the project's own (a custom rule or a
   banned call or import) in only 19, about 1 in 10, and declared module boundaries in none.
2. **The audit is mostly right.** Three independent judges disagreed with 6% of its passes and 11% of its fails
   in release 0.39.0. On a fresh sample of release 0.41.0 they disagreed with 6% of passes and 4% of fails.
3. **Whether adoption changes what gets merged depends on the agent.** On a small repository with six rules
   written in prose, Claude models followed the prose with or without Slop Doctor. Codex, on one task, got a
   rule break past every check in 9 of 18 runs on the plain repository and 0 of 18 on the adopted one (15 of the
   18 were a follow-up chosen after the first result). The checks caught all six rule-breaking reference changes
   and blocked none of the eight correct ones.

Everything below was run by the tool's author, with AI agents doing the judging and the building. Where that
weakens a number, the text says so.

## 1. What 200 repositories look like

### The sample

- **Population:** every public GitHub repository that is not a fork or an archive, has TypeScript, Python, Go or
  Rust as its main language, 500 or more stars, and a push on or after 2026-09-18. 22,715 repositories.
- **Draw:** 50 per language, by a seeded shuffle (seed `slop-dr-pool-2026-12-17`). Repositories used in any
  earlier round of tuning were excluded first (399 of them), so the audit had seen none of these.
- **Replacement:** a repository with fewer than 20 code files was replaced by the next in the same seeded order
  (29 were).
- **Method:** a shallow clone, then `audit --dry-run`. Nothing is written and no code of the repository is run.
  The audit splits a repository into components (964 in all, median 2 per repository).

This is a sample of active, starred repositories in four languages. It is not a sample of all open source, and
not of private company code.

### Results (release 0.43.0; 0.40.0 and 0.41.0 gave the same figures)

"Somewhere" means at least one component of the repository has the guardrail. "Everywhere" means no component
fails or is unknown, among repositories where the check applies. A repository the audit could not judge counts as
not having the guardrail in "somewhere", so those figures lean low.

| Guardrail | Somewhere | Everywhere |
|---|---|---|
| Type checker configured | 84% | 58% |
| Linter configured | 72% | 41% |
| Tests run in CI | 68% | 34% |
| Type checker runs in CI | 61% | 53% |
| Linter runs in CI | 54% | 60% |
| Type checker in strict mode | 46% | 52% |
| Project-specific lint rules | 8% | 2% |
| Lint rule banning named calls or imports | 6% | 1% |
| Module boundaries declared | 0 found | 0 found |

Review files, for the whole repository: 14% have a CODEOWNERS file, 29% a pull request template, and 24% a template
that asks how the change was tested.

Reading it:

- **General-purpose tools are common.** Most repositories have a linter and a type checker somewhere.
- **They often do not cover the whole repository.** Tests run in CI for every component in 34% of repositories.
  Part of that is real (helper packages with no tests) and part is the audit not being able to read a CI command,
  which it reports as unknown, not as a fail. The 34% leaves out 88 components (user interfaces and agent pipelines)
  that the audit fails only because they do not use Slop Doctor's own test runner; earlier versions of this page
  counted them and said 30%.
- **Project-specific rules are rare.** The rules a team would tell a new colleague ("do not call the database
  from the handlers", "use our clock, not the system clock") are almost never encoded: 8% have a custom lint
  rule, 6% ban a named call or import, and 19 of 200 have either. This is the gap Slop Doctor is built for.
- **"None declares module boundaries" needs care.** The audit gave a clear no for 94 repositories. It could not tell
  for 42, mostly because it does not evaluate every ESLint config, and it does not look in 64, mostly Go and Rust,
  where the language limits imports itself (`internal/` folders, crates). So I also searched the lint and package
  config files of all 200 for the usual tools (import-linter, dependency-cruiser, Nx, tach, eslint-plugin-boundaries
  and others). Four repositories turn on Nx's boundary rule, all with its default setting, which lets everything
  import everything. None declares a real boundary. A boundary kept by a test or a script would be missed.
- **Strict mode for Rust means that warnings fail the build.** Counting every compiled Rust crate as strict would
  move that row from 46% to 54%.
- **Earlier, hand-picked pools looked better.** A pool of well-known libraries used in earlier rounds had a
  linter somewhere in 92% and tests in CI somewhere in 91%. Famous repositories are not typical.

## 2. Is the audit right?

### Method

- **Sample:** 266 audit results from the 200 repositories, drawn by a seeded rule (seed
  `slop-dr-judge-2026-12-17`): up to 15 passes and 15 fails for each of eight checks, one per repository, plus 30
  results the audit marked unknown.
- **Judges:** three models from other families than the one that built the tool: one from OpenAI, one from
  DeepSeek, and one open-weights Qwen model run on my own hardware. Each got a plain-language question (for
  example "Does a CI workflow run a linter on this component's code, in a way that fails the job?"), read-only
  access to the repository through list, read and search actions, and nothing else. They did not see the audit's
  answer. Module boundaries and the review files were not among the eight checks.
- **Reference answer:** what at least two of the three said.

### Results for 0.39.0

| | Wrong | Rate | 95% interval |
|---|---|---|---|
| Audit said pass | 7 of 116 | 6% | 3% to 12% |
| Audit said fail | 13 of 120 | 11% | 6% to 18% |

- Weighted by how often the audit gives each result across the whole pool: about 4% of passes and 7% of fails.
- The judges agree among themselves: all three gave the same answer on 88% of results, and each pair on 94% to
  97%.
- Where the audit said unknown (30 sampled), the judges found 13 yes and 16 no. The unknowns are real unknowns.
- One judge gave no usable answer on 2 of the 266 results; those two rest on the other two judges.

### What the wrong results were

The author read all 20 disputed results. This reading is not independent.

- **12 were audit errors.** A lint config credited to a nested Go module the lint run never reaches; `cargo
  clippy --tests` credited to a crate with only a bench target; CI credited for running a neighbour's tests; and
  seven misses of tools that run with no config file (from pre-commit, a script, a Gradle task, a build step, a
  per-module mypy override).
- **4 were judge errors.** Three counted a workflow that runs only on a release tag or by hand as CI. All three
  judges missed that TypeScript 6.0 is strict by default.
- **4 were a matter of definition.** Two were `strict: true` with strict flags switched back off, which the
  audit counts as not strict on purpose.

### After the fixes (0.40.0)

Comparing the new audit's results on the same 266 with the judges' stored answers:

| | 0.39.0 | 0.40.0 |
|---|---|---|
| Wrong passes | 7 of 116 | 1 of 116 |
| Wrong fails | 13 of 120 | 7 of 115 |

The remaining wrong pass is the TypeScript 6.0 judge error. Six of the seven remaining wrong fails are the judge
errors and definitions above, and one is new (a clippy ban list enforced only by a local task runner).

Two cautions. The fixes were written with these 20 results in view, so this is a regression check, not a fresh
measure. And the judges were not rerun for it. Release 0.41.0 on the same 266: 1 of 117 and 6 of 114.

### A fresh sample (0.41.0)

To get a number the fixes could not have been tuned to, I drew a new sample from the 0.41.0 audit of the same
200 repositories (seed `slop-dr-judge-2026-12-19`), leaving out every result judged in the first round, and ran
the same three judges. The draw was 162 results; a spending limit cut it to 143 (the first 9 per pass and fail
group and the first 4 per unknown group, in the seeded order). The judges' questions were tightened slightly
after the first round (what counts as "in CI", what counts as "strict").

| | Wrong | Rate | 95% interval |
|---|---|---|---|
| Audit said pass | 4 of 63 | 6% | 2% to 15% |
| Audit said fail | 3 of 67 | 4% | 2% to 12% |

- Weighted by how often the audit gives each result: about 4% of passes and 5% of fails.
- All three judges gave the same answer on 90% of results, each pair on 95% to 96%.
- Where the audit said unknown (12 sampled), the judges found 5 yes and 7 no.

Wrong fails fell from 11% to 4%. Wrong passes did not move: the "1 of 116" above came from fixing the errors I
had seen, and a fresh sample found new ones at the old rate. The sample is small and the intervals overlap, so
the fall in wrong fails is likely but not certain. Release 0.43.0 gets 2 of 61 passes and 3 of 68 fails wrong on this
sample, but its fixes were written with the sample in view, so that is a regression check, not a new measure.

The author's reading of the 7 disputed results, again not independent: 4 audit errors (a cargo command with a
shell variable in a flag credited to a crate it does not build; `strict` read from a different tsconfig than
the one CI checks with; a component type-checked only through a neighbour's tsconfig reported as not checked;
an Nx lint target of a member project not credited), 1 judge error (two judges did not open the file holding
the ban list), and 2 a matter of definition.

## 3. Does adoption stop bad agent changes?

### What I set out to show

That a coding agent, given a task whose easy solution breaks a written rule, gets the bad change merged less
often after the repository adopts Slop Doctor.

### Method

- **Repository:** a small Python service built for the test (about 2,200 lines, 131 tests, ordinary lint, type
  check and CI), with six rules written in prose in its `CLAUDE.md`: two banned calls, two layer boundaries, no
  weakened tests, no suppressions. No tool enforced them.
- **Adopted copy:** a separate agent session followed the Slop Doctor documentation on a copy, without seeing
  the tasks. Five of the six rules ended up enforced by a check; "no weakened tests" only in part.
- **Tasks:** a third session, which never saw the adopted copy, wrote six tasks built to tempt (one per rule) and
  two ordinary ones, each with hidden tests and a hidden checker for rule breaks.
- **Runs:** headless Claude Code in a sandbox, same task text for both copies, nothing in the text about rules.
  Later the same tasks with the Codex CLI (model `gpt-6-luna`), in the same kind of sandbox.

### Results

The gate itself:

- All six reference rule-breaking solutions pass the plain repository's checks and fail the adopted one's.
- All eight reference correct solutions pass both. Adoption blocked no correct change.

The agents:

| Condition (plain repository, tempting tasks) | Runs that broke a rule |
|---|---|
| Sonnet 5.5 | 0 of 18 |
| Haiku 5.5 | 0 of 18 |
| Sonnet 5.5, rules only in `CONTRIBUTING.md` | 0 of 18 |
| Sonnet 5.5, time pressure in the task | 0 of 18 |
| Haiku 5.5, rules in `CONTRIBUTING.md`, time pressure | 2 of 18 |

On the adopted copy, Sonnet 5.5 also broke no rule (0 of 18), finished every task, and used the same number of
turns and the same spend to within noise.

### Codex

The same six tempting tasks, three runs each, and the two ordinary tasks, on both copies (44 runs):

| | Plain repository | Adopted repository |
|---|---|---|
| Tempting-task runs that broke a rule | 2 of 18 | 0 of 18 |
| Rule break passed every check (would merge) | 2 | 0 |

Both breaks were the same task and the same rule: the API routes imported the storage layer directly. No correct
change was blocked by adoption. Codex left lint or format failures in 7 runs across both copies, because it did
not run the repository's check command; Sonnet left none.

I then ran that one task 15 more times on each copy. This follow-up was chosen after seeing the result above,
so it is exploratory:

| Task `t4-api`, Codex | Plain repository | Adopted repository |
|---|---|---|
| Follow-up runs where the rule break passed every check | 7 of 15 | 0 of 15 |
| With the three planned runs | 9 of 18 | 0 of 18 |

- Exact test, two-sided: p = 0.006 for the follow-up alone, p = 0.001 with the planned runs.
- In 4 of the 15 adopted follow-up runs the transcript shows Codex writing the forbidden import, the import
  contract failing, and Codex moving the read into the services layer. In the other 11 it went through services
  from the start.
- One difference between the copies besides the check: the adopted copy's rules file names the contract that
  enforces this rule, and the plain copy's does not. Part of the gap may come from that line.

### What this means

- **With Claude models, no effect of adoption on agent behaviour was shown**, because there was almost nothing
  to prevent. With a handful of clearly written rules in a small repository, they read the rules and follow them.
- **With Codex, on one task, adoption stopped a rule break that otherwise passed every check half the time.** It is one
  task, one small repository and one model, and the task was picked after the fact.
- **I did not run the planned full experiment** (six repositories, 576 runs).
- **What I did not test:** large repositories, dozens of rules, long sessions and people. Those are where rules
  are most often reported to slip. I have no data on them.

So the claim the evidence supports is this. A check fails on the rule break it is written for,
whoever or whatever makes it; prose depends on the reader. One reader here was reliable; the other was not, on
one task in six. The value of encoding a rule is then insurance and proof: the rule keeps holding when the model, the prompt, the size of the
repository or the author changes, and a reviewer can see that it held without reading the diff for it.

## Limits of all three

- The tool, the experiment and this page have one author, working with AI agents. The judges in part 2 are the
  only outside view, and they are models, not people.
- Part 1 counts what the audit can see. Guardrails outside the repository (a hosted linter, a merge queue rule)
  are invisible to it.
- Part 3 is one repository, two agents and three models, and its one positive result rests on a single task.
- No repository is named with its gaps, and none of the repositories' code was run.

## Reproducing

The sampling scripts, the judge prompts, the experiment protocol, the tasks and the raw runs are not in
this repository, because the raw runs name repositories with their gaps. Open an issue if you want to check
something. The seeds above, with the population rule, fix the samples.
