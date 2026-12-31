# Contributing

Run `python -m unittest discover -v` and `python -m tests.demo` from the source root. Both use synthetic fixtures and require no running model. Keep runtime dependencies at zero unless a change has a clear reason to add one.

For an API issue, include the command with credentials and local identifiers removed, the backend and version you can share, and a generated JSON report. Note whether the model was warm and which setting changed. Label mock results and actual backend results separately.

For a new engineering problem, propose the two prompts, dimensional conversion and short derivation. An independent reviewer should be able to verify that the physical system is unchanged and calculate the expected value without running the implementation. Keep the tolerance justified by expected rounding. Changes that affect prompts, ordering or scoring require a new pack version so baseline comparisons can reject mixed versions.

See the [release checklist and short-term roadmap](docs/maintenance.md) for work that needs field verification.
