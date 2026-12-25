# Workstation transfer and public repository handoff

The transferable unit is this repository root, with Dockerfile, Compose files, app, config, charts and hidden GitHub workflows. This guide requires no previous chat session. The new machine needs its own login sessions. There is no need to copy a Mac home directory, Docker volumes, Git credentials or OpenShift tokens.

## 1. Receive and verify

Copy the ZIP, chart archive, optional Linux AMD64 image and SHA256SUMS to one directory. With all artifacts present, run the following in that directory. If using only source, compare its individual digest with the manifest. On macOS use `shasum -a 256` in place of `sha256sum`.

```bash
sha256sum -c SHA256SUMS
unzip ims-ue-lab-source.zip
cd ims-ue-lab
docker version
docker compose version
```

The source also works after a normal Git clone. Use Python 3.12 for native tests. Docker Engine with Compose v2 is the tested local runtime. On a RHEL workstation with Podman only, use the OpenShift path or build and push the Dockerfile with Podman. The access required depends on where traffic originates.

| Identity | Where to sign in | Purpose |
|---|---|---|
| Workstation account | Local operating system | Source, Docker and editor access |
| GitHub account | `gh auth login --web` | Own or contribute to the public repository |
| Registry account | `docker login` or `podman login` | Push images to a registry reachable by OpenShift |
| Cluster account | `oc login` using the site login flow | Namespace, Secret, Helm and port forwarding |
| Two provisioned SIP accounts | Private Docker env file or OpenShift Secret | SIP Digest authentication at the IMS network |

An editor or AI account can be different. Open this directory as the project and use the implementation notes below for context. Never paste passwords or tokens into a chat, tracked file, issue or trace.

## 2. Choose the execution environment

**Offline Linux AMD64 image.** The accompanying archive contains the prepared source build tagged `ims-ue-lab:latest`. It is separate from the public source ZIP. If your machine uses ARM64, build from source or pull the ARM64 release after publication.

```bash
docker load -i ../ims-ue-lab-linux-amd64.tar.gz
docker image inspect ims-ue-lab:latest --format '{{.Os}}/{{.Architecture}} {{.Id}}'
export LAB_PORT=8120
docker compose -p pair -f compose.yaml -f compose.image.yaml up --no-build -d
LAB_PORT=8120 python3 smoke.py
docker compose -p pair -f compose.yaml -f compose.image.yaml down
```

The smoke test starts and ends calls. Wait for [the dashboard](http://127.0.0.1:8120/) to load first. To build locally instead, run `docker build -t ims-ue-lab:latest .`. To use a registry image set `UE_IMAGE` to its full name including tag, then run `docker pull "$UE_IMAGE"` first.

**External IMS over Compose.** Copy the sample files into a private directory. The P-CSCF must be reachable from the running containers. For NAT, the host must also accept and forward incoming UDP on the advertised ports. A workstation VPN alone does not establish return routing.

```bash
umask 077
mkdir -p private/config
cp config/*.yaml private/config/
cp .env.example private/lab.env
```

In `private/lab.env` fill in the two password variables using a local editor. Use single quotes for literal dollar signs in Compose env files. Set `LAB_PORT=8120` and append `IMS_HOST_IP` with the actual reachable IPv4 address of the Docker host. Keep this file private. Configure the home domain, proxy host and UDP port in `private/config/ims.yaml`. Set mode to ims and start with sketch disabled. Enter subscriber, authentication username and advertised host IPv4 in each UE file. Leave local_ip blank. Read the [field reference](IMS.md#configuration-file-reference). The enabled ports must match compose.ports.yaml. Use the following from Bash on the new machine.

```bash
export LAB_CONFIG=./private/config
pair_compose() {
  docker compose --env-file private/lab.env -p external-pair \
    -f compose.yaml -f compose.ims.yaml -f compose.image.yaml -f compose.ports.yaml "$@"
}
pair_compose config -q
pair_compose up -d --no-build --force-recreate
pair_compose ps
```

The browser shows mounted settings as read-only. After editing the private files, end calls and repeat the up command. There is no rebuild. Use `pair_compose down` to stop. For Linux with SELinux the shared mount uses the z label. Do not mount a home directory. For a remote workstation, forward the dashboard via an authorized SSH tunnel such as `ssh -N -L 8120:127.0.0.1:8120 user@lab-host` and open localhost. For cluster deployment follow [OpenShift](OPENSHIFT.md) instead.

## 3. Publish your own GitHub repository

Choose a public name and owner. Review the Apache license and NOTICE, internal sharing policy and third-party components before release. The clean ZIP excludes Git history. Run these steps only for a new repository. If collaborating on an existing one, clone it with your own account instead.

```bash
gh auth login --web
gh auth status
git init -b main
git config user.name "Your public author name"
git config user.email "Your GitHub noreply address"
git add .github .gitignore .dockerignore .env.example Dockerfile LICENSE NOTICE README.md \
  app charts config deploy docs scripts tests compose*.yaml requirements*.txt run.py smoke.py
git status --short
git diff --cached --check
git diff --cached
```

Review every staged file. In particular check config, logs, subscriber identities, SIP addresses, custom server URLs and any local files created after extraction. Keep `private/`, ZIPs, image archives, Helm site values and tokens out of Git. When ready to publish, use your own repository owner. The following creates a public remote and pushes main.

```bash
git commit -m "Initial two-UE IMS lab and OpenShift chart"
OWNER=$(gh api user --jq .login)
gh repo create "$OWNER/ims-ue-lab" --public --source=. --remote=origin --push
```

The test workflow checks direct and IMS labs plus Helm. After CI passes, run **Actions → Publish UE image and Helm chart → Run workflow** on main. It uses the repository's temporary GitHub token with package write permission. It builds Linux amd64 and arm64 and pushes `ghcr.io/<lowercase-owner>/<lowercase-repo>:latest` and a `sha-<full-commit>` tag. Download the packaged chart from that run. Verify package visibility separately before expecting anonymous pulls. For a restricted cluster, mirror the image into an approved registry. No registry, GitHub or cluster credentials are supplied.

## 4. Continue development

The application entry point is [lab.py](../app/lab.py). See [ims.py](../app/ims.py) for SIP registration and routing, [channels.py](../app/channels.py) for media renegotiation, [video.py](../app/video.py) and [live.py](../app/live.py) for RTP and browser transport. [bootstrap.py](../app/bootstrap.py) and [mf.py](../app/mf.py) implement the lab bootstrap control path. The web UI lives in [index.html](../app/index.html). Keep public defaults in config and Helm values aligned.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-ims.txt
PYTHONPATH=app python -m unittest discover -s tests
node tests/audio-worklet.cjs
bash scripts/check-chart.sh
# Uses temporary Docker resources, a prebuilt local image and Helm 3
LAB_PLATFORM=linux/amd64 python tests/pod_lab.py
```

Phases 1–7 cover two UEs, direct and Digest proxy calls, PCMA, H.264, browser media, staged bootstrap and whiteboard DC, and video upgrade/downgrade. Synthetic tests cover the browser media bridge. Hardware access depends on the browser and permissions. The next milestone is external IMS testing. Record the actual P-CSCF transport and Digest requirements, return path, SDP rewriting, UAG media addresses, feature capabilities and available IMS AS/DCSF/MF interfaces. Redact captures before sharing. A REGISTER success or a local whiteboard download alone does not establish operator DC support.
