#!/system/bin/sh
# restore_network.sh - independent rollback for the OEM deny firewall chain
# Safe to run from adb, from a terminal app, or via /run_su. Never blocks anything.
set -x
AGENT_PKG=net.sys32.agent
cmd connectivity set-package-networking-enabled true "$AGENT_PKG" 2>&1
cmd connectivity set-package-networking-enabled true com.samsung.android.app.updatecenter 2>&1
cmd connectivity set-package-networking-enabled true com.samsung.android.mdm 2>&1
cmd connectivity set-package-networking-enabled true com.samsung.android.sm.devicesecurity 2>&1
cmd connectivity set-package-networking-enabled true com.sec.enterprise.knox.cloudmdm.smdms 2>&1
cmd connectivity set-package-networking-enabled true com.google.android.configupdater 2>&1
cmd connectivity set-chain3-enabled false 2>&1
settings put global private_dns_mode off 2>&1
echo "RESTORE_DONE"
