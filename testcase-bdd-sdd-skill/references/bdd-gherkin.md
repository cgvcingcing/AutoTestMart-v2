# BDD / Gherkin Output Reference

## Format

Use this structure:

```gherkin
Feature: <feature name>
  As a <role>
  I want <capability>
  So that <business value>

  Rule: <business rule>

    @REQ-001 @method-tag
    Scenario: <specific behavior>
      Given <initial context>
      And <precondition>
      When <action>
      Then <observable expected result>
      And <additional expected result>
```

Use `Scenario Outline` when the same behavior needs multiple input rows:

```gherkin
@REQ-001 @boundary
Scenario Outline: Validate amount boundary
  Given the user is on the payment page
  When the user submits an amount of <amount>
  Then the system should return <result>

Examples:
  | amount | result |
  | 99.99  | "amount too low" |
  | 100.00 | "accepted" |
```

## Tagging

Use method tags:

| Tag | Meaning |
| --- | --- |
| `@equivalence` | Equivalence partitioning |
| `@boundary` | Boundary value analysis |
| `@decision-table` | Decision table |
| `@cause-effect` | Cause-effect graph |
| `@scenario` | Scenario testing |
| `@state-transition` | State transition |
| `@pairwise` | Pairwise combination |
| `@orthogonal` | Orthogonal array |
| `@error-guessing` | Error guessing |
| `@exploratory` | Exploratory testing |
| `@positive` | Positive case |
| `@negative` | Negative case |
| `@regression` | Regression candidate |

## Writing Rules

- Scenario title should describe business behavior, not implementation.
- `Given` defines context, not action.
- `When` contains the user/system action under test.
- `Then` contains observable expected result.
- Avoid multiple unrelated assertions in one scenario.
- Avoid vague outcomes such as "works correctly".
- Include data only when it affects behavior.
- Use business vocabulary from the requirement.
- If the expected result is unknown, mark it as `待确认`, not invented.

## BDD Quality Checklist

- Does each scenario map to a requirement or rule?
- Is each expected result observable?
- Are positive and negative cases both represented?
- Are boundaries represented as explicit examples?
- Are state transitions represented as explicit before/after statuses?
- Are repeated submit, timeout, and concurrency considered where relevant?
- Can a tester execute the scenario without reading hidden assumptions?

