# Gemma 4 Developer Agent

**A software-repair agent and evaluation lab for repository-level bug fixing.**

Personal applied AI research by **Akash Nair**. The project studies how tool access, inference budgets, and verification change the odds that a language model returns a correct patch for a real repository issue.

[Architecture](#architecture) · [Results](#results) · [Evaluation design](#evaluation-design) · [Quickstart](#quickstart)

## Architecture

The agent works from an issue description and a pinned repository checkout. Model policy, workspace tools, and patch grading are separate layers. Candidate configurations declare their prompts, tool surface, and generation settings so those choices can be compared across runs.

```mermaid
flowchart LR
    A["Issue and pinned checkout"] --> B["Gemma 4 repair agent"]
    B <--> C["Workspace tools"]
    B --> D["Submitted patch"]
    D --> E["Independent grader"]
    E --> F["Issue checks and regression tests"]
```

The terminal candidates use repository inspection and focused checks to shorten the feedback cycle. Graph variants explore whether structured navigation helps localize the change, with a separate condition that asks the agent to confirm graph findings against current source. The local Python package validates experiment records and hashes explicit inputs so runs can be traced back to their configuration.

## Results

| Configuration | Public leaderboard score |
| --- | ---: |
| Gemma 4 31B, four-tool submission | 0.15 |
| David E4B baseline | 0.06 |
| David E4B draft-and-verify | 0.03 |

Scores are from the project’s authenticated Kaggle readback on November 30, 2026. These are separate submissions. The table does not isolate the effect of model size or a single policy change.

## Evaluation design

```mermaid
flowchart TD
    A["Freeze tasks, checkouts, and grader"] --> B["Run incumbent"]
    A --> C["Run challenger"]
    B --> D["Join results by task"]
    C --> D
    D --> E["Check grading and run completeness"]
    E -->|Complete| F["Compare verified repairs"]
    E -->|Incomplete| G["Record failure and inspect retained evidence"]
```

- **Qualify the grader.** Check that the target behavior fails on the base checkout and passes with a reference repair. Keep existing behavior checks in the same evaluation.
- **Compare policies on the same tasks.** Hold the checkout and grader fixed. Record effective settings and limits alongside patch and test outcomes.
- **Investigate failures at the right layer.** Track empty patches, nonempty patches that miss the target behavior, agent deadlines, and runner errors as distinct outcomes.

For a formatting bug, assert the exact rendered output as well as the absence of an exception. A patch can stop a crash and still produce the wrong result.

## Quickstart

Run these commands from the repository root with Python 3.10 or newer:

```bash
PYTHONPATH=src python3 -m gemma_agent_lab validate --experiments configs/experiments.json
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_bookkeeping.py'
```

The bundled experiment config is synthetic. These commands validate the local lab without model access. Running the agent requires the competition harness and model access. The checked-in candidate examples describe earlier policy variants, while the score table documents later submissions.

| Path | Purpose |
| --- | --- |
| [`submissions/`](submissions/) | Declarative agent candidates, prompts, and sampling settings |
| [`src/gemma_agent_lab/`](src/gemma_agent_lab/) | Experiment validation, provenance manifests, and summaries |
| [`configs/experiments.json`](configs/experiments.json) | Synthetic inventory for the local validation example |
| [`tests/test_bookkeeping.py`](tests/test_bookkeeping.py) | Local tests for the experiment records and CLI |

## Attribution

Project owner and research lead **Akash Nair**. Gemma 4 is Google’s model family. The competition harness and benchmark are organizer-provided, and the upstream repositories belong to their respective maintainers.
