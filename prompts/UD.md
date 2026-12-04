Unstable Dependency (UD) occurs when the target
package depends on one or more packages that are
less stable than itself.

One way to remove this architecture smell is to
remove or reduce the dependencies between the
target package and packages that are less stable
than it.

Analyze the outgoing dependencies of the target
package and identify the relationships responsible
for the smell.

Prefer meaningful changes that reduce dependencies
on less stable packages while preserving behavior
and responsibility cohesion.

Do not introduce facades, interfaces, wrappers,
or helpers that merely disguise the original
dependency without producing a meaningful
structural improvement.
