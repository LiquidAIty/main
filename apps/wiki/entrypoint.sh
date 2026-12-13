#!/bin/sh
set -eu

require_value() {
  variable="$1"
  eval "value=\${$variable:-}"
  if [ -z "$value" ]; then
    echo "missing_required_config: $variable" >&2
    exit 1
  fi
}

for variable in MEDIAWIKI_DB_HOST MEDIAWIKI_DB_NAME MEDIAWIKI_DB_USER MEDIAWIKI_DB_PASSWORD MEDIAWIKI_SERVER; do
  require_value "$variable"
done

state_dir=/var/www/wiki-state
settings_file="$state_dir/LocalSettings.php"
mkdir -p "$state_dir/images"

if [ ! -s "$settings_file" ]; then
  require_value MEDIAWIKI_ADMIN_USER
  require_value MEDIAWIKI_ADMIN_PASSWORD
  umask 077
  db_password_file="$(mktemp)"
  admin_password_file="$(mktemp)"
  trap 'rm -f "$db_password_file" "$admin_password_file"' EXIT INT TERM
  printf '%s' "$MEDIAWIKI_DB_PASSWORD" > "$db_password_file"
  printf '%s' "$MEDIAWIKI_ADMIN_PASSWORD" > "$admin_password_file"

  php /var/www/html/maintenance/run.php install \
    --dbtype=postgres \
    --dbserver="$MEDIAWIKI_DB_HOST" \
    --dbport="${MEDIAWIKI_DB_PORT:-5432}" \
    --dbname="$MEDIAWIKI_DB_NAME" \
    --dbschema="${MEDIAWIKI_DB_SCHEMA:-mediawiki}" \
    --dbuser="$MEDIAWIKI_DB_USER" \
    --dbpassfile="$db_password_file" \
    --server="$MEDIAWIKI_SERVER" \
    --scriptpath=/wiki \
    --lang=en \
    --passfile="$admin_password_file" \
    --confpath="$state_dir" \
    "${MEDIAWIKI_SITE_NAME:-Projects}" \
    "$MEDIAWIKI_ADMIN_USER"

  rm -f "$db_password_file" "$admin_password_file"
  trap - EXIT INT TERM
fi

# Apply current Project Wiki policy to an existing persistent installation once.
# The stable marker prevents repeated duplicate settings on later starts.
if ! grep -Fq '# PROJECT_WIKI_CANVAS_POLICY' "$settings_file"; then
  cat /opt/project-wiki/LocalSettings.append.php >> "$settings_file"
fi

chmod 0600 "$settings_file"
install -o root -g www-data -m 0640 "$settings_file" /var/www/html/LocalSettings.php
chown -R www-data:www-data "$state_dir/images"

umask 022
exec /usr/local/bin/docker-php-entrypoint "$@"
