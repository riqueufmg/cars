## GOAL

Refactor the ${smell_name} (${smell}) smell affecting
the following ${target_type}:

${target_name}

## CONTEXT

${smell_context}

## TASK

Analyze the source code and its dependencies, determine
an appropriate refactoring strategy, and implement the
necessary changes to remove or reduce the target smell.

You are responsible for planning, implementing, testing,
and evaluating your refactoring.

## CONSTRAINTS

- Preserve the existing software behavior.
- Preserve the original fully qualified name (FQN)
  of the target entity.
- Preserve necessary public interfaces and update
  affected callers when appropriate.
- Do not disable, remove, or weaken existing tests.
- Do not modify tests to conceal regressions.
- Do not modify the build environment to bypass failures.
- Do not manipulate static analysis results.
- Avoid introducing unnecessary design or architecture
  problems.
- Do not create Git commits or change the current HEAD.
- Do not search for historical solutions to this task.

## AVAILABLE TOOLS

Use the provided reproduction script to compile and
test the project offline.

You may use DesigniteJava to analyze the project,
identify smells, inspect metrics, and evaluate the
effects of your refactoring.

## EXECUTION

Work autonomously until you determine that the task
is complete or no further meaningful improvement
is possible.

You may perform as many analysis, implementation,
and validation iterations as necessary within the
available execution budget.

Do not claim that the target smell has been removed
without supporting evidence.

## FINAL RESPONSE

Summarize:

- The applied refactorings.
- The rationale behind the changes.
- The validation performed and its results.
- Whether the target smell was removed or reduced.
- Any remaining limitations.
- The reason for terminating the task.
