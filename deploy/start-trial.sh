#!/bin/sh
# Start the private trial instance. DNS and HTTPS routing are configured separately.
set -eu
cd "$(dirname "$0")/.."
umask 077
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/qlcle-tix"
env_file="$config_dir/trial.env"
mkdir -p "$config_dir"
if [ ! -e "$env_file" ]; then
    secret=$(openssl rand -hex 32)
    (
        set -C
        printf '%s\n' \
            'TIX_PUBLIC_ORIGIN=https://trial.tix.qlcle.net' \
            'TIX_PORT=15050' \
            "TIX_SECRET=$secret" > "$env_file"
    )
    unset secret
fi

compose() {
    sudo -n docker compose --env-file "$env_file" -p tix-trial "$@"
}
compose up -d --build
compose ps
for attempt in 1 2 3 4 5; do
    if curl -fsS --max-time 3 -H 'Host: trial.tix.qlcle.net' \
        http://127.0.0.1:15050/login -o /dev/null; then
        printf '%s\n' 'Trial login responded on 127.0.0.1:15050.'
        exit 0
    fi
    sleep 2
done
compose logs --tail 30 web
exit 1
