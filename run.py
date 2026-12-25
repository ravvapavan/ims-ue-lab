import os, sys, subprocess, time

children = []
try:
    children.append(subprocess.Popen([sys.executable, "-B", "app/mf.py"]))
    for n in "01":
        children.append(
            subprocess.Popen(
                [sys.executable, "-B", "app/lab.py"], env=dict(os.environ, SIDE=n)
            )
        )
    while all(p.poll() is None for p in children):
        time.sleep(0.5)
    raise SystemExit("A UE stopped. Check ports 8080/8081 and the UDP ports in README.")
except KeyboardInterrupt:
    pass
finally:
    for p in children:
        if p.poll() is None:
            p.terminate()
    for p in children:
        p.wait()
