God Component (GC) is a package-level architecture
smell characterized by an excessively large component
that concentrates too many classes or responsibilities.

The goal is to reduce the size and structural complexity
of the target package through meaningful decomposition.

Consider the internal relationships among classes,
incoming and outgoing dependencies, and the cohesion
of responsibilities within the target package.

Prefer decompositions that keep strongly related
classes together and avoid unnecessary coupling,
visibility changes, and package fragmentation.

Do not merely relocate the entire problem to
another package.
