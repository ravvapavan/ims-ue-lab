"""Validate dashboard exposure and credential isolation in rendered Helm objects."""

import subprocess
import yaml


def render(values="", error=False):
    result = subprocess.run(
        [
            "helm",
            "template",
            "pair",
            "charts/ue-lab",
            "--set",
            "image.repository=example.org/lab" + ("," + values if values else ""),
        ],
        text=True,
        capture_output=True,
    )
    if error:
        assert result.returncode, values
        return
    assert not result.returncode, result.stderr
    docs = {item["kind"]: item for item in yaml.safe_load_all(result.stdout)}
    pod = docs["Deployment"]["spec"]["template"]["spec"]
    env = [
        {e["name"]: e.get("value", e.get("valueFrom")) for e in c["env"]}
        for c in pod["containers"]
    ]
    assert all(e["BIND"] == "127.0.0.1" for e in env)
    assert all(not any(k.startswith("DASHBOARD_") for k in e) for e in env[1:])
    if "Service" in docs:
        assert env[0]["DASHBOARD_BIND"] == "0.0.0.0"
        svc = docs["Service"]["spec"]
        assert svc["selector"] == docs["Deployment"]["spec"]["selector"]["matchLabels"]
        assert len(svc["ports"]) == 1 and svc["ports"][0]["targetPort"] == 8080
    else:
        assert "DASHBOARD_BIND" not in env[0]
    if "Route" in docs:
        route = docs["Route"]["spec"]
        assert route["to"]["name"] == docs["Service"]["metadata"]["name"]
        assert route["port"]["targetPort"] == svc["ports"][0]["name"]
    assert "Secret" not in docs
    return docs, env[0], pod


plain, env, _ = render()
assert "Service" not in plain and "Route" not in plain and "DASHBOARD_AUTH" not in env
node = "service.enabled=true,service.type=NodePort"
assert render(node)[0]["Service"]["spec"]["ports"][0]["nodePort"] == 30080
assert (
    "nodePort"
    not in render(node + ",service.nodePort=0")[0]["Service"]["spec"]["ports"][0]
)
assert "tls" not in render("route.enabled=true")[0]["Route"]["spec"]
edge = "route.enabled=true,route.tls.enabled=true"
docs, env, pod = render(
    edge + ",dashboard.auth.enabled=true,dashboard.auth.existingSecret=login"
)
assert docs["Route"]["spec"]["tls"] == dict(
    termination="edge", insecureEdgeTerminationPolicy="Redirect"
)
assert env["DASHBOARD_EDGE_TLS"] == "true" and env["DASHBOARD_AUTH"] == "true"
for key in ("username", "password"):
    assert env["DASHBOARD_" + key.upper()]["secretKeyRef"] == dict(
        name="login", key=key
    )
tls = "service.tls.enabled=true,service.tls.existingSecret=cert"
docs, env, pod = render(node + "," + tls + "," + edge)
assert docs["Route"]["spec"]["tls"]["termination"] == "passthrough"
assert pod["volumes"][-1]["secret"]["secretName"] == "cert"
assert "DASHBOARD_TLS_DIR" in env and "DASHBOARD_EDGE_TLS" not in env
assert all(len(c["volumeMounts"]) == 1 for c in pod["containers"][1:])
for invalid in (
    "dashboard.auth.enabled=true",
    "dashboard.auth.password=plaintext",
    "service.tls.enabled=true",
    "route.enabled=true," + tls,
    "service.type=LoadBalancer",
    "service.nodePort=65536",
):
    render(invalid, error=True)
print("PASS dashboard Service, Route, TLS, origin policy and Secret isolation")

render("accounts.a.audio_port=65535", error=True)
render("accounts.a.sip_port=5063", error=True)
render("accounts.b.sip_port=5067", error=True)
render("ue.deploymentMode=invalid", error=True)
render("ue.deploymentMode=onePerPod,accounts.b.video_port=5070", error=True)
for mode in ("direct", "ims"):
    flags = (
        "image.repository=example.org/lab,ue.deploymentMode=onePerPod,"
        "route.enabled=true,route.tls.enabled=true,service.tls.enabled=true,"
        "service.tls.existingSecret=tls,dashboard.auth.enabled=true,"
        "dashboard.auth.existingSecret=login,accounts.b.sip_port=5060,"
        "existingSecret=fixture,mode=" + mode
    )
    resources = list(
        yaml.safe_load_all(
            subprocess.check_output(
                ["helm", "template", "pair", "charts/ue-lab", "--set", flags]
            )
        )
    )

    def by_kind(kind):
        return {
            d["metadata"]["name"]: d["spec"] for d in resources if d["kind"] == kind
        }

    services = by_kind("Service")
    deployments = by_kind("Deployment")
    policies = by_kind("NetworkPolicy")
    assert len(services) == 3 and len(deployments) == len(policies) == 2
    for suffix in ("a", "b"):
        name = "pair-peer-" + suffix
        d = deployments["pair-ue" if suffix == "a" else "pair-ue-b"]
        labels = d["selector"]["matchLabels"]
        assert (
            labels
            == services[name]["selector"]
            == policies[name]["podSelector"]["matchLabels"]
        )
        assert services[name]["clusterIP"] == "None"
        assert (labels == services["pair-ue"]["selector"]) == (suffix == "a")
        assert len(policies[name]["ingress"]) == 2 + (suffix == "a") + (mode == "ims")
        if mode == "ims":
            start = 5062 if suffix == "a" else 5072
            ports = policies[name]["ingress"][-1]["ports"]
            assert {v["port"] for v in ports} == {5060, *range(start, start + 6)}
        if suffix == "b":
            assert "dashboard-tls" not in str(d) and "DASHBOARD_" not in str(d)
print("PASS split UE selectors, port reuse, policy and TLS isolation")

for bad in (
    "ue.count=1",
    "ue.count=27",
    "ue.count=3,accounts.c.audio_port=5062",
    "ue.count=4,accounts.d.password=bad",
):
    render(bad, error=True)
for count, layout in [(3, "sharedPod"), (10, "onePerPod"), (26, "sharedPod")]:
    items = list(
        yaml.safe_load_all(
            subprocess.check_output(
                [
                    "helm",
                    "template",
                    "lab",
                    "charts/ue-lab",
                    "--set",
                    f"image.repository=local/test,mode=ims,existingSecret=sip,ue.count={count},ue.deploymentMode={layout}",
                    "--set-string",
                    "accounts.c.subscriber=00123",
                ]
            )
        )
    )
    config = next(d["data"] for d in items if d["kind"] == "ConfigMap")
    assert len(config) == count + 1
    third = yaml.safe_load(config["ue-c.yaml"])
    assert third["subscriber"] == third["auth_username"] == "00123"
    assert third["sip_port"] == 5080
    pods = [d["spec"]["template"]["spec"] for d in items if d["kind"] == "Deployment"]
    assert len(pods) == (1 if layout == "sharedPod" else count)
    containers = [c for pod in pods for c in pod["containers"]]
    assert len(containers) == count + 1
    for c in containers:
        refs = [
            v["valueFrom"]["secretKeyRef"]["key"]
            for v in c["env"]
            if "secretKeyRef" in v.get("valueFrom", {})
        ]
        assert refs == (
            [] if c["name"] == "mf" else ["UE_" + c["name"][-1].upper() + "_PASSWORD"]
        )
print("PASS count limits, per-UE secrets, generated accounts and overrides")

for limit in ("2", "9", "4.5"):
    render("conference.maxParticipants=" + limit, error=True)
render("conference.maxParticipants=4,accounts.a.video_port=20001", error=True)
assert render()[1]["CONFERENCE_MAX_PARTICIPANTS"] == "3"
_, _, pod = render("conference.maxParticipants=8,ue.count=8")
for c in pod["containers"]:
    assert any(
        e["name"] == "CONFERENCE_MAX_PARTICIPANTS" and e["value"] == "8"
        for e in c["env"]
    )
print("PASS conference capacity, reserved ports, UE and MF configuration")
