"""STD-LCM-01: explicit local PostgreSQL provisioning and verified offline backup.

The supported automatic OS provisioning target is Debian/Ubuntu with a local
PostgreSQL 16+ cluster on port 5432. Existing or remote services can use the
explicit DSN contract instead. Never change an existing cluster's settings.
"""
from contextlib import closing
from hashlib import sha256, pbkdf2_hmac
from base64 import b64encode
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import tarfile
import tempfile
import time

from . import backend, environment, ledger, operational_storage, result_journal, workspace

CONFIG="managed-postgres.json"
NAME=re.compile(r"athena_[0-9a-f]{24}")


def backup(base):
    """Full runtime tree, verified against the drained source, outside that tree."""
    parent=environment.private(base.parent/"athena-backups")
    target=parent/f"pre-postgresql-{time.time_ns()}-{secrets.token_hex(4)}.tar"
    fd,temp=tempfile.mkstemp(prefix=".backup-",dir=parent)
    try:
        with os.fdopen(fd,"wb") as stream:
            with tarfile.open(fileobj=stream,mode="w",dereference=False) as archive:
                archive.add(base,arcname="athena")
            stream.flush(); os.fsync(stream.fileno())
        verify_backup(base,Path(temp))
        os.replace(temp,target)
        result_journal.sync_directory(parent)
        return target
    finally:
        Path(temp).unlink(missing_ok=True)


def hash_stream(stream):
    digest=sha256()
    while chunk:=stream.read(1024*1024): digest.update(chunk)
    return digest.digest()


def verify_backup(base,path):
    # Do not follow symlinks (version pointers and venv links are retained as
    # links). Verify every normal file and directory, including hidden state.
    expected={}
    def visit(p,name):
        info=p.lstat()
        if stat.S_ISLNK(info.st_mode): expected[name]=("symlink",os.readlink(p))
        elif stat.S_ISDIR(info.st_mode):
            expected[name]=("dir",None)
            for child in p.iterdir(): visit(child,name+"/"+child.name)
        elif stat.S_ISREG(info.st_mode):
            with p.open("rb") as f: expected[name]=("file",hash_stream(f))
        else: raise ValueError("Unsupported runtime backup entry: "+name)
    visit(base,"athena")
    actual={}
    with tarfile.open(path,"r:") as archive:
        for item in archive:
            if item.name in actual: raise ValueError("Duplicate backup entry")
            if item.isdir(): actual[item.name]=("dir",None)
            elif item.issym(): actual[item.name]=("symlink",item.linkname)
            elif item.isfile():
                with archive.extractfile(item) as stream: actual[item.name]=("file",hash_stream(stream))
            elif item.islnk():
                with archive.extractfile(item) as stream: actual[item.name]=("file",hash_stream(stream))
            else: raise ValueError("Unsupported runtime backup entry")
    if expected!=actual: raise ValueError("Runtime changed during backup or archive verification failed")


def local_config(base,*,create=True):
    path=base/CONFIG
    if create and not path.exists() and not path.is_symlink():
        data=dict(name="athena_"+secrets.token_hex(12),password=secrets.token_hex(32),salt=secrets.token_hex(16))
        fd,tmp=tempfile.mkstemp(prefix=".managed-postgres-",dir=base)
        try:
            with os.fdopen(fd,"w") as stream:
                json.dump(data,stream);stream.flush();os.fsync(stream.fileno())
            # The migration holds exclusive local authority and lifecycle locks.
            os.replace(tmp,path)
            result_journal.sync_directory(base)
        finally: Path(tmp).unlink(missing_ok=True)
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"r") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1 or info.st_size>4096:
            raise ValueError("Unsafe PostgreSQL provisioning receipt")
        data=json.load(stream)
    if not NAME.fullmatch(data.get("name","")) or not re.fullmatch("[0-9a-f]{64}",data.get("password","")) or not re.fullmatch("[0-9a-f]{32}",data.get("salt","")):
        raise ValueError("Invalid provisioning receipt")
    return data


def scram_verifier(password,salt):
    # PostgreSQL accepts a pre-computed SCRAM-SHA-256 verifier in CREATE ROLE.
    # A server with statement logging enabled never sees the plaintext password.
    iterations=4096
    salted=pbkdf2_hmac("sha256",password.encode("ascii"),bytes.fromhex(salt),iterations)
    client=hmac.digest(salted,b"Client Key","sha256")
    stored=sha256(client).digest()
    server=hmac.digest(salted,b"Server Key","sha256")
    encode=lambda value:b64encode(value).decode("ascii")
    return f"SCRAM-SHA-256${iterations}:{encode(bytes.fromhex(salt))}${encode(stored)}:{encode(server)}"


def run_admin(sql,*,database="postgres"):
    # Credentials are supplied via stdin, never argv or the public logs.
    environment_vars={k:v for k,v in os.environ.items() if not k.startswith("PG")}
    command=["runuser","-u","postgres","--","psql","-X","-A","-t","-q","-w",
             "-h","/var/run/postgresql","-p","5432","-d",database,"-v","ON_ERROR_STOP=1"]
    completed=subprocess.run(command,input=sql+";\n",text=True,capture_output=True,
                             cwd="/",env=environment_vars,timeout=60)
    if completed.returncode: raise RuntimeError("Local PostgreSQL administration failed; check service and authentication")
    return completed.stdout.strip()


def ensure_service():
    if os.geteuid()!=0:
        raise RuntimeError("Automatic local PostgreSQL provisioning requires root; use ATHENA_POSTGRES_DSN for an existing server")
    if not shutil.which("psql") or not shutil.which("pg_isready") or not any(Path("/usr/lib/postgresql").glob("*/bin/postgres")):
        if not shutil.which("apt-get"):
            raise RuntimeError("Automatic package provisioning requires Debian/Ubuntu; supply an existing PostgreSQL DSN")
        subprocess.run(["apt-get","install","-y","--no-install-recommends","postgresql"],check=True,timeout=900)
    try:
        version=run_admin("SHOW server_version_num")
    except RuntimeError:
        # Start an existing distribution service, never edit authentication or
        # shared cluster settings. No restart of an already responsive server.
        subprocess.run(["service","postgresql","start"],check=True,timeout=120)
        version=run_admin("SHOW server_version_num")
    if int(version)<160000: raise ValueError("PostgreSQL 16+ is required; existing cluster was not altered")


def provision(base,*,admin=run_admin,service=ensure_service,host="127.0.0.1",port=5432):
    service()
    info=local_config(base)
    name,password=info["name"],info["password"]
    psycopg=backend.driver(base)
    # All interpolated strings above are strictly generated and validated;
    # names are unique to this runtime; no existing account is modified.
    verifier=scram_verifier(password,info["salt"])
    row=admin(f"SELECT rolcanlogin AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls) FROM pg_roles WHERE rolname='{name}'")
    if not row:
        admin(f"CREATE ROLE {name} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{verifier}'")
    elif row!="t": raise ValueError("Managed PostgreSQL role has unexpected privileges")
    if admin(f"SELECT rolpassword FROM pg_authid WHERE rolname='{name}'")!=verifier:
        raise ValueError("Managed PostgreSQL role credential identity differs; existing role not modified")
    auth=dict(host=host,port=port,user=name,password=password,connect_timeout=5)
    try:
        # Verify possession before creating or adopting any database.
        with psycopg.connect(dbname="postgres",**auth): pass
    except psycopg.Error:
        raise RuntimeError("Generated PostgreSQL role cannot authenticate; existing role not modified") from None
    owner=admin(f"SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname='{name}'")
    if not owner:
        admin(f"CREATE DATABASE {name} OWNER {name} ENCODING 'UTF8' TEMPLATE template0")
    elif owner!=name: raise ValueError("Managed database is owned by another role")
    try:
        with psycopg.connect(dbname=name,**auth) as conn:
            if int(conn.execute("SHOW server_version_num").fetchone()[0])<160000:
                raise ValueError("PostgreSQL 16+ is required")
            if conn.execute("SHOW fsync").fetchone()[0]!="on" or conn.execute("SHOW full_page_writes").fetchone()[0]!="on":
                raise ValueError("PostgreSQL durability settings are unsafe")
    except psycopg.Error:
        raise RuntimeError("Managed PostgreSQL database cannot be reached") from None
    return psycopg.conninfo.make_conninfo(dbname=name,**auth)


def setup(base,dsn=None,*,provisioner=provision):
    """Caller explicitly selected PostgreSQL. Existing active authority is never replaced."""
    cfg=backend.configuration(base)
    if cfg.get("phase")=="rollback-prepared": raise ValueError("Complete storage rollback first")
    if cfg["backend"]=="postgresql" and cfg.get("phase","active")=="active":
        # Do not replace dependency selection under a live ledger session.
        with (workspace.exclusive(base,"updater"),workspace.exclusive(base,"installation"),
              workspace.exclusive(base,"dashboard"),workspace.exclusive(base),backend.transition(base)):
            cfg=backend.configuration(base)
            if cfg["backend"]!="postgresql" or cfg.get("phase","active")!="active":
                raise RuntimeError("Storage authority changed during setup")
            environment.ensure(base,True,install_system=True)
            backend.driver(base)
            from . import postgres_ledger
            with closing(postgres_ledger.Session(cfg["dsn"],cfg["schema"],read_only=True,concurrent=True,base=base)) as db:
                db.own_authority(cfg["authority_id"],exclusive=True)
                if db.source_sha256!=cfg["source_sha256"]: raise ValueError("Wrong PostgreSQL authority")
                db.verify_contract()
                backend.verify_archive(base,db)
        return dict(backend="postgresql",already_active=True)
    environment.ensure(base,True,install_system=True)
    # The backup and provisioning callback runs inside the existing exclusive
    # cutover locks, after the source snapshot and drained journal validation.
    result={}
    def prepare():
        result["backup"]=str(backup(base))
        selected=dsn or provisioner(base)
        psycopg=backend.driver(base)
        try:
            with psycopg.connect(selected,connect_timeout=5) as conn:
                if int(conn.execute("SHOW server_version_num").fetchone()[0])<160000:
                    raise ValueError("PostgreSQL 16+ is required")
                if conn.execute("SHOW fsync").fetchone()[0]!="on" or conn.execute("SHOW full_page_writes").fetchone()[0]!="on":
                    raise ValueError("PostgreSQL durability settings are unsafe")
        except psycopg.Error:
            raise RuntimeError("PostgreSQL provisioning verification failed") from None
        return selected
    with workspace.exclusive(base,"updater"):
        result.update(operational_storage.migrate(base,dsn,prepare=prepare))
    return result
