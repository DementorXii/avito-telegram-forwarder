from pathlib import Path
import subprocess as sp
import time
import socket
import sys

BIN = Path(__file__).resolve().parent.parent / 'scrcpy-win64-v5.1'
SERIAL = '127.0.0.1:25555'


def adb(*args):
    return sp.run([BIN / 'adb.exe', *args], cwd=BIN, timeout=20,
                  stdout=sp.PIPE, text=True, errors='replace').stdout.strip()


def main():
    tunnel = sp.Popen(['ssh.exe', '-N', '-o', 'BatchMode=yes', '-o', 'ExitOnForwardFailure=yes',
                       '-o', 'ServerAliveInterval=20', '-L', SERIAL + ':127.0.0.1:15555', 'avito-host'])
    connected = False
    try:
        for _ in range(60):
            time.sleep(.5)
            if tunnel.poll() is not None:
                raise RuntimeError('SSH failed. Check ssh avito-host and port 25555.')
            try:
                with socket.create_connection(('127.0.0.1', 25555), timeout=.5):
                    break
            except OSError:
                continue
        else:
            raise RuntimeError('SSH tunnel timeout')
        if tunnel.poll() is not None:
            raise RuntimeError('SSH tunnel closed')
        print(adb('connect', SERIAL), flush=True)
        connected = True
        if adb('-s', SERIAL, 'get-state') != 'device':
            raise RuntimeError('Android unavailable. Run start.cmd.')
        print('Android boot:', adb('-s', SERIAL, 'shell', 'getprop', 'sys.boot_completed'), flush=True)
        return sp.call([BIN / 'scrcpy.exe', '-s', SERIAL, '--no-audio',
                        '--no-clipboard-autosync', '--max-fps=30', '--window-title=Android - avito-host'], cwd=BIN)
    finally:
        tunnel.terminate()
        tunnel.wait()
        if connected:
            adb('disconnect', SERIAL)


if __name__ == '__main__':
    sys.exit(main())
