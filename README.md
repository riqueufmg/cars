# CAR — Coding Agent Refactoring

CAR is an experimental infrastructure for evaluating
autonomous coding agents in the refactoring of design
and architecture smells in Java projects.

## Supported Smells

| Identifier | Smell | Granularity |
|---|---|---|
| IM | Insufficient Modularization | Class |
| HM | Hub-like Modularization | Class |
| GC | God Component | Package |
| UD | Unstable Dependency | Package |

## Supported Coding Agents

- Codex CLI

## Workflow

CAR follows three main stages:

1. Environment Setup
2. Autonomous Coding Agent Execution
3. Independent Evaluation

The coding agent receives the target smell and its
fully qualified name. It autonomously investigates,
modifies, and validates the source code.

CAR does not impose an external planning, repair,
or replanning mechanism on the coding agent.

## Requirements

- Python 3.13 (tested version: 3.13.5)
- Git
- Bubblewrap
- Codex CLI
- Configured Codex authentication
- Java 22 or newer for static analysis
- DesigniteJava with a valid license
- RefactoringMiner
- RAVen historical reproduction environments

Historical Java and Maven versions are provided
by the RAVen environments.

## Configuration

- configs/codex.toml: coding agent permissions
- configs/tools.toml: static analysis Java configuration
- prompts/: general and smell-specific instructions
- tools/bin/: external analysis tools

External binaries, credentials, and licenses must
be configured separately.

## Running an Experiment

```bash
python3 run.py \
    --project javaparser \
    --commit 2a156ba2f477 \
    --smell HM \
    --target com.github.javaparser.printer.lexicalpreservation.LexicalPreservingPrinter \
    --agent codex \
    --retention artifacts
```

Use `--help` to inspect the available options.

An explicit model should be specified using `--model`
for controlled experiments.

An optional execution timeout can be specified
using `--timeout`.

## Independent Evaluation

CAR independently evaluates the original and
refactored source code using:

- Historical Maven reproduction scripts
- Compilation and test execution
- DesigniteJava
- RefactoringMiner
- Source tree integrity checks
- Git diff analysis

The evaluation is performed using fresh snapshots
and independent copies of the historical environment.

## Experimental Artifacts

Each execution produces artifacts containing:

- Experiment configuration
- Coding agent prompt and execution trace
- Token usage and execution time
- Baseline and refactored build logs
- Test reports
- DesigniteJava analysis
- Added and removed smells
- Metric variations
- Detected refactoring operations
- Git diff
- Experiment summary

Results are stored under experiments/.

## Storage and Retention

CAR supports two retention policies:

- artifacts: preserves experimental artifacts and
  removes eligible workspace snapshots after
  reconstruction and integrity checks.
- full: preserves all snapshots and artifacts.

The default policy is artifacts.

Snapshots associated with infrastructure failures
are retained for investigation.

## Environment Validation

Historical environments can be independently
validated without invoking a coding agent:

```bash
python3 validate_environments.py
```

## Automated Tests

```bash
python3 -m unittest discover -s tests -v
```

## Current Limitations

- Only Codex is currently integrated.
- Historical environments depend on RAVen.
- Some historical environments may require repair.
- Package metrics are aggregated from class metrics.
- Native package instability metrics are not available.
- Network access is enabled for the coding agent.
- Maven runs in offline mode, but the build sandbox
  shares the host network.
- Network access introduces potential exposure to
  historical refactoring solutions.
- Passing tests does not independently establish
  complete behavioral equivalence.
- Test modifications require additional inspection.
- Pilot executions validate infrastructure rather
  than establish general refactoring effectiveness.
