Hub-like Modularization (HM) is a class-level design
smell that occurs when both the target class's Fan-In
and Fan-Out are high. If either metric is medium or
low, HM is absent.

Reducing the number of distinct outgoing class
dependencies sufficiently to bring Fan-Out below the
high category can remove HM even when Fan-In remains
high.

Prefer reducing Fan-Out while preserving behavior,
responsibility cohesion, and public compatibility.

A dependency is not removed if the target class still
directly references it through fields, methods,
constructors, signatures, inheritance, annotations,
or other type usages.

Account for newly introduced dependencies when
evaluating the net reduction in coupling.

Avoid transformations that merely disguise coupling
or redistribute dependencies without meaningful
structural improvements.
