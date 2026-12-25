"""Run rendered container commands in a shared Docker network namespace.
Requires helm, docker, PyYAML and an already built image. Uses fixture accounts only.
"""

import os, subprocess, uuid, yaml
from pathlib import Path
from contextlib import ExitStack

image = os.environ.get("LAB_IMAGE", "ims-ue-lab:latest")
platform = os.getenv("LAB_PLATFORM", "linux/amd64")
name = "uecheck-" + uuid.uuid4().hex[:8]


def docker(*args, **opts):
    return subprocess.check_output(["docker", *args], **opts).decode().strip()


def test(ims):
    chart = [
        "helm",
        "template",
        "test",
        "charts/ue-lab",
        "--set",
        "image.repository=local/test",
    ]
    if ims:
        chart += ["--set", "mode=ims,existingSecret=fixture,ims.sketch=true"]
    cfg, deploy = yaml.safe_load_all(subprocess.check_output(chart))
    containers = deploy["spec"]["template"]["spec"]["containers"]
    assert len(containers) == 3
    with ExitStack() as cleanup:
        network = docker("network", "create", name)
        cleanup.callback(docker, "network", "rm", network)
        vol = docker("volume", "create")
        cleanup.callback(docker, "volume", "rm", vol)
        base = ["--platform", platform]
        docker(
            "run",
            "--rm",
            *base,
            "--user",
            "0",
            "-v",
            vol + ":/cfg",
            image,
            "python",
            "-c",
            "from pathlib import Path\nfor k,v in "
            + repr(cfg["data"])
            + ".items(): Path('/cfg',k).write_text(v)"
        )
        opts = [
            *base,
            "--read-only",
            "--user",
            "1001150000:0",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
        ]

        def launch(label, args, cmd):
            cid = docker("run", "-d", "--name", name + label, *opts, *args, image, *cmd)
            cleanup.callback(docker, "rm", "-f", cid)
            return cid

        if ims:
            launch(
                "proxy",
                [
                    "--network",
                    name,
                    "--network-alias",
                    "proxy",
                    "-e",
                    "UE_A_PASSWORD=a",
                    "-e",
                    "UE_B_PASSWORD=b",
                ],
                ["python", "proxy.py"],
            )
        pod = None
        for spec in reversed(containers):
            args = [
                "--network",
                "container:" + pod if pod else name,
                "-v",
                vol + ":/etc/ue-lab:ro",
            ]
            for env in spec["env"]:
                k = env["name"]
                if "value" in env:
                    value = env["value"]
                elif k == "LOCAL":
                    value = ip
                else:
                    assert env["valueFrom"]["secretKeyRef"]["key"] == k
                    value = spec["name"][-1]
                args += ["-e", k + "=" + value]
            cid = launch(spec["name"], args, spec["command"])
            if not pod:
                pod = cid
                ip = docker(
                    "inspect",
                    "-f",
                    "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
                    pod,
                )
        check = """import json,time,urllib.request as u,urllib.error,os
os.environ["LAB_PORT"]="8080"
url="http://127.0.0.1:8080"
for _ in range(65):
    try:
        with u.urlopen(url+"/settings",timeout=2) as r:
            assert r.headers["X-UE-Managed"]=="true"
            assert b"password" not in r.read()
        for n in (1,2):
            s=json.load(u.urlopen(url+"/api/1000"+str(n)+"/status"))
            if s["network"]["mode"]=="ims":assert s["network"]["registration"]=="Registered"
        break
    except Exception:time.sleep(.4)
else:raise RuntimeError("Pod not ready")
try:u.urlopen(u.Request(url+"/settings",b"{}",{"Content-Type":"application/json","X-Lab":"settings"}))
except urllib.error.HTTPError as e:assert e.code==403
else:raise AssertionError("Managed config should reject writes")
"""
        try:
            script = check + Path("tests/midcall.py").read_text()
            subprocess.run(
                ["docker", "exec", "-i", pod, "python", "-u", "-"],
                input=script.encode(),
                check=True,
            )
        except Exception:
            for spec in containers:
                print(docker("logs", "--tail", "12", name + spec["name"]))
            raise
        print("PASS shared pod", "ims" if ims else "direct")


if __name__ == "__main__":
    test(False)
    test(True)
