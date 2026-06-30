---
name: testcase-bdd-sdd
description: Use when the user wants to analyze a product requirement or software requirement, choose appropriate test case design methods, and generate BDD/Gherkin test cases in an SDD-like structured format. Covers equivalence partitioning, boundary value analysis, decision tables, state transition, scenario testing, pairwise/orthogonal combinations, error guessing, traceability, and coverage review.
---

# Test Case BDD SDD Skill

## Purpose

Use this skill to turn an input requirement into a structured test design document that:

1. Identifies requirement characteristics.
2. Selects suitable test case design methods.
3. Explains why each method is selected.
4. Generates BDD-compliant test cases.
5. Preserves traceability from requirement point to test scenario and test case.

The output should follow an SDD-like structure: background, scope, input/output, analysis, design method selection, BDD cases, coverage matrix, risks, and review checklist.

## Workflow

### 1. Normalize the Requirement

Extract:

- Feature name
- Actors / roles
- Business goal
- Preconditions
- Main flow
- Alternative flows
- Exception flows
- Inputs and constraints
- Business rules
- State transitions
- Data dependencies
- External systems
- Acceptance criteria
- Ambiguous or missing information

If the requirement is incomplete, do not block. Mark assumptions and unknowns explicitly.

### 2. Classify Requirement Features

Use this classification before selecting methods:

| Requirement feature | Signal words / patterns |
| --- | --- |
| Input validation | field, parameter, required, optional, format, length, range |
| Boundary constraint | min, max, greater than, less than, amount, date, quantity |
| Condition combination | if, when, only if, all/any conditions, eligibility, approval |
| Business workflow | submit, approve, pay, refund, cancel, process |
| State lifecycle | status, transition, pending, approved, rejected, completed |
| Multi-parameter combination | role, channel, region, device, payment method, configuration |
| High-risk exception | timeout, retry, duplicate submit, concurrency, callback, rollback |
| Unclear requirement | vague wording, missing expected result, missing rule source |

### 3. Select Test Design Methods

Read `references/method-selection.md` when detailed method selection is needed.

Default mapping:

| Feature | Primary methods | Supplementary methods |
| --- | --- | --- |
| Input validation | Equivalence Partitioning | Boundary Value, Error Guessing |
| Range / amount / date | Boundary Value | Equivalence Partitioning |
| Multi-condition rules | Decision Table | Cause-Effect Graph, Boundary Value |
| End-to-end business flow | Scenario Testing | Error Guessing |
| State lifecycle | State Transition | Decision Table |
| Many parameter combinations | Pairwise / Orthogonal Array | Risk-based extra cases |
| Historical defects / risky logic | Error Guessing | Exploratory Testing |
| Code branch / algorithm | White-box coverage | Unit tests |

Prefer method combinations. Most business requirements need:

```text
Scenario Testing + Decision Table + Equivalence Partitioning + Boundary Value + State Transition + Error Guessing
```

Only include methods that match actual requirement features.

### 4. Generate BDD Cases

Read `references/bdd-gherkin.md` when exact BDD formatting is needed.

Rules:

- Use `Feature`, `Rule`, `Scenario`, `Scenario Outline`, `Examples`.
- Use clear `Given / When / Then / And`.
- One scenario should verify one business behavior.
- Use `Scenario Outline` for equivalent classes, boundaries, and repeated data variations.
- Use tags for traceability and method origin, for example:
  - `@REQ-001`
  - `@equivalence`
  - `@boundary`
  - `@decision-table`
  - `@state-transition`
  - `@error-guessing`
  - `@happy-path`
  - `@negative`
- Do not invent business rules silently. If assumptions are needed, put them in `Assumptions`.
- Expected results must be observable.

### 5. Produce SDD-like Output

Use this output structure unless the user requests another format:

```markdown
# 测试用例生成设计文档

## 1. 需求概述
## 2. 测试范围
## 3. 需求要素抽取
## 4. 需求特征分析
## 5. 测试设计方法选择
## 6. BDD 测试用例
## 7. 覆盖矩阵
## 8. 风险、假设与待确认项
## 9. 评审清单
```

### Section Requirements

#### 1. 需求概述

Summarize feature, user goal, and business value.

#### 2. 测试范围

Split into:

- In scope
- Out of scope
- Not enough information

#### 3. 需求要素抽取

Use a table:

| Element | Extracted content |
| --- | --- |
| Actor |  |
| Trigger |  |
| Preconditions |  |
| Inputs |  |
| Business rules |  |
| States |  |
| External dependencies |  |
| Acceptance criteria |  |

#### 4. 需求特征分析

Use a table:

| Requirement feature | Evidence from requirement | Testing implication |
| --- | --- | --- |

#### 5. 测试设计方法选择

Use a table:

| Method | Why selected | What it covers | Output type |
| --- | --- | --- | --- |

#### 6. BDD 测试用例

Generate Gherkin.

#### 7. 覆盖矩阵

Use a table:

| Requirement / rule | Design method | BDD scenarios | Coverage status |
| --- | --- | --- | --- |

#### 8. 风险、假设与待确认项

List:

- Assumptions
- Ambiguities
- High-risk scenarios
- Missing rules

#### 9. 评审清单

Include:

- Every explicit requirement has at least one scenario.
- Boundary values are covered where ranges exist.
- Positive and negative cases are both covered.
- Business rules are traceable.
- State transitions include valid and invalid transitions.
- Repeated submissions, timeout, and concurrency are considered where relevant.
- BDD steps are executable and observable.

## Quality Bar

The output is acceptable only if:

- Method selection is justified by requirement evidence.
- BDD cases are not generic.
- Each scenario has clear expected behavior.
- Coverage matrix links requirements to scenarios.
- Unclear areas are marked instead of silently guessed.

