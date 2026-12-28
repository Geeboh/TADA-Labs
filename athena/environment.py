"""Owned, immutable virtual environments for managed ATHENA revisions.

No system pip, no inherited site packages. A generation is published only
after its interpreter and dependency contract have passed qualification.
"""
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
VERSIONS={"psycopg":"3.2.10","psycopg-binary":"3.2.10","duckdb":"1.4.3","typing-extensions":"4.15.0"}


def private(path):
    path.mkdir(mode=0o700,exist_ok=True)
    info=path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
        raise ValueError("Unsafe managed environment directory: "+str(path))
    return path


def contract(storage):
    executable=str(Path(getattr(sys,"_base_executable",sys.executable)).resolve())
    return dict(python=executable,version=list(sys.version_info[:3]),pins=list(PINS if storage else ()))


def key(storage):
    return hashlib.sha256(json.dumps(contract(storage),sort_keys=True).encode()).hexdigest()[:24]


def read_ready(base,storage):
    root=base/"environments"
    if not root.exists(): return None
    private(root)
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
    directory=private(root/generation)
    env=private(directory/".venv")
    interpreter=env/"bin/python"
    if not interpreter.is_file() or interpreter.resolve()!=Path(contract(storage)["python"]) or not (env/"pyvenv.cfg").is_file():
        raise ValueError("Managed environment missing interpreter; restore or repair it")
    return env


def site_packages(env):
    path=env/"lib"/f"python{sys.version_info.major}.{sys.version_info.minor}"/"site-packages"
    if not path.is_dir() or path.is_symlink() or path.stat().st_uid!=os.getuid() or path.stat().st_mode&0o022:
        raise ValueError("Unsafe managed site-packages")
    return path


def qualify(env,storage):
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
        fcntl.flock(fd,fcntl.LOCK_EX)
        existing=read_ready(base,storage)
        if existing:
            qualify(existing,storage)
            return existing
        generation=key(storage)+"-"+uuid.uuid4().hex
        directory=private(root/generation)
        env=directory/".venv"
        try:
            # Build at the final path: venv scripts contain absolute paths.
            venv.EnvBuilder(with_pip=False,symlinks=True).create(env)
            env.chmod(0o700)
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
    finally: os.close(fd)


def storage_site(base):
    env=read_ready(base,True)
    return site_packages(env) if env else None
