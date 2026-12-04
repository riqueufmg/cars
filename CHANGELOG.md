# CAR Changelog

## 2026-12-04 — Large CSV Field Support

### Problem

DesigniteJava successfully completed the analysis of
Apache Accumulo, but CAR rejected ArchitectureSmells.csv
because the Description field exceeded Python's default
CSV field size limit of 131,072 characters.

The largest field contained 173,658 characters.

### Changes

- Added tools/csv_utils.py as a shared CSV reader.
- Increased the minimum CSV field size limit to
  10,485,760 characters.
- Updated all five CSV reading locations.
- Improved CSV validation error reporting.
- Added four automated regression tests.

### Modified Components

- evaluation.py
- tools/analysis_utils.py
- tools/package_metrics.py
- validate_environments.py

### New Components

- tools/csv_utils.py
- tests/test_csv_utils.py

### Validation

- All 16 automated tests passed.
- Both Accumulo architecture smell CSV files were
  successfully validated.
- The failed evaluation was recovered using existing
  DesigniteJava artifacts.
- No additional coding agent invocation was required.
- No additional Maven build was required.
- The final recovery took 2.36 seconds.

### Recovered Experiment

- Project: accumulo
- Commit: 9c50447bc02f48684199bdec6b945a65e57d4edc
- Smell: Insufficient Modularization
- Target: org.apache.accumulo.tserver.tablet.CompactableUtils
- Evaluation status: success
- Target smell removed: yes
- Design and architecture smells introduced: 0
- Detected refactorings: 17

### Technical Notes

The CSV field size limit is global to the Python process.
The shared reader preserves higher limits when already
configured.

The correction is generic and does not introduce any
repository-specific behavior.

## 2026-12-04 — Initial MVP

- Initial commit: 41b9b9f
- Codex CLI integration.
- Support for IM, HM, GC, and UD.
- Independent compilation, testing, and static analysis.
- Historical environment integration with RAVen.
- Automatic artifact retention.
- Twelve automated tests.
