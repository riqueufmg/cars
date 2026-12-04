Insufficient Modularization is a design smell that
occurs when a class exists that has not been completely
decomposed, and a further decomposition could reduce
its size, implementation complexity, or both.

The factors that characterize Insufficient Modularization
are considered in the following priority order:

- Too many public methods (poorly cohesive API).
- Too many general methods.
- Overly complex methods.

The goal is to reduce the size and complexity of the
target class by identifying and separating cohesive
responsibilities.

Prefer meaningful decompositions that improve
modularization rather than merely redistributing code.
