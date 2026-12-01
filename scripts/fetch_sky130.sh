#!/bin/sh
# Fetch only the sky130 HD typical-corner liberty (Apache-2.0) used by the timing task.
set -e
cd "$(dirname "$0")/.."
mkdir -p third_party
[ -f third_party/sky130_fd_sc_hd__tt_025C_1v80.lib ] && { echo "already present"; exit 0; }
T=$(mktemp -d)
git clone -q --depth 1 --filter=blob:none --sparse https://github.com/The-OpenROAD-Project/OpenROAD-flow-scripts "$T/orfs"
git -C "$T/orfs" sparse-checkout set --no-cone /flow/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib
cp "$T/orfs/flow/platforms/sky130hd/lib/sky130_fd_sc_hd__tt_025C_1v80.lib" third_party/
rm -rf "$T"
echo "ok: third_party/sky130_fd_sc_hd__tt_025C_1v80.lib"
