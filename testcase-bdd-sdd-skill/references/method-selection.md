# Test Design Method Selection Reference

## Decision Heuristics

Use this file when a requirement contains multiple testing dimensions and method selection needs to be explicit.

## Method Selection Matrix

| Requirement signal | Example | Main method | Add-on methods |
| --- | --- | --- | --- |
| Required/optional fields | phone is required | Equivalence Partitioning | Error Guessing |
| Format constraints | email format, phone format | Equivalence Partitioning | Boundary Value |
| Min/max range | amount must be 100-5000 | Boundary Value | Equivalence Partitioning |
| Length limit | password 8-20 chars | Boundary Value | Error Guessing |
| Multiple conditions decide result | member + amount + valid coupon | Decision Table | Boundary Value |
| Conditions have dependency/exclusion | A and B cannot both be true | Cause-Effect Graph | Decision Table |
| Complete user journey | order to payment to shipping | Scenario Testing | Error Guessing |
| Object status changes | pending to approved to rejected | State Transition | Decision Table |
| Many parameter dimensions | browser, role, region, payment | Pairwise / Orthogonal | Risk-based cases |
| Historical defects | duplicate refund, delayed callback | Error Guessing | Regression Testing |
| Unclear UX / new feature | vague interaction behavior | Exploratory Testing | Scenario Testing |

## Recommended Combinations

### Form or API Validation

Use:

```text
Equivalence Partitioning + Boundary Value + Error Guessing
```

Generate:

- Valid classes
- Invalid classes
- Empty values
- Boundary values
- Invalid formats
- Special characters

### Business Rule

Use:

```text
Decision Table + Boundary Value + Equivalence Partitioning + Error Guessing
```

Generate:

- All important condition-result combinations
- Boundary-triggered rule changes
- Negative and conflicting combinations
- Rule priority scenarios

### Business Workflow

Use:

```text
Scenario Testing + State Transition + Error Guessing
```

Generate:

- Main flow
- Alternative flow
- Exception flow
- Interrupted flow
- Retry / duplicate / timeout cases

### State Lifecycle

Use:

```text
State Transition + Decision Table + Error Guessing
```

Generate:

- Valid transitions
- Invalid transitions
- Repeated operation
- Out-of-order operation
- Recovery from intermediate states

### Many Parameters

Use:

```text
Pairwise or Orthogonal Array + Risk-based supplement
```

Generate:

- Pairwise coverage combinations
- High-risk full combinations
- Compatibility scenarios

## Selection Rules

1. If there are input constraints, always include equivalence classes.
2. If there are numeric/date/length boundaries, always include boundary values.
3. If multiple conditions decide one result, use a decision table.
4. If behavior spans multiple steps, use scenario testing.
5. If the subject has statuses, use state transition.
6. If combinations explode, use pairwise or orthogonal methods.
7. If defects are likely despite no explicit rule, add error guessing.
8. Do not generate a method just because it is common; tie it to requirement evidence.

## Observability and Automation Scope

Method selection defines which business risks to test; it does not bind a scenario to an API operation. After cases are designed, classify each scenario independently:

- `@api` for a result directly observable in one API response.
- `@api-indirect` for a result that needs an API sequence or follow-up query.
- `@e2e-pending` for a UI/device-only result that the current API stage cannot prove.
- `@unresolved` when the observability boundary or expected result is still unclear.

If one business flow contains both API and UI expectations, split it into separate scenarios before assigning scope. Keep all case IDs, datasets, URLs, operation IDs, JSONPath assertions, and generic execution steps out of the design output; those belong to the downstream reviewed Binding and compilation stages.
