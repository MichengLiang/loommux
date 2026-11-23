# Changelog

All notable changes to loommux are documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- Notices use the MIME type `application/vnd.workbench.notice` instead of
  `application/vnd.loommux.notice`. The type is now a convention shared with
  other hosts of IPython kernels in the workbench (kernel-wait) and with
  speakers that do not import loommux (vitals); display data carrying it is a
  notice whatever else the bundle carries, so a speaker may add `text/plain`
  for frontends that know no notices. A daemon started before this change does
  not recognize notices from kernels that publish the new type.

### Added

- A copy button beside each main and child kernel name in the resource
  console copies the exact name without changing the recycle selection.
  Success feedback survives list refreshes; clipboard failures are reported
  without claiming success.

### Fixed

- `read_output` presents `:` as the way to read a whole stream: in the tool
  description and the README, in the omission notice, and in the
  `invalid_line_range` message. The description had called that "omit
  `line_range`", which a caller whose tool schema requires the parameter cannot
  do; `:` is the same `start:stop` syntax read to both boundaries, so it needs
  no second rule. Omission and JSON `null` still read the whole stream, but they
  are no longer what the description recommends. The description also names the
  one place its coordinates part company with a Python slice: a negative end
  counts line numbers from the tail and stays inclusive, so `:-3` stops at the
  third-from-last line instead of dropping the last three. The omission notice
  gives the call where the need appears, `read_output(line_range=":")`, and no
  longer repeats the pointer in a fourth line; it is prepended to every omitted
  result, so a line there is paid on every call. `invalid_line_range` echoes the
  value it received — `line_range 'null'` is what a caller sends when its
  transport turns a JSON null into text — and states both accepted forms
  instead of the untrue "must use start:stop".

### Changed

- Automatic terminal output delivery raises its one hard limit to 8,192
  `o200k_base` tokens, from 5,000. The omission notice takes the number from
  `OUTPUT_TOKEN_LIMIT` instead of spelling it out, so the notice follows the
  constant; the two tool descriptions, the README and the design documents
  still state it in words and were updated by hand.

## [0.4.0] - 2026-10-26

### Added

- `%%loommux --attach NAME [--create]` chooses the main kernel an MCP session
  works in, on any call: NAME is found by name or id whoever else works in it,
  or opened with `--create`; without `--create` a missing name returns
  `kernel_not_found` listing the main kernels, opens nothing, and allocates no
  execution. Repeating it changes nothing, and switching releases the
  session's lease on the previous main kernel. The same first cell,
  `%%loommux --attach NAME --create`, names a new kernel and returns to it
  from a later host. Inside a kernel, `--attach` naming another kernel is a
  `UsageError`; `--create` without `--attach` is a header error. `--kernel`
  still forwards one cell, on every call.
- A call that changes the session's main kernel ends with a
  `Kernel: NAME (opened)` or `Kernel: NAME (attached; N earlier executions)`
  line, and structured results carry `binding`; `status` begins with the
  kernel's name.
- `Daemon.rename(kernel, name)` and `POST /api/resources/{id}/rename` rename a kernel
  and return the name it received, numbered when another main kernel, or a
  child kernel of the same home, has it. `loommux.rename(loommux.self, name)` is one line
  in any cell, and the kernel reads headers with its new name as its own from
  the next cell; a kernel renamed from elsewhere learns the name from the
  next answer describing it, or from a header that uses it. A name another
  kernel of the same home answers to is numbered, so none hides another.
- A named main kernel records its own retention. Snapshots report
  `retention_remaining_seconds` while it is what keeps the kernel, the console
  shows it as 保留, and the `Kernels` table as its `kept` column.
- A configuration directory shaped like an IPython profile: `config.py`, run
  once in the daemon, whose plain names are the settings (`lease_mode`,
  `named_activity_timeout_seconds`, …) and whose `resolve_workspace(launch_cwd)`
  chooses the workspace; and `startup/`. It is the nearest `.loommux` at or
  above the launch directory, as git finds `.git`, or the one `--config DIR`
  names, and the start logs which. A public name that is not a setting, or a
  setting with a wrong value, stops the start with `config_unknown_setting` or
  `config_invalid_setting`. `examples/config/codex/` and
  `examples/lease-aware-client/config/` are examples.
- The `.py` and `.ipy` files of `startup/` run in every kernel process (open,
  restart, the Windows interrupt replacement) in name order before its first
  cell, with `store_history=False`, so they take no execution number. A file
  that raises, or runs past 60 seconds and is interrupted, becomes a
  `Startup · NAME failed: …` notice and the next file still runs.
- `loommux.notify(text)` speaks to the agent apart from a cell's output, from
  the cell or its `pre_run_cell` / `post_run_cell` hooks. A notice never
  enters an output stream and is never omitted by the 8,192-token limit:
  every tool result ends with the notices no result has delivered, each once,
  labeled `In [N] · ` when it belongs to another cell and `Startup · ` when a
  startup file spoke it, before `Kernel:` and `Lease alert`; structured
  results carry `notices`. A cell still running hands out what it has said so
  far, so a result that `--silence` or `--wait` returns early already carries
  it; what the cell says later comes with a later result. A notice is cut at
  500 characters, a cell keeps ten, and how many it did not keep is said once,
  after it ends. A forwarded cell speaks its child kernel's notices again as
  `build · …` as they arrive, and the control plane's combined follow carries
  the notices said since its previous answer.
- What the environment says in a tool result, the notices, the `Kernel:` line
  and the `Lease alert`, is one text block that starts a line:
  `<loommux-notice>`, its lines, `</loommux-notice>`. A client such as Claude
  Code joins a result's blocks end to end, so separate blocks ran into output
  that did not end with a newline, the omission message among it.
- `%%loommux --silence SECONDS`: the `run_cell` call also returns once the cell
  has printed nothing for that long, still running; whichever of `--wait` and
  `--silence` comes first ends the call, and neither interrupts the cell. It is
  on by default at 10 seconds, the same as `--wait`, so a cell without a header
  waits as before and one that writes only a long `--wait` returns at a ten-second
  stall; when both expire together the result says it went silent. Any
  output message counts, before normalization, so a progress bar redrawn with
  `\r` is activity; a notice is not. The `wait` tool, `Kernel.run_cell`,
  `Kernel.wait` and the control plane's two execution routes take
  `silence_seconds`; for `wait` the silence counts from the later of the call
  and the last output. A result that returned for silence says
  `Running, silent for N s` and structured results carry `silent_seconds`.
- Every `run_cell` and `wait` result says on its first line how long the
  execution has run, from submission to its end or to now, on the monotonic
  clock: `In [7] · 54.3 s:`, whole milliseconds below a second. Structured
  results and `execution_status` carry `elapsed_seconds`. The tool descriptions
  ask for waits estimated as whole seconds from the run at hand, with this
  measurement as the correction.
- A result of a running execution shows its last five non-blank lines, each cut
  to 200 characters, and structured results carry `recent_lines`.
- The kernel's environment sets `PYTHONUNBUFFERED=1`: under `%%bash`, on plain
  pipes, a Python child held its output until it exited.
- Snapshots report `idle_since`, when the kernel last became idle, `null`
  while a cell runs; the `Kernels` table shows it as its `idle` column.
- Each lease in a resource snapshot carries `client_address`, the remote
  `[host, port]` of its session's open standalone `GET` stream as ASGI reports
  it, and `null` while no stream is open and under stdio. It is a transport
  fact: a process on the same machine can look the port up among the sockets it
  can see and learn which process holds a kernel, for example a kernel opened by
  a sub-agent that an agent started from its own kernel, where the process tree
  breaks at the MCP connection. Only the stream's address is kept, since a
  `POST` may arrive on any pooled connection.
- `Daemon.kernels(timeout=)` bounds the wait for the daemon, so code that
  asks on every cell can give up quickly on a stuck daemon.
- [Kernel Environment Tutorial](docs/kernel-environment-tutorial.md) builds a
  small environment from scratch, and `examples/kernel-environment/` is one to
  run: `tour.py` copies it to a temporary directory, starts loommux below its
  `.loommux/`, drives the tools as an MCP host would, and checks every step
  (the configuration found from the launch directory, startup files taking no
  execution number, a child kernel, notices beside omitted output, both
  panels, a broken startup file after `restart`).

### Changed

- **Breaking:** a kernel opened by name from a kernel is a child kernel of
  that kernel's main kernel, its home, instead of a globally named kernel held
  by every kernel that opened it. Names resolve inside the asking kernel's
  home, so two sessions that both open `build` get two kernels, and a child
  kernel opening a kernel opens it in the same home. A child kernel lives
  exactly as long as its main kernel is kept, by a client lease or by its own
  retention.
- **Breaking:** the client has two panels
  ([Kernel Control Surface Design](docs/kernel-control-surface-design.md)).
  The daemon keeps the registry: `kernels()` lists every kernel, inside a
  kernel too; `daemon[path]` finds and never opens; `create(path)` opens a
  child kernel or returns the one the path finds, and refuses to open a main
  kernel; `rename(kernel, name)`, `recycle(kernel, force=)`,
  `recycle_idle()` and `recycle_all()` take a path, an id or a handle. A
  kernel handle has the eight MCP tools as methods with their names and
  parameters, `run_cell`, `status`, `execution_status`, `read_output`,
  `search_output`, `wait`, `interrupt`, `restart`, plus `follow`;
  `execution=None` is the current execution, then the most recent. `Job`,
  `Kernel.run`, `Kernel.recycle` and `Kernel.rename` are gone.
- **Breaking:** a name is a path: `/main/child` and `main/child` from the
  root, a bare name from the caller's main kernel or, outside a kernel, a main
  kernel's, and an id anywhere. A kernel name may not contain `/`.
- **Breaking:** the control plane's `POST /api/resources/ensure` and
  `GET /api/resources?home=` are replaced by `GET /api/resources/lookup` and
  `POST /api/resources`; `GET /api/resources/{id}/executions/{n}/search` is
  new, `/output` takes `line_range` and `max_chars`, and `latest` stands for
  the current or most recent execution.
- **Breaking:** resource snapshots report `scope` (`main` or `child`), `home`,
  and `named` instead of `key`, `shared`, and `held_by`; the console shows the
  home, and the `Kernels` table its scope and home columns.
- **Breaking:** a loommux execution number is the number IPython gives the
  same cell, so `In [N]` in a result is `In[N]` and `_iN` inside the kernel.
  `restart` therefore clears the execution records and the next cell is
  `In [1]`; reading an execution from before the restart answers
  `execution_not_found`.
- **Breaking:** `ResourceServerSettings.from_environ()` is replaced by
  `from_values()`, which reads `config.py` names, and `create_mcp()` takes a
  `LoommuxConfig`; a `ServerFactory` receives it as its third argument.
- A session works in the main kernel that holds its lease, so the lease is
  its binding. A generated `private-<session>` name that another session's
  kernel already has is numbered instead of shared.
- A named main kernel whose connection-lease sessions all left is no longer
  retired about a minute later. The departed lease is still released when the
  reconnect grace ends, and the kernel then keeps itself for the named window
  (`named_activity_timeout_seconds`, 24 hours) after that lease's last renewal; it
  is retired when the window ends, busy or not (a running cell gets the orphan
  grace). Switching away with `--attach` clears it. An unnamed
  `private-<session>` kernel is retired with its lease as before; renaming it
  makes it named. Activity and heartbeat leases are unchanged.
- The `wait` tool waits 10 seconds by default, as `--wait` does, instead of 30;
  both defaults are defined once in `loommux.cell_header`.
- A wait a program gives may be 0, submit and return:
  `Kernel.run_cell(code, wait_seconds=0)` and the control plane's submit route
  return at once with the execution running. In 0.3.0 `Kernel.run(code,
  wait=0)` reached the session through that route, and the session refused
  every wait not greater than zero with `invalid_timeout`.
- `Kernel.run_cell` sends `wait_seconds` and `silence_seconds` only when given,
  and the control plane's submit route reads an absent one as the cell header's:
  a cell submitted from code with `%%loommux --wait 60` now waits sixty seconds
  instead of the client's ten.
- The `Lease alert` is a line of the result's `<loommux-notice>` envelope, no
  longer a block of its own.
- The console groups each main kernel's child kernels inside its card and
  replaces the 回收空闲 and 强制回收全部 buttons with selection: every kernel
  has a checkbox, the rules 已断开, 空闲 and 全部 tick boxes for review, and a
  floating bar force-recycles what is ticked. 已断开 ticks main kernels no
  session is at: every lease reconnecting or departed, or only retention
  keeping the kernel, whatever grace or retention remains. The
  `recycle-idle` and `recycle-all` routes are unchanged.

### Removed

- **Breaking:** `ResourceAddress`, `resolve_address`, and `named_address`
  from `loommux.resource`; `KernelRequest` and `connection_request` describe
  what a call asks for, and `LeasePolicy.timeout_for` takes `named=`.
- **Breaking:** the environment no longer configures loommux.
  `LOOMMUX_LEASE_MODE`, `LOOMMUX_PRIVATE_TTL_SECONDS`,
  `LOOMMUX_NAMED_TTL_SECONDS`, `LOOMMUX_HEARTBEAT_INTERVAL_SECONDS`,
  `LOOMMUX_HEARTBEAT_TIMEOUT_SECONDS`, `LOOMMUX_CONNECTION_GRACE_SECONDS`,
  `LOOMMUX_SWEEP_INTERVAL_SECONDS` and `LOOMMUX_ORPHAN_GRACE_SECONDS` are
  `config.py` names now, and `LOOMMUX_WORKSPACE_CONFIG` is `resolve_workspace`
  in `config.py`; `loommux.host_workspace_config` and the
  `workspace_config_not_absolute`, `workspace_config_not_found` and
  `workspace_config_not_file` statuses are gone with it. The
  `examples/workspace-resolvers/` files moved to `examples/config/codex/`.
- **Breaking:** `kernel_execution_count` from `status`, `execution_count`
  from the kernel part of responses, and `execution_count_at_submit` from
  `execution_status`; they existed only to tell two counts apart.

### Fixed

- Finding or opening a kernel by name answered 500 when the kernel it had resolved
  was retired before the route described it, for example a child kernel whose
  home had just been let go of; it now answers 404 as for a missing kernel.
- An interrupt sent right after a cell was submitted, before the kernel
  started it, was lost and the cell ran on: ipykernel ignores SIGINT until a
  request's handler begins. The interrupt is now held until the cell's
  `execute_input` arrives and sent then. A cell interrupted before its code ran,
  which ipykernel ends without an `execute_reply`, is reported `interrupted`
  with `KeyboardInterrupt: interrupted before its code ran` rather than
  `completed` (loommux#002).

## [0.3.0] - 2026-10-22

### Changed

- **Breaking:** the cell header grammar moved from `loommux.submission.header`
  to `loommux.cell_header`; the `loommux.submission` package is gone.

### Removed

- **Breaking:** the daemon no longer converts a triple-quoted Python literal
  holding an Apply Patch program into a plain `str` before submission. Every
  cell reaches the kernel exactly as written; pass patch text through a cell
  magic, whose body IPython delivers verbatim. The conversion did not know the
  body's language, so matching text inside a `%%bash` heredoc or a forwarded
  cell was rewritten as well.

## [0.2.0] - 2026-10-21

### Added

- The `connection` lease mode holds a lease for as long as its MCP session
  keeps the standalone Streamable HTTP `GET` stream open, so a client such as
  Claude Code keeps its kernel while it runs, however long it idles, and
  releases it about a minute after it exits, without pinging. Select it with
  `LOOMMUX_LEASE_MODE=connection`. Stdio and in-process sessions are connected
  for the life of the server process.
- Every tool result of a connection-mode session whose client never opens a
  stream (`unbound`) or keeps calling after its stream is gone
  (`stream_lost`) ends with a `Lease alert` block, the structured status
  carries `lease_alert`, and the server logs one `lease alert` warning when a
  lease enters such a standing. The lease falls back to the activity window
  instead of being released.
- `/api/resources` reports each lease's `standing`, `alert`, and
  `grace_remaining_seconds`; `remaining_seconds` and `timeout_seconds` are
  `null` while an open stream holds a connection lease.
- `/api/lease-policy`, its `PUT`, `LeaseAwareClient`, and
  `LOOMMUX_CONNECTION_GRACE_SECONDS` (default 60) carry the connection grace
  period.
- The resource console offers the `connection` mode and its grace, shows each
  lease's standing and grace countdown, and keeps a lease-signal row that
  turns red while any lease is in an alert standing.
- A cell may begin with a `%%loommux [--kernel NAME] [--wait SECONDS] [--full-output]`
  header, written in ordinary IPython cell-magic syntax. Its options control
  that one cell; another cell magic such as `%%bash` may follow it, top-level
  `await` keeps working, and IPython history records the header as written.
  A cell has one header: a second `%%loommux` line right after a header for
  this kernel is reported as a `UsageError`, so every option is read from the
  first line by both the daemon and the kernel.
- `%%loommux --kernel build` runs the rest of the cell in the kernel named
  `build`, opened on first use. Its output is relayed into the cell as it
  arrives, an error there ends the cell with a one-line `ForwardedCellError`
  below the relayed traceback, an interrupt is passed on, and a forward back
  into a busy kernel fails at once with `busy`.
- Every kernel knows its resource (`LOOMMUX_KERNEL_ID`, `LOOMMUX_KERNEL_NAME`,
  and for an HTTP server `LOOMMUX_CONTROL_URL`) and holds `loommux`, a client
  of its daemon: `loommux.kernels()`, `loommux.self`, `loommux["lab"]` with
  `run()`, `restart()`, `interrupt()`, and `recycle()`, and jobs with
  `wait()`, `status()`, `output()`, and `follow()`. `loommux.daemon.Daemon()`
  is the same client outside a kernel (default `http://127.0.0.1:8801`), and
  `close()` releases its connections.
- A kernel opened by name is held by the kernel that opened it and lives as
  long as a client lease reaches it through its holders; kernels that only hold
  each other are released. Snapshots and `loommux.kernels()` report `held_by`,
  and the console shows it.
- Control routes for programs: `GET /api/resources/{id}`,
  `POST /api/resources/ensure`, and `/api/resources/{id}/executions` with
  status, `wait`, `output`, and `combined` (follow by character offset).
- Help that IPython sends to a pager (`obj?`, `obj??`, `%%loommux?`) is part of
  the output, after the cell's other output, instead of being lost.
- On Linux and macOS, `kill -USR1 <pid>` prints every thread's Python stack to
  a loommux server's stderr without stopping it, including while its event
  loop is frozen.
- `scripts/stress.py` loads a private server with random, cancelled, and
  disconnected tool calls and a cell that forwards to a shared named kernel,
  then requires every kernel process and file descriptor to be released;
  CONTRIBUTING requires it for lifecycle, concurrency, and output changes and
  for releases.

### Changed

- **Breaking:** the `# loommux:` control comment is gone; it is an ordinary
  Python comment now. Write `%%loommux --wait 120 --full-output` as the first
  line instead. An invalid header returns `invalid_cell_header`, which replaces
  `invalid_loommux_directive`.
- **Breaking:** a resource no longer has a `crashed` lifecycle. A registered
  resource is `running` or `orphaned`. `/api/resources` reports the kernel
  separately as `kernel_state` (`running`, `restarting`, or `stopped`) with a
  `null` `kernel_pid` while no kernel runs; the console shows "restarting" or
  "not running", and the `status` tool shows `kernel: restarting` during a
  restart.
- **Breaking:** `LeasePolicy` requires `connection_grace_seconds`, and
  `LeaseAwareClient` requires a server whose `/api/lease-policy` publishes it;
  pair client and server from the same release.
- **Breaking:** the server factory given to `run_entrypoint` receives the
  control URL as a second argument (`None` for stdio).
- `POST /api/resources/{id}/recycle` answers 404 for a missing resource, as
  every other resource route does (it answered 409), and rejects a malformed
  JSON body with 400 instead of reading it as `{}`. An empty body still means
  no options.
- The sweeper releases resources that no client lease reaches, directly or
  through holders, instead of resources without a lease of their own.
- Kernels on Linux and macOS use ZMQ IPC sockets in their private runtime
  directory instead of loopback TCP ports, so no other process can take a
  kernel's port during startup, and kernels no longer log a "running over TCP
  without encryption" warning each. Windows kernels keep TCP.
- `import loommux` no longer imports the session, so loading the kernel
  extension costs each kernel about 4 ms instead of about 85 ms;
  `loommux.IPythonSession` and `loommux.__version__` resolve on first use.
- loommux declares `ipython>=9.17.1` directly: the header is located with
  IPython's own cleanup transforms.

### Fixed

- Fix a server freeze. A sweep, console refresh, or health check that read a
  resource while a restart had no kernel yet stored it as `crashed`; nothing
  reset that after the restart succeeded, and the next tool call on the
  resource retried without ever yielding the event loop, so the console, new
  connections, Ctrl+C, and SIGTERM all stopped responding.
- Serialize the `restart` and `interrupt` tools with kernel recovery. A tool
  call that arrived during a restart and found no kernel started a second
  kernel, and whichever of the two was installed first was overwritten and
  never shut down.
- A tool call that was waiting to recover a dead kernel while its resource
  was recycled continues on the address's new resource instead of failing
  with "resource was retired during recovery", as it already did when the
  recycle landed a moment later.
- Require `mcp>=1.30.0`. Older SDKs kept every MCP session the HTTP server
  ever opened: a session closed with `DELETE` was never deregistered and one
  whose client left without it was never reaped, so a long-running server
  grew with every client it had served (809 sessions retained after a
  two-minute load). 1.30.0 deregisters on `DELETE` and reaps sessions idle
  for 30 minutes, an open `GET` stream not counting as idle.
- Check kernel liveness by polling the kernel process instead of calling
  Jupyter's `KernelManager.is_alive`. That call waited on a helper thread
  without a timeout whenever the server's event loop asked (every tool call,
  sweep, and console refresh), and every idle kernel's iopub collector asked
  ten times a second.
- Close the event loops that Jupyter's blocking calls create for a kernel
  when the kernel shuts down. Each start, restart, and shutdown left loops
  that only a full garbage collection freed, which an idle server never ran:
  a server holding one kernel kept 863 file descriptors after a minute of
  load.
- Retry a failed kernel start once with a fresh process on restart and on the
  Windows interrupt replacement, as the first start already did. A restart
  that lost a port to another process failed outright.
- Record cell output in time linear in its size. Each output chunk used to
  rebuild the execution's whole retained text three times over, so a cell
  printing 10 MB in 1 KB chunks spent 44 s in loommux (now 1.5 s), and
  progress bars slowed down the longer a cell ran.
- Raise the console's muted text and green badge colors to WCAG AA contrast
  (4.35:1 and 4.43:1 before), and its policy labels from 11 px to 14 px.
- Stop demoting the console's small text twice: metric labels go from 10 px
  gray to 12 px in the ink color, and resource IDs from 11 px to 12 px.
- Document that a standard MCP `ping` renews a lease under every mode, not
  only in heartbeat mode.
- The manual FastMCP lease example accepts a `connection` policy instead of
  rejecting it as an unknown mode.

## [0.1.15] - 2026-09-10

### Fixed

- Declare the MCP SDK range that loommux is written against
  (`mcp>=1.29.1,<2`). Loommux imports `mcp.types` directly and installs its
  lease-renewal handler on the SDK's low-level ping request registry, but no
  requirement stated any of that: the SDK arrived only through FastMCP's
  `server` extra, so `loommux` depended on internals of a package whose version
  it never named.
- Document why the heartbeat hook lives on the SDK handler registry and which
  majors invalidate it, so a future dependency bump cannot move `ping` into
  FastMCP's middleware and leave leases silently unrenewed.

## [0.1.14] - 2026-09-10

### Added

- Give `LeaseAwareClient` the complete FastMCP client surface: `list_tools()`
  for discovery plus a `call_tool()` that forwards `version`, `timeout`,
  `progress_handler`, `raise_on_error`, `meta`, `task`, `task_id`, and `ttl`,
  with overloaded result types that distinguish `CallToolResult` from
  `ToolTask`. Lease awareness decorates the connection lifecycle instead of
  narrowing the ordinary client contract, so a host that registers tools
  dynamically can call them without reaching through to the private FastMCP
  client that owns the transport.

### Changed

- Make the operator label optional. Omitting it or passing `None` leaves the
  `X-Loommux-Operator` header absent, so the server keeps its session-derived
  fallback display name instead of receiving a blank operator identity.
- Extend the default private activity timeout from 30 to 80 minutes, so an MCP
  host that pauses between calls does not lose its private IPython session.
- Have the omitted-output notice name its recovery paths and the
  `# loommux: --full-output` directive, so a caller whose body was omitted sees
  how to read, search, or request the retained output without consulting
  separate documentation. The notice is now several lines; the human-readable
  size line is unchanged.

### Fixed

- Make the declared lease defaults effective. The 80-minute private activity
  timeout lived only on the settings dataclass while
  `ResourceServerSettings.from_environ()` still fell back to 30 minutes, so a
  server started without `LOOMMUX_PRIVATE_TTL_SECONDS` kept the shorter lease.
- Declare every generation-one lease duration once in `resource/policy.py` and
  resolve the settings dataclass, the environment reader, and a directly built
  policy manager against it, so the documented default, the effective default,
  and the programmatic default cannot drift apart again.
- Assert omission semantics instead of copies of the notice prose in the
  presentation tests, so the notice's guidance can change without breaking
  assertions that were only restating the previous wording.

## [0.1.13] - 2026-09-05

### Changed

- Make automatic terminal output delivery use one hard limit of 5,000
  `o200k_base` tokens instead of a line-count policy.
- Keep complete output available through `read_output` and `search_output`
  while omitting oversized automatic `run_cell` and `wait` bodies.
- Align the README, contributor guide, and pull request checklist with the
  supported Python 3.13+ baseline and the maintained example checks.

### Removed

- Remove the obsolete line-count delivery limit, its response field, omission
  reason, formatter, tests, and documentation.
- Remove the tokenizer fallback that substituted an unrelated delivery policy
  when token counting failed.
- Removed obsolete Pueue engine, Rust MSRV, and deleted AsciiDoc audit jobs from
  GitHub Actions.

### Fixed

- Tokenizer failures now propagate instead of silently changing the output
  delivery policy.
- Make the HTTP resource integration test terminate its temporary server with
  Windows-compatible process APIs.
- Keep the external Streamable HTTP subprocess integration test on Linux, where
  its process-lifecycle harness is supported, while Windows continues to run
  the in-process MCP and platform-specific kernel tests.
- Make the shared-lease state-machine test deterministic instead of relying on
  sub-30-millisecond sleeps that vary across hosted operating systems.

## [0.1.12] - 2026-09-05

### Added

- Added session-private and named shared logical kernel resources with
  independent execution histories and client leases.
- Added activity and standard MCP-ping lease policies, policy generations,
  orphaned-execution reclamation, and lazy recovery after kernel crashes.
- Added a lease-aware Streamable HTTP client, HTTP resource APIs, and a
  dependency-free management console.
- Added a runnable `examples/lease-aware-client` guide covering automatic and
  manual FastMCP client cooperation for heartbeat leases.

### Changed

- The eight MCP tools now route to the resource selected by the current MCP
  session instead of sharing one process-global IPython session.
- Kernel restart preserves logical resource identity while resource recycle
  retires the complete session and its retained history.
- Refined the public documentation to keep implementation details behind the
  IPython-oriented MCP operation model.

### Fixed

- Constrained the FastMCP dependency to the validated 3.x API range so release
  builds do not silently resolve an incompatible future major version.

### Removed

- Removed the fully deprecated Pueue engine documentation suite, generated
  diagrams, documentation audit script, and README instructions. Loommux now
  presents only its supported persistent IPython resource model.

## [0.1.11] - 2026-07-24

### Fixed

- Skip the POSIX-only `%%bash` cell-magic test on Windows, where IPython cannot
  provide a Bash shell.

## [0.1.10] - 2026-07-24

### Removed

- Removed the optional local browser monitor, including its React and Hono
  application, event publisher, background delivery thread, environment
  configuration, and monitor-specific tests.
- Removed monitor-specific CI checks and documentation.

### Changed

- MCP tool calls and execution lifecycle handling no longer create monitoring
  side effects such as local HTTP delivery attempts or background event queues.
- PyPI releases now validate that a versioned tag matches the package version,
  run the complete Python quality gate, and validate distribution metadata
  before upload.
- Declared Pillow as a development dependency so rich presentation tests run
  in a clean CI environment.

[Unreleased]: https://github.com/MichengLiang/loommux/compare/v0.4.0...HEAD
[0.4.0]: https://github.com/MichengLiang/loommux/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/MichengLiang/loommux/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/MichengLiang/loommux/compare/v0.1.15...v0.2.0
[0.1.15]: https://github.com/MichengLiang/loommux/compare/v0.1.14...v0.1.15
[0.1.14]: https://github.com/MichengLiang/loommux/compare/v0.1.13...v0.1.14
[0.1.13]: https://github.com/MichengLiang/loommux/compare/v0.1.12...v0.1.13
[0.1.12]: https://github.com/MichengLiang/loommux/compare/v0.1.11...v0.1.12
[0.1.11]: https://github.com/MichengLiang/loommux/compare/v0.1.10...v0.1.11
[0.1.10]: https://github.com/MichengLiang/loommux/compare/v0.1.9...v0.1.10
