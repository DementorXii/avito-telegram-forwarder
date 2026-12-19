set -eu
pass=$(node -e 'console.log(require("node:crypto").randomBytes(4).toString("hex"))')
echo "Пароль временного окна: $pass"
x11vnc -display :99 -localhost -rfbport 5900 -passwd "$pass" -forever -quiet >/dev/null 2>&1 &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
timeout 600 websockify --web=/usr/share/novnc 6080 127.0.0.1:5900 || test "$?" = 124
