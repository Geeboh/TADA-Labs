"""Owned, immutable virtual environments for managed ATHENA revisions.

No system pip, no inherited site packages. A generation is published only
after its interpreter and dependency contract have passed qualification.
"""
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid
import venv

PINS=("psycopg[binary]==3.2.10","duckdb==1.4.3","typing_extensions==4.15.0")
PERMISSION_CONTRACT=2
ACL_ATTRIBUTES=("system.posix_acl_access","system.posix_acl_default")
ACL_ABSENT={errno.ENODATA,errno.ENOTSUP,errno.EOPNOTSUPP}
VERSIONS={"psycopg":"3.2.10","psycopg-binary":"3.2.10","duckdb":"1.4.3","typing-extensions":"4.15.0"}


def private(path,*,create=True):
    if create: path.mkdir(mode=0o700,exist_ok=True)
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
        raise ValueError("Unsafe managed environment directory: "+str(path))
    return path


def contract(storage):
    executable=str(Path(getattr(sys,"_base_executable",sys.executable)).resolve())
    return dict(python=executable,version=list(sys.version_info[:3]),pins=list(PINS if storage else ()),
                permissions=PERMISSION_CONTRACT)


def key(storage):
    return hashlib.sha256(json.dumps(contract(storage),sort_keys=True).encode()).hexdigest()[:24]


def read_ready(base,storage):
    root=base/"environments"
    if not root.exists(): return None
    private(root,create=False)
    marker=root/(key(storage)+".json")
    if not marker.exists() and not marker.is_symlink(): return None
    fd=os.open(marker,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"r") as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_size>8192:
            raise ValueError("Unsafe environment receipt")
        data=json.load(stream)
    if data.get("contract")!=contract(storage): raise ValueError("Environment contract mismatch")
    generation=data.get("generation","")
    if not isinstance(generation,str) or not generation.startswith(key(storage)+"-") or "/" in generation or ".." in generation:
        raise ValueError("Invalid environment generation")
    directory=private(root/generation,create=False)
    env=private(directory/".venv",create=False)
    interpreter=env/"bin/python"
    if not interpreter.is_file() or interpreter.resolve()!=Path(contract(storage)["python"]) or not (env/"pyvenv.cfg").is_file():
        raise ValueError("Managed environment missing interpreter; restore or repair it")
    return env


def clear_inherited_acl(directory):
    """Isolate only a newly created, owned generation before writing into it.

    On Linux default POSIX ACLs take precedence over umask. Do not modify
    parent ACLs, prior environments, symlinks or any external object.
    """
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        info=os.fstat(fd)
        if info.st_uid!=os.getuid() or info.st_mode&0o077:
            raise ValueError("Unsafe new environment generation")
        for attribute in ACL_ATTRIBUTES:
            try: os.removexattr(fd,attribute)
            except OSError as exc:
                if exc.errno not in ACL_ABSENT: raise
            # A filesystem that refuses to remove an existing ACL must fail.
            try: os.getxattr(fd,attribute)
            except OSError as exc:
                if exc.errno not in ACL_ABSENT: raise
            else: raise ValueError("Inherited ACL remains on new environment")
        os.fchmod(fd,0o700)
        if stat.S_IMODE(os.fstat(fd).st_mode)!=0o700:
            raise ValueError("Cannot enforce private environment generation")
    finally: os.close(fd)


def owned_directory(path):
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o022:
        raise ValueError("Unsafe managed environment directory: "+str(path))
    return path


def site_packages(env):
    # Check every component without following links, not only the leaf.
    try:
        path=owned_directory(env)
        for part in ("lib",f"python{sys.version_info.major}.{sys.version_info.minor}","site-packages"):
            path=owned_directory(path/part)
    except (OSError,ValueError) as exc:
        raise ValueError("Unsafe managed site-packages") from exc
    return path


def tighten_generated_modes(env):
    """Some Python distributions copy template modes after writing files.
    Tighten only artifacts in the fresh, still-unpublished private tree.
    Refuse foreign, nonregular, or hardlinked objects; never chmod links.
    Reuse/qualification never calls this repair function.
    """
    private(env.parent,create=False)
    if env.is_symlink(): raise ValueError("Linked managed environment root")
    def fail(error): raise error
    def tighten(path):
        original=path.lstat()
        if original.st_uid!=os.getuid():
            raise ValueError("Foreign-owned generated environment artifact: "+str(path))
        if stat.S_ISLNK(original.st_mode): return
        directory=stat.S_ISDIR(original.st_mode)
        if not directory and (not stat.S_ISREG(original.st_mode) or original.st_nlink!=1):
            raise ValueError("Unsafe generated environment artifact: "+str(path))
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC|
                   (os.O_DIRECTORY if directory else 0))
        try:
            info=os.fstat(fd)
            if (info.st_dev,info.st_ino)!=(original.st_dev,original.st_ino) or info.st_uid!=os.getuid() or (
                    not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1)):
                raise ValueError("Generated environment artifact changed: "+str(path))
            mode=stat.S_IMODE(info.st_mode)
            if mode&0o022:
                os.fchmod(fd,mode&~0o022)
                if os.fstat(fd).st_mode&0o022: raise ValueError("Cannot secure generated artifact: "+str(path))
        finally: os.close(fd)
    tighten(env)
    for parent,dirs,files in os.walk(env,followlinks=False,onerror=fail):
        for name in (*dirs,*files): tighten(Path(parent)/name)


def validate_tree(env):
    """Before executing or publishing a generation, reject writable or
    foreign-owned artifacts and links outside the owned tree, except its
    standard interpreter links to the contracted system Python."""
    owned_directory(env)
    owned_directory(env.parent)
    site_packages(env)
    allowed={"bin/python","bin/python3",f"bin/python{sys.version_info.major}.{sys.version_info.minor}"}
    expected=Path(contract(False)["python"])
    def fail(error): raise error
    for parent,dirs,files in os.walk(env,followlinks=False,onerror=fail):
        for name in (*dirs,*files):
            path=Path(parent)/name
            info=path.lstat()
            if info.st_uid!=os.getuid():
                raise ValueError("Foreign-owned environment artifact: "+str(path))
            if stat.S_ISLNK(info.st_mode):
                resolved=path.resolve(strict=True)
                if resolved.is_relative_to(env.resolve()): continue
                if path.relative_to(env).as_posix() in allowed and resolved==expected: continue
                raise ValueError("External managed environment link: "+str(path))
            if not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)) or info.st_mode&0o022:
                raise ValueError("Unsafe managed environment artifact: "+str(path))
            if stat.S_ISREG(info.st_mode) and info.st_nlink!=1:
                raise ValueError("Linked managed environment artifact: "+str(path))


def qualify(env,storage):
    validate_tree(env)
    code=("import sys; assert sys.prefix != sys.base_prefix;"
          "assert not any('site-packages' in p and not p.startswith(sys.prefix) for p in sys.path)")
    if storage:
        code+="; import importlib.metadata as m; import psycopg, duckdb; assert all(m.version(k)==v for k,v in "+repr(VERSIONS)+".items())"
    subprocess.run([str(env/"bin/python"),"-I","-B","-c",code],check=True,timeout=60,
                   env=clean_env())


def clean_env():
    return {k:v for k,v in os.environ.items() if not k.startswith(("PYTHON","PIP_"))}


def ensure(base,storage=False,*,install_system=False):
    root=private(Path(base)/"environments")
    fd=os.open(root/"build.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1:
            raise ValueError("Unsafe managed environment build lock")
        fcntl.flock(fd,fcntl.LOCK_EX)
        existing=read_ready(base,storage)
        if existing:
            qualify(existing,storage)
            return existing
        generation=key(storage)+"-"+uuid.uuid4().hex
        # A fresh generation, never adoption of a previously published tree.
        directory=root/generation
        directory.mkdir(mode=0o700)
        clear_inherited_acl(directory)
        env=directory/".venv"
        old_umask=os.umask(0o077)
        try:
            # Build at the final path: venv scripts contain absolute paths.
            venv.EnvBuilder(with_pip=False,symlinks=True).create(env)
            tighten_generated_modes(env)
            private(env,create=False)
            validate_tree(env)
            if storage:
                command=[str(env/"bin/python"),"-I","-m","ensurepip","--default-pip"]
                try:
                    subprocess.run(command,env=clean_env(),check=True,timeout=120)
                except subprocess.CalledProcessError:
                    if not install_system or os.geteuid()!=0 or not shutil.which("apt-get"):
                        raise RuntimeError("Python ensurepip unavailable; install the matching python3-venv package or run managed storage setup as root")
                    subprocess.run(["apt-get","install","-y","--no-install-recommends",
                                    f"python{sys.version_info.major}.{sys.version_info.minor}-venv"],check=True,timeout=900)
                    subprocess.run(command,env=clean_env(),check=True,timeout=120)
                tighten_generated_modes(env)
                validate_tree(env)
                links=[]
                if os.environ.get("ATHENA_WHEELHOUSE"):
                    wheels=Path(os.environ["ATHENA_WHEELHOUSE"]).absolute()
                    info=wheels.lstat()
                    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o022:
                        raise ValueError("Unsafe ATHENA_WHEELHOUSE")
                    links=["--no-index","--find-links",str(wheels)]
                subprocess.run([str(env/"bin/python"),"-I","-m","pip","--isolated","install",
                                "--disable-pip-version-check","--no-input","--only-binary=:all:",*links,*PINS],
                               env=clean_env(),check=True,timeout=600)
                tighten_generated_modes(env)
                validate_tree(env)
                subprocess.run([str(env/"bin/python"),"-I","-m","pip","--isolated","check"],
                               env=clean_env(),check=True,timeout=60)
            qualify(env,storage)
            from os import fsync
            # Publish only after the environment's files/directories are durable.
            for parent,dirs,files in os.walk(directory,topdown=False):
                for name in files:
                    path=Path(parent)/name
                    if not path.is_symlink():
                        with path.open("rb") as stream: fsync(stream.fileno())
                dfd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY)
                try: fsync(dfd)
                finally: os.close(dfd)
            tmp,filename=tempfile.mkstemp(prefix=".environment-",dir=root)
            try:
                with os.fdopen(tmp,"w") as stream:
                    json.dump(dict(generation=generation,contract=contract(storage)),stream)
                    stream.flush();fsync(stream.fileno())
                os.replace(filename,root/(key(storage)+".json"))
                dfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
                try: fsync(dfd)
                finally: os.close(dfd)
            finally: Path(filename).unlink(missing_ok=True)
            return env
        except BaseException:
            # This generation has not been selected; retain it for diagnosis,
            # never modify an earlier qualified environment.
            raise
        finally: os.umask(old_umask)
    finally: os.close(fd)


def storage_site(base):
    env=read_ready(base,True)
    return site_packages(env) if env else None
