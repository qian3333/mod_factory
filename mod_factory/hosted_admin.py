"""托管服务的本机管理命令。"""
import hashlib
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from . import project
from .hosted_store import DEFAULT_QUOTA, Store
from .runner import json_text, read_json, write_json


def arguments(commands):
    parser = commands.add_parser("hosted", help="管理单机多账户工作台")
    operations = parser.add_subparsers(dest="operation", required=True)
    serve = operations.add_parser("serve", help="启动托管服务，始终监听 127.0.0.1")
    serve.add_argument("--port", type=int, default=8766)
    serve.add_argument("--origin", help="HTTPS 代理对外提供的来源，例如 https://mods.example.org")
    serve.add_argument("--workers", type=int, default=2, help="并行处理的账户数，范围 1 至 8")
    account = operations.add_parser("account", help="创建账户或管理已有访问码")
    account.add_argument("name")
    flags = account.add_mutually_exclusive_group()
    flags.add_argument("--rotate", action="store_true", help="替换访问码并结束现有登录")
    flags.add_argument("--disable", action="store_true", help="停用账户并取消排队任务")
    flags.add_argument("--adjust", action="store_true", help="只调整账户配额，保留登录状态和累计用量")
    operations.add_parser("accounts", help="查看账户名、启用状态和配额")
    for key, default in DEFAULT_QUOTA.items():
        account.add_argument("--" + key.replace("_", "-"), type=int, help=f"设置 {key} 配额，默认 {default}")
    operations.add_parser("backup", help="停服后备份到新目录").add_argument("destination", type=Path)
    operations.add_parser("restore", help="将备份恢复到新工作区").add_argument("source", type=Path)


def manifest(root):
    files = {}
    for path in root.rglob("*"):
        if path.resolve() != path:
            raise ValueError("备份目录不得包含链接。")
        if path.is_file() and path != root / "backup.json":
            with path.open("rb") as stream:
                files[path.relative_to(root).as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return files


def copy_snapshot(source, destination, *, restore=False):
    source, destination = source.resolve(), destination.resolve()
    if destination.exists() or destination.is_relative_to(source):
        raise ValueError("目标必须是源目录外的新目录。请先选择空白工作区。")
    if not (source / "hosted.sqlite3").is_file():
        raise ValueError("找不到托管数据库。")
    if restore:
        expected = read_json(source / "backup.json")
        if expected.get("schema") != 1 or manifest(source) != expected.get("files"):
            raise ValueError("备份文件已改变或缺失。")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        staged = Path(tmp) / "snapshot"
        staged.mkdir(mode=0o700)
        users = source / ".users"
        if users.is_dir():
            if users.resolve() != users:
                raise ValueError("用户目录不得使用链接。")
            shutil.copytree(users, staged / ".users", symlinks=True)
        if (source / "hosted.sqlite3").resolve() != source / "hosted.sqlite3":
            raise ValueError("托管数据库不得使用链接。")
        with closing(sqlite3.connect(source / "hosted.sqlite3")) as db, \
                closing(sqlite3.connect(staged / "hosted.sqlite3")) as backup:
            db.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("数据库完整性检查失败。")
            backup.execute("DELETE FROM sessions")
            backup.execute("UPDATE accounts SET access_hash=NULL")
            backup.execute("UPDATE jobs SET status='interrupted',payload=NULL,error=? "
                           "WHERE status IN ('queued','running')", ("从备份恢复。请检查进度后手动继续。",))
            backup.commit()
            backup.execute("VACUUM")
        files = manifest(staged)
        if not restore:
            write_json(staged / "backup.json", {"schema": 1, "files": files})
        staged.rename(destination)


def run(root, args):
    directory = root / "hosted-data"
    if directory.resolve() != directory:
        raise ValueError("请选择独立的托管数据目录。")
    if args.operation == "restore":
        copy_snapshot(args.source, directory, restore=True)
        print("已恢复托管工作区。请用 hosted account 账户名 --rotate 重新签发访问码。")
    elif args.operation == "backup":
        if not directory.is_dir():
            raise ValueError("找不到托管工作区。")
        with project.project_lock(directory, ".server.lock", busy_message="请先停止托管服务，再执行备份。"):
            copy_snapshot(directory, args.destination)
        print("已完成备份。备份不含可用的登录凭据。")
    elif args.operation == "accounts":
        print(json_text(Store(directory).accounts()), end="")
    elif args.operation == "account":
        quota = {k: getattr(args, k) for k in DEFAULT_QUOTA if getattr(args, k) is not None}
        _, key = Store(directory).account(args.name, rotate=args.rotate, disable=args.disable, quota=quota,
                                          adjust=args.adjust)
        if key:
            print("请私下保存访问码。工作台仅显示一次。")
            print(key)
        elif args.adjust:
            print("已调整账户配额。")
        else:
            print("账户已停用。")
    elif args.operation == "serve":
        from .hosted import Service, model_settings
        from .hosted_http import HostedServer
        service = Service(directory, model=model_settings())
        with service.running(args.workers), HostedServer(service, args.port, args.origin) as server:
            print(f"托管工作台已启动  {server.origin}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    return 0
