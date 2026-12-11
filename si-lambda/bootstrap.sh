#!/bin/bash
# Once per container: a writable home, then the Lambda runtime client. Each run gets its display from xvfb-run.
set -e

export LIBGL_ALWAYS_SOFTWARE=1
export GALLIUM_DRIVER=llvmpipe
export MESA_SHADER_CACHE_DIR=/tmp

export MR_LOCAL_RESOURCES=1
export LD_LIBRARY_PATH="/app/bin${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

export HOME=/tmp
export TMPDIR=/tmp
export XDG_RUNTIME_DIR=/tmp

# The sandbox user has a read-only home, and MeshLib takes it from getpwuid(), not $HOME: fake one in /tmp
export NSS_WRAPPER_PASSWD=/tmp/passwd
export NSS_WRAPPER_GROUP=/tmp/group
printf 'si:x:%s:%s:si:/tmp:/bin/bash\n' "$(id -u)" "$(id -g)" > "$NSS_WRAPPER_PASSWD"
printf 'si:x:%s:\n' "$(id -g)" > "$NSS_WRAPPER_GROUP"
NSSW="$(ls /usr/lib/*/libnss_wrapper.so /usr/lib/libnss_wrapper.so 2>/dev/null | head -1 || true)"
[ -n "$NSSW" ] && export LD_PRELOAD="${NSSW}${LD_PRELOAD:+:$LD_PRELOAD}"

exec python3 -m awslambdaric "$@"
