#!/bin/sh
# Create the docker secret files compose.prod.yaml expects, without overwriting
# existing ones. Usage: ./docker/init-secrets.sh
set -eu

cd "$(dirname "$0")/.."
umask 077
mkdir -p secrets
chmod 700 secrets  # only you can list/read the folder on the host

random() { python3 -c 'import secrets; print(secrets.token_urlsafe(48))'; }

create() {  # name, value
    if [ -s "secrets/$1" ]; then
        echo "secrets/$1 exists, keeping it"
        return
    fi
    printf '%s' "$2" > "secrets/$1"
    # Bind-mounted as-is: containers run as their own users (app 10001,
    # cloudflared 65532), so the file itself must be readable; the 700 folder
    # keeps other host users out.
    chmod 644 "secrets/$1"
    echo "created secrets/$1"
}

create django_secret_key "$(random)"
create postgres_password "$(random)"

if [ ! -s secrets/cloudflared_token ]; then
    printf 'Cloudflare tunnel token (Zero Trust > Networks > Tunnels), empty to skip: '
    read -r token
    if [ -n "$token" ]; then
        create cloudflared_token "$token"
    else
        echo "skipped: put the token in secrets/cloudflared_token before starting the tunnel"
    fi
fi

# SELinux hosts (Fedora, RHEL, ...): containers may only read files labelled
# container_file_t, and compose has no ":z" option for secrets.
if command -v selinuxenabled >/dev/null 2>&1 && selinuxenabled; then
    chcon -R -t container_file_t secrets
    echo "labelled secrets/ for container access (SELinux)"
fi
