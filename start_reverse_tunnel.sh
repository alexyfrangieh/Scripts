#!/bin/bash

# Configuration
REMOTE_USER="pbcgzjte"
REMOTE_HOST="50.6.34.89"
REMOTE_PORT_11="43022"  # Port for .11
REMOTE_PORT_101="43122" # Port for .101
LOCAL_PORT="22"
IP_101="10.0.0.101"
MONITOR_PORT="0"     # 0 disables autossh monitoring port, uses ssh keepalives

# Check for existing autossh process
if pgrep -x "autossh" > /dev/null; then
    echo "autossh is already running."
    exit 0
fi

echo "Starting autossh reverse tunnel for .11 and .101..."
SSH_PORT="2222"
autossh -M $MONITOR_PORT \
    -f -N -T \
    -R $REMOTE_PORT_11:localhost:$LOCAL_PORT \
    -R $REMOTE_PORT_101:$IP_101:$LOCAL_PORT \
    -o "ServerAliveInterval 30" \
    -o "ServerAliveCountMax 3" \
    -o "ExitOnForwardFailure yes" \
    -p $SSH_PORT $REMOTE_USER@$REMOTE_HOST

if [ $? -eq 0 ]; then
    echo "Tunnels established!"
    echo "Access .11 via: ssh -p $REMOTE_PORT_11 sohdo@localhost (on Hostgator)"
    echo "Access .101 via: ssh -p $REMOTE_PORT_101 lex@localhost (on Hostgator)"
else
    echo "Failed to establish tunnel."
fi
