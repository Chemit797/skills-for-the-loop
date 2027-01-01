---
name: ablation-planner
description: Design prioritized component, hyperparameter, and alternative-choice ablation studies after main results show signal. Does not execute training jobs or replace statistical evaluation.
metadata:
  argument-hint:
  - method-description-or-claim
  origin: imported
---

# Ablation Planner

Systematically design ablation studies that answer the questions reviewers will ask. An independent reviewer role designs reviewer-facing ablations first; the implementer checks compute feasibility before execution.

## Input Context

## When to Use

- Main results show positive or partial support for a core claim
- User explicitly requests ablation planning
- Peer review or internal audit identifies missing ablations

## Workflow

### Step 1: Prepare Context

Read available project files to build the full picture:
- Method description and components (from project spec/README)
- Current experiment results (from experiment ledger, logs, or tracker)
- Confirmed and intended claims (from current claim list or notes)
- Available compute resources (from project environment notes, if present)

### Step 2: Independent Reviewer Designs Ablations

Run this prompt in an independent reviewer agent or clean context before checking implementation convenience:

```text
    You are a rigorous ML reviewer planning ablation studies.
    Given this method and results, design ablations that:

    1. Isolate the contribution of each novel component
    2. Answer questions reviewers will definitely ask
    3. Test sensitivity to key hyperparameters
    4. Compare against natural alternative design choices

    Method: [description from project files]
    Components: [list of removable/replaceable components]
    Current results: [key metrics from experiments]
    Claims: [what we claim and current evidence]

    For each ablation, specify:
    - name: what to change (e.g., "remove module X", "replace Y with Z")
    - what_it_tests: the specific question this answers
    - expected_if_component_matters: what we predict if the component is important
    - priority: 1 (must-run) to 5 (nice-to-have)

    Also provide:
    - coverage_assessment: what reviewer questions these ablations answer
    - unnecessary_ablations: experiments that seem useful but won't add insight
    - suggested_order: run order optimized for maximum early information
    - estimated_compute: total GPU-hours estimate
```

### Step 3: Parse Ablation Plan

Normalize the reviewer output into structured format:

```markdown
## Ablation Plan

### Component Ablations (highest priority)
| # | Name | What It Tests | Expected If Matters | Priority |
|---|------|---------------|---------------------|----------|
| 1 | remove module X | contribution of X | performance drops on metric Y | 1 |
| 2 | replace X with simpler Z | value of learned vs fixed | drops, especially on dataset A | 2 |

### Hyperparameter Sensitivity
| # | Parameter | Values to Test | What It Tests | Priority |
|---|-----------|---------------|---------------|----------|
| 3 | lambda | [0.01, 0.1, 1.0] | sensitivity to regularization | 3 |

### Design Choice Comparisons
| # | Name | What It Tests | Priority |
|---|------|---------------|----------|
| 4 | joint vs separate matching | whether joint adds value | 4 |

### Coverage Assessment
[What reviewer questions these ablations answer]

### Unnecessary Ablations
[Experiments that seem useful but won't add insight — skip these]

### Run Order
[Optimized for maximum early information]

### Estimated Compute
[Total GPU-hours]
```

### Step 4: Implementer Reviews Feasibility

Before running anything, check:
- Compute budget: can we afford all ablations with available GPUs?
- Code changes: which ablations need code modifications vs config-only changes?
- Dependencies: which ablations can run in parallel?
- Cuts: if budget is tight, propose removing lower-priority ablations and re-check priorities with the reviewer role

### Step 5: Implement and Run

1. Create configs/scripts for each ablation (config-only changes first)
2. Smoke test each ablation before full run
3. Run in suggested order, using descriptive names (e.g., `ablation-no-module-X`)
4. Track results in <experiment-ledger>
5. After all ablations complete → update findings.md with insights

## Rules

- **Reviewer perspective first.** Do not pre-filter or bias the ablation list toward easy edits before completing Step 2.
- Every ablation must have a clear `what_it_tests` and `expected_if_component_matters`. No "just try it" experiments.
- Config-only ablations take priority over those needing code changes (faster, less error-prone).
- If total compute exceeds budget, propose cuts explicitly and re-check priorities — don't silently drop ablations.
- Component ablations (remove/replace) take priority over hyperparameter sweeps.
- Do not generate ablations for components identical to the baseline (no-op ablations).
- Record all ablation results in <experiment-ledger>, including negative results (component removal had no effect = important finding).
