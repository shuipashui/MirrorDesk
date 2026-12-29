"""File transfer decisions are made at the destination, after staging."""
import os
import posixpath
import re
import shlex
from pathlib import Path
import tempfile
import uuid

POLICIES = ("自动重命名", "跳过", "覆盖")
SKIPPED = "MD_SKIPPED"


def policy(config):
    choice = config.get("file_conflict")
    return choice if choice in POLICIES else POLICIES[0]


def valid_name(name):
    return bool(name and name not in (".", "..") and not re.search(r"[/\x00-\x1f]", name))


def upload(runner, adb, path, folder, mode, pictures):
    try:
        size = path.stat().st_size
    except OSError as error:
        return 1, str(error)
    if not valid_name(path.name) or mode not in POLICIES:
        return 1, "文件名或传输模式无效"
    if pictures:
        result = runner.run(adb + ["shell", "mkdir -p " + shlex.quote(folder)])
        if result[0]:
            return result
    tmp = posixpath.join(folder, ".mirrordesk-" + uuid.uuid4().hex)
    temp = shlex.quote(tmp)
    dest = shlex.quote(posixpath.join(folder, path.name))
    if mode == "跳过":
        code, msg = runner.run(adb + ["shell", f'if test -e {dest} || test -L {dest}; then echo {SKIPPED}; fi'])
        if code or msg == SKIPPED:
            return code, msg
    result = runner.run(adb + ["push", str(path), tmp], timeout=max(120, 60+size//524288))
    if not result[0]:
        cmd = f'dst={dest}; test "$(stat -c %s {temp})" = {size} || exit 1; '
        exists = 'test -e "$dst" || test -L "$dst"'
        if mode == "跳过":
            cmd += f'if {exists}; then rm -f {temp} && echo {SKIPPED}; exit $?; fi; '
        elif mode == "自动重命名":
            stem = shlex.quote(posixpath.join(folder, path.stem))
            suffix = shlex.quote(path.suffix)
            cmd += (f'i=0; while {exists}; do i=$((i+1)); test "$i" -lt 10000 || exit 1; '
                    f'dst={stem}" ($i)"{suffix}; done; ')
        flag = "-f" if mode == "覆盖" else "-n"
        cmd += (f'test ! -d "$dst" && mv {flag} {temp} "$dst" && test ! -e {temp} && '
                f'test "$(stat -c %s "$dst")" = {size}')
        if pictures:
            cmd += ' && (am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d "file://$dst" >/dev/null || true)'
        result = runner.run(adb + ["shell", cmd], timeout=30)
    if result[0]:
        runner.run(adb + ["shell", "rm -f " + temp] if temp != tmp else adb + ["shell", "rm", "-f", tmp])
        return result[0], result[1] or "手机未确认文件名或大小，请检查空间与权限"
    return result


def local_name(name):
    # A phone filename must never select another Windows directory or stream.
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).rstrip(" .") or "_"
    return "_" + name if Path(name).is_reserved() else name


def download(runner, adb, remote, dest, mode):
    try:
        if mode not in POLICIES:
            return 1, "文件传输模式无效"
        if mode == "跳过" and os.path.lexists(dest):
            return 0, SKIPPED
        with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".md-") as stage:
            temp = Path(stage) / "download"
            code, msg = runner.run(adb + ["pull", remote, str(temp)], timeout=1800)
            if code or not temp.is_file():
                return 1, msg or "未收到文件"
            if mode == "覆盖":
                temp.replace(dest)
                return 0, dest.name
            for i in range(10000):
                target = dest if not i else dest.with_name(f"{dest.stem} ({i}){dest.suffix}")
                try:
                    if os.name == "nt":
                        temp.rename(target)  # refuses an existing target on Windows
                    else:
                        os.link(temp, target)
                    return 0, target.name
                except FileExistsError:
                    if mode == "跳过":
                        return 0, SKIPPED
            return 1, "同名文件过多"
    except OSError as exc:
        return 1, str(exc)
