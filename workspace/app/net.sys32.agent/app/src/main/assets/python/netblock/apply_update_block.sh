#!/system/bin/sh
# apply_update_block.sh - re-applies the OEM deny firewall chain after every boot.
# Idempotent. NEVER touches net.sys32.agent.
AGENT_PKG=net.sys32.agent
cmd connectivity set-package-networking-enabled true "$AGENT_PKG" >/dev/null 2>&1
cmd connectivity set-chain3-enabled true 2>&1
for p in com.samsung.android.app.updatecenter com.samsung.android.mdm \
         com.samsung.android.sm.devicesecurity com.sec.enterprise.knox.cloudmdm.smdms \
         com.google.android.configupdater; do
  cmd connectivity set-package-networking-enabled false "$p" 2>&1
done
cmd connectivity set-package-networking-enabled true "$AGENT_PKG" >/dev/null 2>&1
echo APPLY_DONE
