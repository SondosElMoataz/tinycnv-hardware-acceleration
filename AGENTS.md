# Repository standards

## Workflow

- Read [docs/PLAN.md](docs/PLAN.md) and the relevant
  [technical requirements](docs/requirements.md) before starting work.
  For implementation, resume the first incomplete task whose dependencies are
  complete, unless the user specifies a different scope. Do not implement tasks
  during review or repository-maintenance requests.
- The assigned scopes are model implementation, training and quantization, and
  Timeloop/Accelergy dataflow exploration (`timeloop/`, `results/timeloop/`). Do
  not implement workload/Roofline/Amdahl analysis, GPU benchmarking, RTL or FINN
  compilation. Coordinate shared artifacts without assuming ownership of model
  export; export responsibilities remain open until assigned.
- Verify each task against its acceptance criteria before marking it done.
  Update its status and concise verification evidence in the plan after
  completion. If blocked, record the missing prerequisite without claiming
  success. Keep this the only execution plan; omit development journals.
- Load relevant project skills. For technical reviews, use
  [.claude/skills/technical-review/SKILL.md](.claude/skills/technical-review/SKILL.md),
  the canonical definition shared through both agents' discovery directories.
- Use plan mode, where available, for substantial numerical, architectural or
  cross-platform changes. Use independent reviews when complexity warrants
  them; verify findings before applying changes. Keep routine work direct and
  avoid unnecessary agents, hooks or workflow infrastructure.

## Engineering and documentation

- Inspect relevant files, existing tests and working-tree changes before
  editing. Preserve unrelated work.
- Verify version-specific framework APIs against installed dependencies or
  official documentation. Do not invent APIs or compatibility claims.
- For substantial changes, establish acceptance criteria and implement small,
  independently verifiable steps. Use test-driven development for behavior
  changes: add a failing test, implement the smallest correction, then refactor
  while tests pass. Do not add tests that merely mirror implementation details.
- Keep changes focused. Prefer direct, readable implementations and meaningful
  names; avoid speculative features, wrappers and premature abstractions.
- Preserve numerical correctness, public interfaces and working behavior.
  Comments should explain non-obvious mathematics, constraints or trade-offs;
  docstrings and type annotations should add useful interface information.
- Write concise technical documentation for developers and researchers. Remove
  conversational history, agent references, personal details, task coordination,
  generic filler and obsolete checklists from ordinary project documentation.
- Review all new or modified Markdown for clarity, accuracy and repetition.
  Keep README instructions current, use relative internal links, and update
  existing documents before creating another. Add a document only for a clear
  technical purpose; keep execution progress in the plan.
- Preserve attribution, licenses, required AI-use disclosures, course constraints,
  mathematical reasoning, experimental evidence and reproducibility details.
  Never fabricate results or present proposed choices as measured findings.
- Treat the assignment PDF as the course requirements source. Preserve the
  model, precision, common-checkpoint and comparison constraints summarized in
  [docs/requirements.md](docs/requirements.md). Record unresolved ambiguities.
- Use Python 3.12 and uv. Manage dependencies through `pyproject.toml` and
  `uv.lock`; do not use pip or add requirements files. Select exactly one of
  `--extra cpu` and `--extra gpu` for sync/run commands. Do not edit lockfiles
  manually or change dependencies for unrelated cleanup.
- Use Timeloop v3.0.3 and Accelergy 0.3 syntax (`version: 0.3`); do not introduce
  v4 keys. Keep physical parameters in `timeloop/arch/`, hardware rules in
  `timeloop/constraints/hardware.yaml` and dataflow definitions in separate
  constraint files. ERT energies are relative units for ranking dataflows, not
  power estimates.
- Keep FINN, Timeloop/Accelergy and Vivado environments separate. Retain final
  artifacts, configurations and results; exclude datasets, intermediate
  checkpoints, secrets and generated builds. Record numerical conventions,
  benchmark boundaries and relevant hardware/software versions with experiments.
- Run checks appropriate to the change and report their limits. Use
  `uv lock --check` for dependency consistency and
  `uv run --locked --extra cpu ruff check .` for Python linting. Run pytest when
  tests exist; do not add placeholder tests or abstractions to fill empty folders.
- Do not commit, push, rewrite history or perform destructive Git operations
  without explicit authorization. When requested, use concise descriptive commit
  messages.
- Review the final diff for correctness, scope and unnecessary content. Report
  failed checks and checks not performed.
