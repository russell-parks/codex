# Repo-local named worktrees (fork feature)

Use `codex --worktree-name feat/example-change` for a reusable named checkout at
`<primary-repository>/.worktrees/feat/example-change`, on the exact branch
`feat/example-change`. Starting from a nested directory preserves that directory
inside the destination. Starting from another linked checkout still places the
new checkout under the primary repository, rather than nesting worktree pools.

This extends the existing downstream named-worktree feature. Plain `--worktree`
keeps its upstream-style managed detached layout and absolute root setting; this
change does not alter the closed-source Desktop UI.

Existing `.codex/worktrees/<name>` checkouts are reused in place when requested.
New named checkouts use `.worktrees/<name>`. Existing branches can be reused; Git
refuses a branch checked out elsewhere. Names use safe Git branch components,
including conventional type/description names, without empty, dot, traversal or
lock-file components. The local Git exclude file covers both layouts, without
changing tracked ignore files or backup settings.

Listing and ownership recognize registered checkouts in both named layouts and
require branch/path agreement. Symlinked roots/parents and unrelated Git checkouts
are rejected. Removal preserves the existing dirty/ignored-file guards. No branch
is automatically pushed or deleted: follow the source durability policy before
retiring a checkout or excluding it from backups.

Git worktrees share Git metadata and are not independent backups. A clean checkout
or pushed Git pointer does not prove that LFS payloads, ignored assets or manual
changes have been saved remotely.
