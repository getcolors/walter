# Walter

Walter provisions one Google Cloud, OCI, Hetzner or AWS development machine and its user environments
using Python and [PocketDeploy](https://github.com/pocketcontext/pocketdeploy).
There is no Terraform/OpenTofu, Ansible or Clojure orchestration. Nix, asdf, Git,
OpenSSH, Google Cloud CLI and downloaded tool installers remain external tools.

This repository owns the reusable package, canonical skill, tests and generic
configuration. The active deployment lives in
[getcolors/walter-ampere](https://github.com/getcolors/walter-ampere), with its own
configuration, pinned launcher and private controller state. Historical Walter
deployments retain their independent pins and state.

## Setup

Install uv, OpenSSH, gcloud and GitHub CLI. Authenticate Google Application Default
Credentials for the configured project and authenticate `gh` as `github-account`.
From a deployment checkout, use its copied, immutable `walter` launcher:

```sh
./walter --help
./walter plan
./walter status
./walter ssh
```

For a new deployment, start with [examples/colors.yml](examples/colors.yml), select
its own profile and provider scope, and copy the pinned launcher from
`skills/walter/walter`. Initialize only a new deployment with `./walter init`.
After reviewing the plan and obtaining authorization for provisioning:

```sh
./walter vault-save
./walter converge --verbose
./walter vault-save
```

Source development uses `uv sync --locked --extra test` and `uv run walter`.
Running source commands does not update a deployment's immutable launcher pin.

Run without arguments for help. Configuration defaults to `colors.yml` in the
current directory; use `-f /absolute/path/colors.yml` to select another deployment.
`plan` and `converge --dry-run` read cloud resources without creating authority.
The plan describes infrastructure changes and intended user reconciliation;
it does not predict every package-manager change.

## Configuration

The existing `google-*` and tooling keys remain the desired-state vocabulary.
They normalize into PocketDeploy's `gcp-*` settings internally. `provider-compute`
is `google` (default), `oci`, `hcloud` or `aws`. OCI uses PocketDeploy's `oci-*` keys unchanged
(`oci-shape`, `oci-ocpus`, `oci-memory-in-gbs`, `oci-boot-volume-size-in-gbs`,
`oci-boot-volume-vpus-per-gb`, placement and authentication); fields for the other
provider are rejected. OCI owns its instance, boot volume and network security
group inside an existing subnet. Local SSD scratch is Google-only. The durable `profile` supplies the
resource-name prefix. New names use `<profile>-<component>-<purpose>`, omitting
redundant components, with immutable provider IDs and ownership labels recorded
separately. Environment overrides follow PocketDeploy; recorded state identity
must still match the resulting profile and provider scope.

Hetzner uses `provider-compute: hcloud`, `hcloud-server-type: cx23`,
`hcloud-location: nbg1` (Nuremberg), and `hcloud-image: ubuntu-24.04`.
Install the `hcloud` CLI and privately set `COLORS_PAR_HCLOUD_TOKEN`.
PocketDeploy owns the server, firewall and bootstrap SSH registration;
`compute-network-mode` must be `none`. Local SSD scratch is unavailable.

AWS uses `provider-compute: aws` with PocketDeploy's `aws-*` keys unchanged:
`aws-profile` (a named AWS CLI profile; credentials stay in `~/.aws`, never in
`colors.yml` or `.envrc.private`), `aws-region`, `aws-subnet-id` (an existing
subnet routed to an internet gateway; the instance gets a public IPv4 address),
`aws-instance-type` (default `t3.small`), optional `aws-image-id` (default: Canonical's current Ubuntu 24.04
AMI for the instance architecture, resolved once through SSM and then pinned in
state), `aws-root-volume-size-gb` (default 50), `aws-root-volume-type` (default
`gp3`), `aws-nested-virtualization` (default false) and optional
`aws-threads-per-core` (1 or 2). Install the AWS CLI v2. PocketDeploy owns the
instance, its encrypted root volume and a security group in the subnet's VPC; it
does not own the VPC or subnet. The security group admits `walter-ssh-sources` on
TCP 22, and on TCP 2022 when Eternal Terminal is installed; no HTTP rules are added.
Local SSD scratch is unavailable. The default `ubuntu` SSH user and cloud-init
bootstrap match Hetzner. For example, an x86_64 machine that can run Firecracker
microVMs (nested KVM is offered on the c8i, m8i and r8i families):

```yaml
provider-compute: aws
aws-profile: example
aws-region: eu-central-1
aws-subnet-id: subnet-0123456789abcdef0
aws-instance-type: m8i.xlarge
aws-root-volume-size-gb: 100
aws-nested-virtualization: true
aws-threads-per-core: 1
```

`aws-threads-per-core: 1` disables SMT, so `m8i.xlarge` presents two vCPUs.
Changing the instance type, image, subnet, root volume, nested virtualization or
threads per core after creation blocks `converge`; PocketDeploy neither resizes nor
replaces the instance. Walter never enables kernel same-page merging (KSM); Ubuntu
leaves `/sys/kernel/mm/ksm/run` at 0, as Firecracker recommends.

Existing `google-network` and `google-subnet` are required infrastructure
references (both default to `default`). Region/zone must agree. Walter owns only
its VM, boot disk and firewall rules; it does not own the network or subnet.
SSH sources default to all IPv4 addresses; set `walter-ssh-sources` to narrower
CIDRs when appropriate. The shared HTTP/HTTPS firewall rule is disabled.
Inherited network firewall rules can grant broader access.

N4A uses ARM64 Ubuntu, `hyperdisk-balanced` and `GVNIC`. C4A `-lssd` shapes require
their fixed `google-local-ssd-count`; `local-ssd-scratch: true` mounts one disposable filesystem at `/scratch` and
bind-mounts `/home`, `/nix`, `/tmp`, `/var/tmp`, `/var/lib/docker` and
`/var/lib/containerd` onto it. This layout requires a fresh machine. The boot disk
retains the OS, configuration, logs and Walter metadata. Mounts precede user setup,
temporary-file initialization and dependent services. The helper refuses foreign
filesystems and unsafe ownership. Local SSD data is disposable.

Walter uses PocketDeploy's configuration normalization, deployment sessions,
operation journal, compute deletion, `.colors.sqlite`, `.ssh/` authority and local lock.
Pinned SSH transport is prepared before parallel user work. Aliases live in the
owned snippet `~/.ssh/config.d/00-walter-<profile>.conf`, written under PocketDeploy's
common lock; `~/.ssh/config` is never rewritten and must load `Include config.d/*`
at top level or under `Host *`, before options that apply to the aliases. An owned block left in
`~/.ssh/config` by an older Walter is refused until moved into that snippet.
By default (`state-lock: local`) one controller at a time is supported. With
`state-lock: vault`, controllers on several machines coordinate through
PocketDeploy's exclusive VaultContext lease (see Vault recovery below). There is
no backend bucket. Missing state or authority requires recovery, not adoption by name. Host bootstrap keys rotate
before application credentials are transmitted. `ssh-install` refreshes owned
primary/seat aliases; `ssh-uninstall` removes only aliases. `ssh` resolves the live
owned address and supports `--ssh-command` for explicit commands.

`clone-orgs` discovers non-archived, non-fork repositories. `clone-repos` names
explicit repositories, including archived repositories or forks when requested:

```yaml
clone-repos:
  - basecamp/once
  - pocketbase/pocketbase
  - benbjohnson/litestream
  - ilbertt/nibrun
  - ilbertt/nibrunner
```

The combined list is deduplicated and cloned with two workers per user into
`~/code/<owner>/<repo>`. Existing checkouts are preserved without automatic pulls.

Include `gcc` and `gnumake` in `nix-packages` for C and CGO builds driven by
`make`, such as Go projects; Walter adds `build-essential` only for asdf Python.

Include `eternal-terminal` in `nix-packages` to install the client for each user
and configure the root-owned Nix server profile and `et.service`. TCP 2022 uses
the same source CIDRs as SSH. On OCI Ubuntu images, Walter also inserts a
`walter-et` accept rule ahead of the persisted host-firewall reject rule. With ET installed on your client, connect through
Walter's SSH aliases using `et walter-ampere`, `et walter-ampere-jack` or
`et walter-ampere-rose`.

## uv

Set `uv: true` to install the latest standalone uv for each user with Astral's
official installer into `~/.local/bin`, without editing shell profiles. Walter
installs it only when `~/.local/bin/uv` is missing and verifies `uv --version`;
upgrade with `uv self update`. The standalone binary works with a changed `HOME`,
unlike an asdf shim. The option defaults to false and cannot be combined with an
asdf `uv` entry. Walter does not remove asdf tools dropped from configuration: on
an existing machine, run `asdf plugin remove uv` and delete the `uv` line from
`~/.tool-versions` so the asdf shim no longer shadows `~/.local/bin/uv`.

## Google Workspace CLI

Set `gws: true` with a configured `nodejs` entry in `asdf-tools` to install
`@googleworkspace/cli@0.22.5` globally through each user's asdf npm runtime.
Walter refreshes the Node.js shims and verifies `gws --version`. Matching package
versions are retained on repeat convergence; a different version is replaced by
the pinned version. The option defaults to false.

```yaml
gws: true
asdf-tools:
  - name: nodejs
    version: latest
    plugin: https://github.com/asdf-vm/asdf-nodejs.git
```

Authenticate separately as the intended user with `gws auth login --services drive`.
Walter does not seed Google Workspace credentials or run OAuth login.

## Shared Go

`go-version: 1.27.2` installs the official checksum-pinned Go distribution once
at `/usr/local/go`. The remote architecture selects Linux ARM64 or AMD64;
unsupported architectures fail before replacing the existing installation.
Downloads are verified and extracted into a fresh staging tree before replacement.
The compiler is root-owned and readable/executable by all users. Bash and Fish
receive Go paths, with `go` and `gofmt` also linked into `/usr/local/bin`.
Each user retains their own `~/go/bin`, module cache and build cache.
Only releases with checksums pinned in Walter are accepted.

## Memory protection

Every machine runs [earlyoom](https://github.com/rfjakob/earlyoom) so memory
pressure kills a process instead of hanging the host. `swap-gb` (default 8,
0 to 64) sizes a swap file at `/swapfile` with one `/etc/fstab` entry;
`/etc/sysctl.d/90-walter-memory.conf` sets `vm.swappiness = 10` and
`vm.vfs_cache_pressure = 50`. earlyoom sends SIGTERM when available memory and
free swap are both below 10% (SIGKILL below 5%), avoids SSH, systemd, Docker,
Eternal Terminal, tmux, Zellij and Nix daemons, and prefers Node, Bun, Java, Go
and compilers. Python is not preferred: it matches Walter's provisioner and
system daemons such as unattended-upgrade. Avoid and prefer only bias victim selection. systemd
drops backslashes from `/etc/default/earlyoom`, so its patterns contain none.

Walter records its swap file in `/var/lib/walter/swap.json`. It adopts an
existing root-owned `/swapfile` only when it already has a swap signature and
exactly the configured size, and refuses any other file or `/swapfile` fstab
entry. A new swap file requires an ext4 or xfs root filesystem and must leave
10% of it free. Changing `swap-gb` turns the recorded file off and recreates it;
`swap-gb: 0` removes it. Turning swap off fails, rather than forcing pages back,
when memory cannot hold them. Swap Walter did not record is never changed.

## Private settings

Every variable assigned in `.envrc.private` must start with **`COLORS_PAR_`**.
Keep the file private and ignored. Values never belong in `colors.yml`, command
arguments, logs or Git. Load private settings in your trusted shell; the CLI does
not source shell files. Atuin requires:

```sh
export COLORS_PAR_ATUIN_PASSWORD=""
export COLORS_PAR_ATUIN_KEY=""
```

Fill the values privately. `COLORS_PAR_*` overrides for supported configuration
fields follow the shared Colors convention. Unrelated environment variables are
not copied into desired state. Google and GitHub authenticate through their CLI
credential stores; VaultContext uses its already configured client session.

Convergence verifies the current `gh` account and transfers its token only when a
configured remote login lacks the expected GitHub identity. It does not create a
new GitHub OAuth grant. Tokens travel through SSH stdin, never argv or SQLite.
Deleting a VM does not revoke the underlying GitHub credential.

Optional agent seeding reads only the named credential files for Claude, Codex and
Pi, never transcript directories. Existing remote credential files are preserved.
Seat users have private homes and no sudo or Docker-group access. They share the
configured GitHub/agent identities and host networking; seats are not separate
cloud or service accounts. The primary user remains privileged.

## Convergence and recovery

The workflow is preflight → local keys → compute → verified host trust →
bootstrap → dependency-driven software provisioning → finalization → local aliases.
Bootstrap prepares prerequisites, scratch storage and private accounts. Go, Docker,
cloudflared and Nix then install concurrently. Nix consumers start as soon as Nix and its
pinned revision are ready; Docker and Eternal Terminal do not block user setup.
Each user's package transaction precedes independent Git and runtime branches.
The primary user's asdf installation resolves `latest` versions once for all users.
Shell configuration, agent installers, credentials, dotfiles, Emacs launching and
Atuin follow the user's Git/runtime branches and shared Go verification.

Cloudflared 2026.10.0 installs system-wide at `/usr/local/bin/cloudflared` from
an official Linux ARM64 or AMD64 binary with a pinned SHA-256 checksum. The
installer verifies the staged binary before atomic replacement and retains an
existing verified matching installation. It does not use APT/dpkg, so it can run
alongside Docker installation. No tunnel or service is configured. Finalization
waits for cloudflared and all other provisioning tasks to succeed.

```mermaid
flowchart TD
    preflight --> keys --> compute --> trust[verified host trust] --> bootstrap
    bootstrap --> go[install-go]
    bootstrap --> docker[install-docker]
    bootstrap --> cloudflared[install-cloudflared]
    bootstrap --> nix[install-nix] --> resolve[resolve-nix]
    resolve --> et[install-et]
    resolve --> packages[user-packages: each user]
    packages --> asdf[resolve-asdf: primary packages only]
    packages --> runtime[user-runtime: each user]
    asdf --> runtime
    packages --> github[user-github: each user]
    runtime --> finish[user-finish: each user]
    github --> finish
    go --> finish
    finish --> finalize
    docker --> finalize
    cloudflared --> finalize
    et --> finalize
    finalize --> aliases[local aliases]
```

Each user's runtime waits for their own packages and the shared asdf resolution.
`user-finish` includes shell paths, configured agent CLI installers (including
Codex and Claude Code), credential seeding, dotfiles, Emacs and Atuin. Agent CLI
installers run sequentially within a user task; different users run concurrently.

At most six remote tasks run at once, with two clone workers per active Git task.
Compilation remains limited to one job per user. User tasks run in separate
processes with permanently dropped privileges. Machine/resource locks and a
convergence token reject conflicting or delayed tasks; focused convergence commands
retain exclusive machine access. Failure stops new tasks and drains running work
before returning. Progress is recorded per task; successful convergence includes
relative start/finish timings under `provisioning.task_timings`.

Nix uses one resolved nixpkgs `nixos-26.05` revision. Atuin uses its official release binary installer,
`https://github.com/atuinsh/atuin/releases/latest/download/atuin-installer.sh`,
run as each user without the setup wrapper that registers coding-agent hooks.
It installs the current upstream release in `~/.atuin/bin` when absent. Walter
verifies it before removing any previous Nix Atuin entry and includes its directory
in Bash, Fish and provisioning PATHs. Existing installations are retained on
repeat convergence; history and credentials are preserved. Nix/asdf and standalone agent installers
configure each home. Focused commands operate on the recorded
owned machine. With `dotfiles: true` (default false), the controller renders the
Ubuntu profile of the pinned [getcolors/dotfiles](https://github.com/getcolors/dotfiles)
package and sends the files to each user. Only missing files are seeded, once per
home: the `~/.local/state/walter/dotfiles` stamp leaves homes seeded earlier, and
later edits, unchanged. Symlinked or conflicting destinations are refused before
any write. No dotfiles checkout or GitHub access is required; the retired
`dotfiles-checkout` key is rejected. Emacs package warming runs asynchronously alongside Atuin synchronization; inspect
`~/.local/state/walter/emacs-packages.log` for completion.

Walter does not install or remove coding-agent hooks. Existing agent configuration
is preserved. Shell history initialization is managed by dotfiles or user
configuration; the configured Fish dotfiles already run `atuin init fish`.

`vault-id` selects a dedicated vault; `vault-command` selects its installed CLI.
The user must authenticate and unlock it. `vault-save` is an explicit checkpoint
of private bindings, operator/bootstrap keys, known hosts and SQLite. It does not
back up the remote home directories or boot volume. Preserve remote work separately.
Save after successful mutations and after failures that changed resource state.

```sh
./walter vault-restore --document DOCUMENT --version VERSION \
  --destination /absolute/recovery/directory
```

Place the deployment's `colors.yml` from Git in the destination first. It may
differ from the configuration used when the checkpoint was saved: `colors.yml` is
desired state, so checkpoints record neither its hash nor a Git commit, and
converging or saving with uncommitted edits is fine. Restore never runs a
deployment or sources private bindings. Review `plan` before takeover. Old recovery
checkpoints may require reconciliation against live resources.

### Several controllers: `state-lock: vault`

```yaml
vault-id: YOUR_DEDICATED_VAULT_ID
state-lock: vault          # default: local
state-lock-ttl: 900        # lease seconds, 30–3600; renewed every ttl/3
state-lock-label: alice@laptop  # optional; --label overrides; plaintext, no secrets
```

This uses PocketDeploy's vault lease unchanged and requires a VaultContext
release with vault locks (`2026-11-20.1` or later) and an unlocked session.
`init`, `converge`, `converge-nix`, `converge-asdf`, `delete`, `ssh-install` and
`vault-save` acquire the lease, compare the local recovery set with the vault
receipt, prove the lease before each converge stage, checkpoint the set (files
first, SQLite last, fenced) after state changes and before provider requests,
save a final checkpoint (including failed runs) and release it. `vault-save` is
that fenced checkpoint; unfenced saves are refused once a vault has been locked.
`plan`, `status` and `ssh` never take the lease; `status` reports its holder.

A held lease fails at once with `vault_lock_held` and the holder's label. A local
set that is behind the vault fails with `vault_local_mismatch`; run the command
again with `--restore` to restore the last committed checkpoint under the lease
first. If private bindings were restored, refresh the trusted shell and rerun.
`--restore` needs a machine that has synced before. On a new machine, clone the
deployment repository, unlock VaultContext, find the state document's current
version with `./walter lock-status`, run `./walter vault-restore --document
DOCUMENT --version VERSION`, then operate normally: the first locked run adopts
the restored ledger after verifying it matches the vault.

```sh
./walter lock-status
./walter lock-break --observed-generation N --reason crashed --yes  # owner only
./walter converge --force-lock --observed-generation N --reason crashed --yes
```

The first locked run adopts an existing dedicated vault only when its documents
match the local ledger; save a checkpoint with the previous release first. The
vault must hold exactly one deployment. `vaultcontext lock clear-policy` (owner
only) allows unfenced saves again.

Deletion requires `compute-prevent-destroy: false`. Review `delete --dry-run`,
then `delete` removes owned compute, boot storage, firewall rules and local SSH
keys/aliases. It retains the SQLite receipt, configuration and Vault history.
Deletion destroys remote work; recovery checkpoints do not contain that work.

## Failure diagnostics

Failures report validated operation names, categories, exit codes or signals,
elapsed time and recognized HTTP status codes. Walter attaches task and user
context from the controller. Atuin failures recognize a small set of HTTP and
transport signatures; unrecognized errors retain their exit status without a
speculative cause. Failed-operation evidence remains in controller history after
successful retries.

Command arguments, stdout/stderr, provider bodies, URLs, credential paths and
exception text remain private. Remote diagnostics are allowlisted before they
cross the controller boundary. There is no output masking or excerpt mode.
PocketDeploy owns the shared schema, transport and history support; Alice uses
the same schema for provisioning, Transmission RPC and file-copy failures.

For an explicitly authorized Atuin investigation, set
`COLORS_PAR_ATUIN_SYNC_CAPTURE=true` for convergence. This captures only
`atuin sync`, never interactive login or credential inputs. Each user’s latest
attempt is written to `~/.local/state/walter/atuin-sync.json`; each output stream
retains a bounded tail and records whether it was truncated. The file contains
unmasked output and is readable only by its owner and root. Normal CLI results
and controller history continue to contain structured diagnostics only.
Read the capture through authorized SSH access before retrying, since the next
captured attempt replaces it. Remove it after the investigation. The option is
off by default and can also be set with `atuin-sync-capture: true` in configuration.

Walter requires Atuin 18.18.0 or newer on the effective user PATH. After the first
successful compatible sync, it runs `atuin store rebuild history` once and writes
a completion marker. This repairs history records downloaded by an older client
before that client rejected the v2 format. A failed sync or rebuild never writes
the marker; ordinary retries remain explicit.

## Development

```sh
uv sync --locked --extra test
uv run pytest -q
uv build
uv run python scripts/test-launcher.py
```

Synthetic tests cover configuration, controller behavior, secrets, privilege
boundaries, local aliases and scratch recovery. Shared cloud/SSH tests live in
PocketDeploy. Historical package verification is recorded in
[docs/verification.md](docs/verification.md). Deployment records live in each
deployment repository, such as
[walter-ampere](https://github.com/getcolors/walter-ampere).

For an authorized deployed-machine check, run `uv run python scripts/verify-live.py
-f /absolute/path/to/deployment/colors.yml`.
After fresh provisioning, run `uv run python scripts/verify-atuin-hooks.py
-f /absolute/path/to/deployment/colors.yml` to check
agent-hook absence and interactive Fish integration for every configured user.
Both commands report allowlisted verification results without configuration contents.
