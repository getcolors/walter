"""Walter's small desired-state vocabulary mapped into PocketDeploy."""
import os
import re
import shlex
from pathlib import Path
from urllib.parse import urlsplit

from blue.cli import load_yaml, read_pars
from pocketdeploy import config as deployment
from pocketdeploy.common import DeployError
from .go_install import CHECKSUMS

GOOGLE = {
    'project': 'project', 'zone': 'zone', 'network': 'network', 'subnet': 'subnet',
    'machine-type': 'machine-type', 'image-id': 'image', 'image-project': 'image-project',
    'image-family': 'image-family', 'boot-disk-type': 'boot-disk-type',
    'boot-disk-size-gb': 'boot-disk-size-gb', 'nic-type': 'nic-type',
    'local-ssd-count': 'local-ssd-count', 'auth': 'auth', 'account': 'account',
}
# OCI fields keep PocketDeploy's names and pass through unchanged.
OCI = {'oci-config-file-profile', 'oci-region', 'oci-compartment-id', 'oci-subnet-id',
       'oci-availability-domain', 'oci-image-id', 'oci-auth', 'oci-shape', 'oci-ocpus',
       'oci-memory-in-gbs', 'oci-boot-volume-size-in-gbs', 'oci-boot-volume-vpus-per-gb'}
# AWS fields keep PocketDeploy's names and pass through unchanged.
AWS = {'aws-profile', 'aws-region', 'aws-subnet-id', 'aws-instance-type', 'aws-image-id',
       'aws-root-volume-size-gb', 'aws-root-volume-type', 'aws-nested-virtualization',
       'aws-threads-per-core'}
HCLOUD = {'hcloud-server-type', 'hcloud-location', 'hcloud-image', 'compute-network-mode'}
DEFAULTS = {'workdir': '.colors', 'provider-compute': 'google', 'users': [],
            'compute-prevent-destroy': True, 'walter-ssh-sources': ['0.0.0.0/0'],
            'gws': False, 'uv': False, 'dotfiles': False, 'atuin-sync-capture': False, 'local-ssd-scratch': False, 'go-version': '1.27.2',
            'swap-gb': 8}
GOOGLE_DEFAULTS = {'google-auth': 'application-default', 'google-network': 'default',
                   'google-subnet': 'default', 'google-nic-type': 'GVNIC',
                   'google-local-ssd-count': 0}
TOOLS = {'github-account', 'git-email', 'emacs-config-repo', 'emacs-config-dest',
         'nix-packages', 'agent-tools', 'login-shell', 'asdf-tools', 'corepack-packages',
         'clone-orgs', 'clone-repos', 'atuin-username', 'seed-agent-credentials'}
SHARED = {'state-file', 'ssh-user', 'ssh-private-key-file', 'ssh-public-key-file',
          'ssh-host-private-key-file', 'ssh-host-public-key-file', 'ssh-known-hosts-file',
          'vault-id', 'vault-state-document-id', 'vault-command', 'compute-require-existing-state',
          'state-lock', 'state-lock-ttl', 'state-lock-label'}
KEYS = (set(DEFAULTS) | TOOLS | SHARED | OCI | AWS | HCLOUD | {'profile', 'google-region'} |
        {'google-' + k for k in GOOGLE})
PROVIDERS = ('google', 'oci', 'hcloud', 'aws')
USER = re.compile(r'[a-z_][a-z0-9_-]{0,31}')


def _strings(c, key, pattern=None):
    values = c.get(key, [])
    if not isinstance(values, list) or any(not isinstance(v, str) or not v or
            any(ord(ch) < 32 for ch in v) or (pattern and not re.fullmatch(pattern, v)) for v in values):
        raise DeployError('Invalid ' + key + ' list.')
    if len(set(values)) != len(values):
        raise DeployError('Duplicate ' + key + ' entry.')
    return values


def validate(c):
    if not isinstance(c['go-version'], str) or c['go-version'] not in CHECKSUMS:
        raise DeployError('go-version requires a release with pinned checksums.')
    if c['provider-compute'] not in PROVIDERS:
        raise DeployError('Walter supports Google Cloud, OCI, Hetzner and AWS.')
    foreign = tuple(prefix + '-' for prefix in PROVIDERS
                    if prefix != c['provider-compute'])
    if any(key.startswith(foreign) for key in c):
        raise DeployError('Configuration contains fields for a different provider.')
    users = _strings(c, 'users', USER.pattern)
    primary = c.get('ssh-user', 'ubuntu')
    if primary in users or 'root' in users or primary == 'root':
        raise DeployError('Seats must differ from the non-root primary user.')
    for key in ('local-ssd-scratch', 'compute-prevent-destroy', 'atuin-sync-capture', 'gws', 'uv', 'dotfiles'):
        if type(c[key]) is not bool:
            raise DeployError(key + ' must be boolean.')
    if type(c['swap-gb']) is not int or not 0 <= c['swap-gb'] <= 64:
        raise DeployError('swap-gb must be an integer from 0 to 64.')
    if c['local-ssd-scratch'] and not c.get('google-local-ssd-count'):
        raise DeployError('Scratch requires Google Local SSD disks.')
    if c.get('google-region') and c['google-zone'].rsplit('-', 1)[0] != c['google-region']:
        raise DeployError('Google zone must belong to google-region.')
    if 'atuin' in _strings(c, 'nix-packages', r'[A-Za-z0-9_+.-]+'):
        raise DeployError('Atuin uses its official installer; remove it from nix-packages.')
    if c.get('emacs-config-repo') and any(re.fullmatch(r'emacs[0-9]*(-(nox|gtk[0-9]*|pgtk|unstable))?', p)
                                          for p in c.get('nix-packages', [])):
        # Walter adds the full emacs package itself; a second Emacs collides on bin/emacs.
        raise DeployError('emacs-config-repo installs emacs; remove Emacs variants from nix-packages.')
    _strings(c, 'clone-orgs', r'[A-Za-z0-9][A-Za-z0-9-]*')
    _strings(c, 'clone-repos', r'[A-Za-z0-9][A-Za-z0-9-]*/(?!\.{1,2}$)[A-Za-z0-9_.-]+')
    agents = _strings(c, 'agent-tools')
    if set(agents) - {'pi', 'codex', 'claude', 'antigravity', 'grok'}:
        raise DeployError('Unsupported agent tool.')
    if set(_strings(c, 'seed-agent-credentials')) - {'pi', 'codex', 'claude'}:
        raise DeployError('Unsupported agent credential.')
    _strings(c, 'corepack-packages', r'[a-z0-9][a-z0-9._-]*')
    if c.get('login-shell') and (not isinstance(c['login-shell'], str) or not re.fullmatch(r'[a-z][a-z0-9-]*', c['login-shell'])):
        raise DeployError('Invalid login-shell.')
    if c.get('github-account'):
        if not isinstance(c['github-account'], str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]*', c['github-account']) or not c.get('git-email'):
            raise DeployError('GitHub account requires a valid account and git-email.')
    elif any(c.get(k) for k in ('emacs-config-repo', 'clone-orgs', 'clone-repos')):
        raise DeployError('Repository setup requires github-account and git-email.')
    for key in ('git-email', 'atuin-username'):
        if key in c and (not isinstance(c[key], str) or not c[key] or any(ord(x) < 32 for x in c[key])):
            raise DeployError('Invalid ' + key + '.')
    if c.get('emacs-config-repo'):
        if not isinstance(c['emacs-config-repo'], str) or any(ord(x) < 32 for x in c['emacs-config-repo']):
            raise DeployError('Invalid Emacs repository URL.')
        url = urlsplit(c['emacs-config-repo'])
        if url.scheme != 'https' or not url.hostname or url.username or url.password:
            raise DeployError('Emacs repository must use credential-free HTTPS.')
    dest = c.get('emacs-config-dest')
    if 'emacs-config-dest' in c and (not isinstance(dest, str) or not dest.startswith('~/')
                                     or '..' in Path(dest).parts or any(ord(x) < 32 for x in dest)):
        raise DeployError('emacs-config-dest must be a safe path under ~/.')
    tools = c.get('asdf-tools', [])
    if not isinstance(tools, list):
        raise DeployError('asdf-tools must be a list.')
    names = []
    for tool in tools:
        if not isinstance(tool, dict) or set(tool) != {'name', 'version', 'plugin'}:
            raise DeployError('Each asdf tool requires name, version and plugin.')
        if any(not isinstance(tool[k], str) or not tool[k] or any(ord(x) < 32 for x in tool[k]) for k in ('name', 'version', 'plugin')):
            raise DeployError('asdf tool fields must be nonempty strings without control characters.')
        if (not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', str(tool['name'])) or
                not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]*', str(tool['version']))):
            raise DeployError('Invalid asdf tool name/version.')
        url = urlsplit(tool['plugin'])
        if url.scheme != 'https' or not url.hostname or url.username or url.password:
            raise DeployError('asdf plugins must use credential-free HTTPS.')
        names.append(tool['name'])
    if len(names) != len(set(names)):
        raise DeployError('Duplicate asdf tools.')
    if c['uv'] and 'uv' in names:
        raise DeployError('Choose uv: true or an asdf uv entry, not both.')
    if ('pi' in agents or c.get('corepack-packages') or c['gws']) and 'nodejs' not in names:
        raise DeployError('Pi, Corepack and gws require an asdf nodejs runtime.')


def validate_private_names(path):
    """Check assignment names without sourcing or exposing private file values."""
    try:
        if not path.exists():
            return
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
            raise ValueError()
        lexer = shlex.shlex(path.read_text(), posix=True, punctuation_chars=';&|()')
        lexer.whitespace_split = True
        for token in lexer:
            match = re.match(r'^([A-Za-z_][A-Za-z0-9_]*)(?:\+)?=', token)
            if match and not match[1].startswith('COLORS_PAR_'):
                raise ValueError()
    except Exception:
        raise DeployError('Private environment assignments must use COLORS_PAR_ variable names and valid shell quoting.') from None


def load(path, env=None):
    path = Path(path).absolute()
    env = os.environ if env is None else env
    validate_private_names(path.parent / '.envrc.private')
    try:
        if path.is_symlink() or path.stat().st_size > 1024 * 1024:
            raise ValueError()
        raw = load_yaml(path.read_text())
        if not isinstance(raw, dict):
            raise ValueError()
    except Exception:
        raise DeployError('Invalid Walter configuration; unknown or retired fields are not supported.') from None
    if 'dotfiles-checkout' in raw:
        raise DeployError('dotfiles-checkout is retired; use dotfiles: true to seed the packaged Ubuntu dotfiles.')
    if set(raw) - KEYS:
        raise DeployError('Invalid Walter configuration; unknown or retired fields are not supported.')
    provider = read_pars({**DEFAULTS, **raw}, env)['provider-compute']
    c = read_pars({**DEFAULTS, **(GOOGLE_DEFAULTS if provider == 'google' else {}), **raw}, env)
    # Credential environment variables must never enter desired state or hashing.
    c = {k: v for k, v in c.items() if k in KEYS}
    d = {**{k: c[k] for k in SHARED if k in c},
         'profile': c.get('profile'), 'provider-compute': 'gcp' if provider == 'google' else provider,
         'workdir': c['workdir'],
         'compute-prevent-destroy': c['compute-prevent-destroy'],
         'compute-ssh-sources': c['walter-ssh-sources'], 'compute-http-sources': [],
         'compute-ssh-ports': ['22', '2022'] if 'eternal-terminal' in c.get('nix-packages', []) else ['22'],
         }
    for old, new in GOOGLE.items():
        if 'google-' + old in c:
            d['gcp-' + new] = c['google-' + old]
    d.update({k: c[k] for k in OCI | AWS | HCLOUD if k in c})
    if isinstance(d.get('gcp-image'), str) and d['gcp-image'].startswith('projects/'):
        d['gcp-image'] = 'https://compute.googleapis.com/compute/v1/' + d['gcp-image']
    d = deployment.normalize(d, path=path, env={}, desired=c)
    validate(c)
    deployment.validate_local_paths(d, path.parent)
    return c, d
