#!/bin/sh
# Copy DebridFlix core + the service to an OpenWrt router and (re)start it.
#   router/deploy.sh ROUTER_IP
# First time: install Python on the router (see README.md) and put the settings in /etc/debridflix.json.
set -e
HOST=${1:?usage: router/deploy.sh ROUTER_IP}
cd "$(dirname "$0")/.."
tar -cz --exclude __pycache__ DebridFlix/__init__.py DebridFlix/core router/debridflix.init |
	ssh "root@$HOST" 'rm -rf /opt/debridflix/DebridFlix && mkdir -p /opt/debridflix && tar -xzf - -C /opt/debridflix &&
		mv /opt/debridflix/router/debridflix.init /etc/init.d/debridflix && rmdir /opt/debridflix/router &&
		chmod 755 /etc/init.d/debridflix && /etc/init.d/debridflix enable && /etc/init.d/debridflix restart &&
		sleep 3 && logread -e python3 | tail -3'
