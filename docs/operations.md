# Operations

Run server commands from the checkout as the account that owns it; deploy with `sudo`. Keep operator settings and inputs in ignored `local/` files. For a first deployment, follow the [README](../README.md#deploy).

## Update and reconfigure

```sh
git status --short
git pull --ff-only
sudo ./linspace deploy
```

Resolve source edits before pulling. To change site settings:

```sh
./linspace configure
sudo ./linspace deploy
```

- A new domain needs DNS and filing first.
- Alias hostnames and the page host each need a DNS record pointing at the server; Caddy obtains their certificates.
- Setting `page_domain` serves pages; `-` stops serving them and keeps the stored files.
- Changing the published SSH filename changes its URL.
- For a separate profile, pass `--config local/other.json` to every command; profiles with different SSH keys should reference distinct key files.

The public `/help` and `/help2` pages are built from `docs/help.md` and `docs/help2.md`: edit them, run `./linspace check`, then deploy.

If Git reports HTTP/2 framing errors, retry with `git -c http.version=HTTP/1.1 -c protocol.version=1 pull --ff-only`.

## Shared client configuration

Select `claude_settings_file`, `codex_config_file` and `tmux_config_file` in the site profile, then redeploy. Claude Code and Codex clients download the new files themselves and restart their tools; tmux users download `/tmux/config` again and reload it. Keep custom files in `local/` so updates pull cleanly. Client `auth.json` files and tokens must never be published. Codex model metadata comes from the catalog bundled with the client; review the [preset](architecture.md#codex-preset) when updating it.

## Stash authorized keys

Set `stash_public_key_files` in the site profile:

| Value | Authorization |
| --- | --- |
| `null` or omitted | Reuse `ssh_public_key_file` |
| `["local/laptop.pub", "local/worker.pub"]` | Use these keys independently of SSH publishing |
| `[]` | Disable uploads and clear; reads remain public |

Up to 64 OpenSSH public keys are accepted; each can upload to any channel and clear all channels. Redeploy after changes. `/stash/keys` lists the active keys without comments or local paths.

To rotate a key, authorize both keys, deploy and test the new key, then remove the old one and deploy again. Changing a reused SSH key also changes Stash authorization; changing only its published filename does not. Legacy tokens are rejected after upgrading; rollback backups may retain the old token.

## Existing Caddy

The deployer manages `sites-enabled/linspace.caddy` and its import in `/etc/caddy/Caddyfile`, preserving other sites and global options. An unmanaged block for the same domain, or for any configured alias or page hostname, is rejected. For the older single-site linspace layout, inspect the current Caddyfile and run:

```sh
sudo ./linspace deploy --adopt-existing
```

Complex layouts need a manual merge. A fresh Caddy installation's welcome site is replaced.

### Sharing Caddy with other sites

When linspace owns `/etc/caddy/Caddyfile`, that file imports `/etc/caddy/sites-enabled/*.caddy`: every `.caddy` file in the folder is loaded, not only linspace's. Another project can therefore keep its own site file there, and a linspace redeployment rewrites only `linspace.caddy` and the Caddyfile itself. Two things follow:

- A file in that folder that Caddy rejects makes `caddy validate` fail, so the deployment stops and rolls back. Fix or remove that file and deploy again.
- Rollback restores the Caddyfile from the backup. A backup made before another site was added contains an import of `linspace.caddy` alone, so that site stops being served until its tool is run again; its files stay where they are.

A Caddyfile that linspace does not own keeps the narrow form: the deployer adds `import /etc/caddy/sites-enabled/linspace.caddy` and nothing else.

## Caddy updates

When deployment installs Caddy itself, it installs the pinned `.deb` from `config/downloads.json` and configures no package repository, so `apt upgrade` will not update it. Either add the official repository once so security fixes arrive with the system, or redeploy after the project raises the pinned version:

```sh
sudo apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt-get update && sudo apt-get install -y caddy
```

The deployer accepts any Caddy 2.10 or later; after a package upgrade run `./linspace verify`.

## Diagnostics

```sh
./linspace verify
sudo systemctl status caddy stashd.socket stashd.service
sudo journalctl -u caddy -n 50 --no-pager
sudo journalctl -u stashd.service -n 50 --no-pager
```

`./linspace verify --local` checks loopback with normal TLS validation to separate a server problem from a network problem; it does not prove public access. Verification never changes channel data. Filing blocks and public TLS resets must be resolved at the network or hosting layer.

## Failure and recovery

Deployment snapshots managed files before changing them. A file or service failure restores the snapshot automatically. A final HTTPS check failure keeps the installed site for diagnosis; fix the network issue and rerun `./linspace verify`. Deployment and rollback share a lock; a competing run exits before changing host state.

To restore a backup printed by deployment:

```sh
sudo ./linspace rollback /var/backups/linspace/BACKUP_NAME
```

Rollback restores managed files, authentication and the release pointer, but keeps current channel contents and does not remove installed packages or accounts. Restoring a token-based release restores its token and requires the older clients.

`--dry-run` changes nothing on the host. `--skip-verify` skips only the final HTTPS check.

## Backups and cleanup

Each deployment keeps the newest five backups under `/var/backups/linspace/` and, under `/srv/linspace/releases/`, only the active release and those the kept backups restore; older ones are removed after activation. If a kept backup cannot be read, no release is removed. Keep Caddy certificate storage. `/var/lib/linspace/state.json` names the backup taken by the last deployment; if that directory has been removed, the next deployment warns that rollback to the previous state is no longer possible.

Channel files are `/var/lib/stashd/download0` through `download7`. A removed file returns 404; an uploaded empty file returns 200. Published pages are the files in `/var/lib/stashd/pages/`, named as in their addresses; list them there and remove one with its delete script or by deleting the file. Deployment, rollback and Stash clear leave pages untouched.

## Remove the site

Save needed configuration, channel data and backups. Remove `/etc/caddy/sites-enabled/linspace.caddy` and its import line, preserving other sites; validate and reload Caddy. Stop and disable `stashd.socket` and `stashd.service`, then remove `/usr/local/lib/stashd`, `/srv/linspace`, `/var/lib/linspace`, `/var/lib/stashd` and the `stash` account. There is no automatic server uninstall; client uninstall endpoints do not touch the server.

## Deploy from a bundle

Where the server has no Git access, build on another machine and transfer the archive with its checksum through a trusted channel:

```sh
./linspace build
cd dist && sha256sum linspace-site.tar.gz > linspace-site.tar.gz.sha256
```

On macOS use `shasum -a 256`. The server needs only Python 3.10+ and Bash; extract and follow the [bundle README](site-bundle.md). The [Mihomo bundle](mihomo-bundle.md) serves clients without site access. Test bundles require `--internal-test`.
