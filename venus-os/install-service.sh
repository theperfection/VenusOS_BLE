#!/bin/sh
set -eu

SERVICE_NAME=victron-ble-dbus
PROJECT_DIR=/data/victron-ble-dbus
SERVICE_DIR=$PROJECT_DIR/venus-os/service
SERVICE_LINK=/service/$SERVICE_NAME
RC_LOCAL=/data/rc.local
MARK_BEGIN="# BEGIN $SERVICE_NAME"
MARK_END="# END $SERVICE_NAME"

install_link() {
  if [ ! -L "$SERVICE_LINK" ]; then
    ln -s "$SERVICE_DIR" "$SERVICE_LINK"
  fi
}

install_rc_local() {
  tmp=$(mktemp "$RC_LOCAL.tmp.XXXXXX")
  trap 'rm -f "$tmp"' EXIT
  rc_source=/dev/null
  if [ -f "$RC_LOCAL" ]; then
    rc_source=$RC_LOCAL
    cp -p "$RC_LOCAL" "$tmp"
  fi

  awk -v begin="$MARK_BEGIN" -v end="$MARK_END" -v service_link="$SERVICE_LINK" -v service_dir="$SERVICE_DIR" -v service_name="$SERVICE_NAME" '
    function print_hook() {
      print begin
      print "mkdir -p /var/log/" service_name
      print "if [ ! -e \"" service_link "\" ] && [ ! -L \"" service_link "\" ]; then"
      print "  ln -s \"" service_dir "\" \"" service_link "\""
      print "fi"
      print "if [ \"$(readlink \"" service_link "\" 2>/dev/null)\" = \"" service_dir "\" ]; then"
      print "  svc -u \"" service_link "\" 2>/dev/null || true"
      print "fi"
      print end
    }
    NR == 1 {
      if ($0 ~ /^#!/) {
        print
        first_is_shebang=1
      } else {
        print "#!/bin/sh"
      }
      print_hook()
      if (first_is_shebang) next
    }
    $0 == begin {
      if (in_hook) exit 1
      in_hook=1
      next
    }
    $0 == end {
      if (!in_hook) exit 1
      in_hook=0
      next
    }
    !in_hook { print }
    END {
      if (in_hook) exit 1
      if (NR == 0) {
        print "#!/bin/sh"
        print_hook()
      }
    }
  ' "$rc_source" > "$tmp"
  sh -n "$tmp"
  chmod +x "$tmp"
  if [ ! -x "$RC_LOCAL" ] || ! cmp -s "$tmp" "$RC_LOCAL"; then
    mv "$tmp" "$RC_LOCAL"
  fi
  echo "Installed persistent boot hook in $RC_LOCAL"
}

if [ -L "$RC_LOCAL" ] || { [ -e "$RC_LOCAL" ] && [ ! -f "$RC_LOCAL" ]; }; then
  echo "Not a regular file: $RC_LOCAL" >&2
  exit 1
fi
if [ -e "$SERVICE_LINK" ] || [ -L "$SERVICE_LINK" ]; then
  if [ ! -L "$SERVICE_LINK" ] || [ "$(readlink "$SERVICE_LINK")" != "$SERVICE_DIR" ]; then
    echo "Existing service is not managed by this installer: $SERVICE_LINK" >&2
    exit 1
  fi
fi

if [ ! -x "$SERVICE_DIR/run" ]; then
  echo "Missing executable run script: $SERVICE_DIR/run" >&2
  exit 1
fi

chmod +x "$SERVICE_DIR/run"
if [ -f "$SERVICE_DIR/log/run" ]; then
  mkdir -p /var/log/$SERVICE_NAME
  chmod +x "$SERVICE_DIR/log/run"
fi

install_rc_local
install_link
# svscan individua il nuovo link al ciclo successivo.
attempt=0
until svc -u "$SERVICE_LINK" 2>/dev/null; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 12 ]; then
    echo "Supervisor did not pick up $SERVICE_LINK" >&2
    exit 1
  fi
  sleep 1
done

echo "Installed $SERVICE_NAME. Logs: tail -f /var/log/$SERVICE_NAME/current"
