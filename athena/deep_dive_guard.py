"""Independent bounded OMP subprocess guardian (no state or science access).

The director passes an already-held flock descriptor to this process. It is
retained until the child process group has been reaped, even if the worker
itself dies. No model request is made by this script except argv from its
already-approved caller.
"""
import os
import select
import signal
import subprocess
import sys
import time


def run(deadline, argv):
    if deadline<=time.monotonic():
        return 1
    with subprocess.Popen(argv,stdin=sys.stdin.buffer,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,start_new_session=True) as child:
        output=bytearray()
        try:
            while True:
                left=deadline-time.monotonic()
                if left<=0 or not select.select([child.stdout],[],[],left)[0]:
                    return 1
                block=os.read(child.stdout.fileno(),8192)
                if not block:
                    break
                output.extend(block)
                if len(output)>65536:
                    return 1
            # Observe completion without reaping the leader. Its PID remains
            # reserved until we have killed any leftover group members.
            while time.monotonic()<deadline:
                ended=os.waitid(os.P_PID,child.pid,os.WEXITED|os.WNOHANG|os.WNOWAIT)
                if ended is not None:
                    break
                time.sleep(min(.01,max(0,deadline-time.monotonic())))
            else:
                return 1
            if ended.si_code!=os.CLD_EXITED or ended.si_status!=0 or not output.strip():
                return 1
            sys.stdout.buffer.write(output)
            return 0
        finally:
            # Kill the model process group even if its leader exited but a
            # child still holds a pipe or is doing background work.
            try:
                os.killpg(child.pid,signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait()


if __name__=="__main__":
    sys.exit(run(float(sys.argv[1]),sys.argv[2:]))
