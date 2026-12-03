#!/bin/sh
# Enable only the trial hostname on the host Caddy instance.
set -eu
if [ "$(id -u)" -ne 0 ]; then
    printf '%s\n' 'Run with sudo on the trial VPS.' >&2
    exit 1
fi

config=/etc/caddy/Caddyfile
if grep -Fq trial.tix.qlcle.net "$config"; then
    printf '%s\n' 'Trial hostname already appears in Caddyfile. Review the existing route.' >&2
    exit 1
fi

candidate=$(mktemp /etc/caddy/.tix-trial.XXXXXX)
trap 'rm -f -- "$candidate"' EXIT
cp -p -- "$config" "$candidate"
cat >> "$candidate" <<'CADDY'

trial.tix.qlcle.net {
    log_skip
    reverse_proxy 127.0.0.1:15050
}
CADDY
caddy validate --adapter caddyfile --config "$candidate"
backup=$(mktemp /etc/caddy/Caddyfile.before-tix-trial.XXXXXX)
cp -p -- "$config" "$backup"
if ! cmp -s -- "$config" "$backup"; then
    printf '%s\n' 'Caddyfile changed during setup. Review before retrying.' >&2
    exit 1
fi
mv -- "$candidate" "$config"
if ! systemctl reload caddy; then
    cp -p -- "$backup" "$config"
    systemctl reload caddy
    exit 1
fi
printf '%s\n' "Trial route loaded. Previous configuration: $backup"
