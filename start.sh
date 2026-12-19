#!/bin/sh
cd "$(dirname "$0")" || exit 1
for py in python3 python; do
    "$py" -c 'import sys; sys.exit(sys.version_info < (3,9))' 2>/dev/null || continue
    "$py" -c 'import PIL, requests' 2>/dev/null || {
        echo "缺少依赖，请运行 $py -m pip install -r requirements.txt" >&2
        exit 1
    }
    exec "$py" charflow/server.py --open "$@"
done
echo "请安装 Python 3.9 或更高版本。" >&2
exit 1
