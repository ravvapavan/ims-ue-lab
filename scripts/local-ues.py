"""Generate a standalone Compose lab on stdout. No operator credentials."""

import argparse
import json
import string

parser = argparse.ArgumentParser()
parser.add_argument("count", type=int, choices=range(2, 27))
parser.add_argument("--mock-ims", action="store_true")
parser.add_argument("--max-participants", type=int, choices=range(3, 9), default=3)
args = parser.parse_args()
keys = string.ascii_lowercase[: args.count]
configs = {}
services = {}
credentials = {}
common = dict(
    CONFERENCE_MAX_PARTICIPANTS=str(args.max_participants),
    UE_COUNT=str(args.count),
    UE_CONFIG_MANAGED="true",
    UE_PEER_PREFIX="ue-",
    MF="mf",
    BIND="0.0.0.0",
    UE_MODE="ims" if args.mock_ims else "direct",
    IMS_SKETCH="true",
)
for i, k in enumerate(keys):
    name = "ue-" + k
    number = str(10001 + i)
    port = 5060 + 10 * i
    secret = f"UE_{k.upper()}_PASSWORD"
    configs[name] = {
        "content": json.dumps(
            dict(
                subscriber=number,
                auth_username=number,
                password_env=secret,
                sip_port=port,
                audio_port=port + 2,
                adc_port=port + 4,
                video_port=port + 6,
            )
        )
    }
    env = dict(common, SIDE=str(i), LOCAL=name)
    if args.mock_ims:
        credentials[secret] = env[secret] = "fixture-" + k
    services[name] = dict(
        build=".",
        environment=env,
        depends_on=["mf"] + (["proxy"] if args.mock_ims else []),
    )
services["ue-a"]["ports"] = ["127.0.0.1:${LAB_PORT:-8092}:8080"]
services["mf"] = dict(build=".", command=["python", "-B", "mf.py"], environment=common)
for service in services.values():
    service["configs"] = [
        dict(source=k, target=f"/lab/config/{k}.yaml") for k in configs
    ]
if args.mock_ims:
    services["proxy"] = dict(
        build=".",
        command=["python", "proxy.py"],
        environment=dict(credentials, UE_COUNT=str(args.count)),
    )
print(json.dumps(dict(services=services, configs=configs), indent=2))
