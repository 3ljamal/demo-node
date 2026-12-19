#!/usr/bin/env python3
"""
deploy.py v2 - نشر أي تطبيق (image من Docker Hub) على EC2 المحاكى في Floci

أمثلة:
    # تطبيق Python (بورت 8000) مع Postgres
    python deploy.py --image medoelgamal9/demo-app:latest

    # تطبيق Node (بورت 3000) مع Postgres
    python deploy.py --image medoelgamal9/demo-node:latest --port 3000

    # تطبيق من غير قاعدة بيانات، ومسار فحص مختلف
    python deploy.py --image user/site:latest --port 80 --host-port 8080 --db none --health-path /

    # عرض الأوامر اللي هتتنفّذ من غير ما يتصل بحاجة
    python deploy.py --image medoelgamal9/demo-app:latest --dry-run

لا يحتاج مكتبات خارجية. محتاج: aws cli, ssh, docker على جهازك.
"""
import argparse
import os
import re
import shlex
import subprocess
import sys
import time

# عشان الطباعة ما تقعش على الـ Terminal بتاع ويندوز
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ENDPOINT = os.getenv("FLOCI_ENDPOINT", "http://localhost:4566")
KEY_NAME = os.getenv("EC2_KEY_NAME", "my-key")
KEY_FILE = os.getenv("EC2_KEY_FILE", os.path.join(os.path.expanduser("~"), "my-key.pem"))
AMI_ID = os.getenv("EC2_AMI", "ami-ubuntu2404-amd64")
INSTANCE_TYPE = os.getenv("EC2_TYPE", "t2.micro")

os.environ.setdefault("AWS_ACCESS_KEY_ID", "test")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "test")
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")


def log(msg):
    print(f"\n==> {msg}", flush=True)


def fail(msg):
    print(f"\n[ERROR] {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd, check=True):
    p = subprocess.run(cmd, capture_output=True)
    out = (p.stdout + p.stderr).decode(errors="replace").strip()
    if check and p.returncode != 0:
        fail(f"Command failed: {' '.join(cmd)}\n{out}")
    return p.returncode, out


def aws_ec2(*args, check=True):
    return run(["aws", "--endpoint-url", ENDPOINT, "ec2", *args], check=check)


# ---------------- المعاملات ----------------
def default_name(image):
    base = image.split("/")[-1].split(":")[0].lower()
    return re.sub(r"[^a-z0-9_.-]", "-", base)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Deploy a Docker Hub image to a Floci EC2 instance")
    p.add_argument("--image", required=True, help="اسم الـ image مثلا user/app:latest")
    p.add_argument("--name", help="اسم النشر (الافتراضي: اسم الـ image)")
    p.add_argument("--port", type=int, default=8000, help="بورت التطبيق جوه الحاوية (الافتراضي 8000)")
    p.add_argument("--host-port", type=int, help="البورت على الـ instance (الافتراضي نفس --port)")
    p.add_argument("--health-path", default="/health", help="مسار الفحص (الافتراضي /health)")
    p.add_argument("--db", choices=["postgres", "none"], default="postgres")
    p.add_argument("--db-name", default="appdb")
    p.add_argument("--db-user", default="postgres")
    p.add_argument("--db-password", default=os.getenv("DB_PASSWORD", "postgres"))
    p.add_argument("--env", action="append", default=[], metavar="KEY=VALUE",
                   help="متغير بيئة إضافي للتطبيق (ممكن يتكرر)")
    p.add_argument("--instance-id", help="استخدم instance معينة بدل ما يدوّر")
    p.add_argument("--dry-run", action="store_true", help="اطبع الأوامر بس من غير تنفيذ")
    a = p.parse_args(argv)
    a.name = a.name or default_name(a.image)
    a.host_port = a.host_port or a.port
    if not a.health_path.startswith("/"):
        a.health_path = "/" + a.health_path
    for e in a.env:
        if "=" not in e:
            p.error(f"--env لازم يكون KEY=VALUE: {e}")
    return a


# ---------------- السكربتات اللي بتشتغل جوه الـ instance ----------------
SETUP_DOCKER = r"""
set -e
if ! command -v docker >/dev/null 2>&1; then
  echo "Installing Docker..."
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker.io >/dev/null
fi
if ! docker info >/dev/null 2>&1; then
  echo "Starting Docker daemon (vfs)..."
  mkdir -p /etc/docker
  echo '{"storage-driver":"vfs","features":{"containerd-snapshotter":false}}' > /etc/docker/daemon.json
  setsid nohup dockerd > /var/log/dockerd.log 2>&1 < /dev/null &
  for i in $(seq 1 40); do
    docker info >/dev/null 2>&1 && break
    sleep 1
  done
fi
docker info >/dev/null 2>&1 || { echo "Docker daemon is not running"; tail -20 /var/log/dockerd.log; exit 1; }
echo "Docker is ready"
"""


def build_deploy_script(a):
    q = shlex.quote
    app, db, net = a.name, f"{a.name}-db", f"{a.name}-net"
    L = ["set -e"]
    L.append(f"docker rm -f {q(app)} {q(db)} >/dev/null 2>&1 || true")
    L.append(f"docker network inspect {q(net)} >/dev/null 2>&1 || docker network create {q(net)} >/dev/null")
    L.append(f"echo 'Pulling {a.image}'")
    L.append(f"docker pull -q {q(a.image)} >/dev/null")

    env = []
    if a.db == "postgres":
        L.append("docker pull -q postgres:16 >/dev/null")
        L.append("echo 'Starting database...'")
        # الـ volume بيحفظ بيانات الداتا بيز بين كل نشر والتاني
        L.append(
            f"docker run -d --name {q(db)} --network {q(net)} "
            f"-v {q(a.name + '-pgdata')}:/var/lib/postgresql/data "
            f"-e POSTGRES_DB={q(a.db_name)} -e POSTGRES_USER={q(a.db_user)} "
            f"-e POSTGRES_PASSWORD={q(a.db_password)} postgres:16 >/dev/null"
        )
        L.append(
            f"for i in $(seq 1 30); do docker exec {q(db)} pg_isready -U {q(a.db_user)} "
            f"-d {q(a.db_name)} >/dev/null 2>&1 && break; sleep 2; done"
        )
        env += [("DB_HOST", db), ("DB_PORT", "5432"), ("DB_NAME", a.db_name),
                ("DB_USER", a.db_user), ("DB_PASSWORD", a.db_password)]
    env += [tuple(e.split("=", 1)) for e in a.env]
    env_args = " ".join(f"-e {q(k + '=' + v)}" for k, v in env)

    L.append("echo 'Starting application...'")
    L.append(
        f"docker run -d --name {q(app)} --network {q(net)} -p {a.host_port}:{a.port} "
        f"{env_args} {q(a.image)} >/dev/null"
    )
    L.append("docker ps --format 'table {{.Names}}\\t{{.Image}}\\t{{.Status}}\\t{{.Ports}}'")
    return "\n".join(L) + "\n"


def build_health_script(a):
    url = f"http://localhost:{a.host_port}{a.health_path}"
    py = f'import urllib.request;print(urllib.request.urlopen("{url}").read().decode()[:300])'
    return (
        "for i in $(seq 1 30); do\n"
        f"  out=$(python3 -c {shlex.quote(py)} 2>/dev/null) && {{ echo \"$out\"; exit 0; }}\n"
        "  sleep 2\n"
        "done\n"
        f"echo 'Health check failed. Last application logs:'\n"
        f"docker logs --tail 30 {shlex.quote(a.name)} 2>&1\n"
        "exit 1\n"
    )


# ---------------- الـ instance ----------------
def running_instances():
    _, out = aws_ec2(
        "describe-instances",
        "--filters", "Name=instance-state-name,Values=running",
        "--query", "Reservations[].Instances[].InstanceId",
        "--output", "text",
    )
    return out.split()


def container_exists(instance_id):
    _, out = run(["docker", "ps", "--filter", f"name=floci-aws-ec2-{instance_id}", "--format", "{{.Names}}"])
    return bool(out.strip())


def container_state(instance_id):
    """running / stopped / None (مفيش حاوية بالاسم ده)"""
    _, out = run(["docker", "ps", "-a", "--filter", f"name=floci-aws-ec2-{instance_id}",
                  "--format", "{{.Status}}"])
    out = out.strip()
    if not out:
        return None
    return "running" if out.startswith("Up") else "stopped"


def ensure_container_and_sshd(instance_id):
    """بعد إعادة تشغيل الجهاز: الحاوية ممكن تكون واقفة وsshd مش شغّال"""
    name = f"floci-aws-ec2-{instance_id}"
    state = container_state(instance_id)
    if state is None:
        fail(f"No container found for instance {instance_id}.")
    if state == "stopped":
        log(f"Starting stopped instance container {name}")
        run(["docker", "start", name])
    run(["docker", "exec", name, "bash", "-c",
         "pgrep -x sshd >/dev/null || (mkdir -p /run/sshd && /usr/sbin/sshd)"])


def ensure_key():
    _, out = aws_ec2("describe-key-pairs", "--query", "KeyPairs[].KeyName", "--output", "text")
    if KEY_NAME in out.split():
        if not os.path.exists(KEY_FILE):
            fail(f"Key '{KEY_NAME}' exists in Floci but {KEY_FILE} was not found on this machine.")
        return
    log(f"Creating key pair {KEY_NAME}")
    _, material = aws_ec2("create-key-pair", "--key-name", KEY_NAME,
                          "--query", "KeyMaterial", "--output", "text")
    with open(KEY_FILE, "w", newline="\n") as f:
        f.write(material + "\n")


def launch_instance():
    log("Launching a new EC2 instance")
    _, iid = aws_ec2(
        "run-instances", "--image-id", AMI_ID, "--instance-type", INSTANCE_TYPE,
        "--key-name", KEY_NAME, "--count", "1",
        "--query", "Instances[0].InstanceId", "--output", "text",
    )
    iid = iid.strip()
    for _ in range(60):
        if iid in running_instances() and container_exists(iid):
            return iid
        time.sleep(2)
    fail(f"Instance {iid} did not reach the running state.")


def get_instance(wanted=None):
    ensure_key()
    if wanted:
        iid = wanted
    else:
        iid = None
        for cand in running_instances():
            if container_state(cand) is not None:
                iid = cand
                log(f"Using existing instance: {iid}")
                break
        if iid is None:
            iid = launch_instance()
    ensure_container_and_sshd(iid)
    return iid


def ssh_port(instance_id):
    _, out = run(["docker", "port", f"floci-aws-ec2-{instance_id}", "22/tcp"])
    return out.splitlines()[0].rsplit(":", 1)[1].strip()


class Remote:
    def __init__(self, port):
        null = "NUL" if os.name == "nt" else "/dev/null"
        self.base = [
            "ssh", "-i", KEY_FILE, "-p", port,
            "-o", "StrictHostKeyChecking=no",
            "-o", f"UserKnownHostsFile={null}",
            "-o", "PasswordAuthentication=no",
            "-o", "LogLevel=ERROR",
            "-o", "ConnectTimeout=10",
            "root@localhost", "bash", "-s",
        ]

    def run(self, script, check=True, show=True):
        # السكربت بيتبعت عن طريق stdin كبايتات (من غير مشاكل اقتباس أو CRLF)
        p = subprocess.run(self.base, input=script.encode(), capture_output=True)
        out = (p.stdout + p.stderr).decode(errors="replace").strip()
        if show and out:
            print(out, flush=True)
        if check and p.returncode != 0:
            fail("Remote command failed (output printed above).")
        return p.returncode, out

    def wait_ready(self):
        for _ in range(30):
            code, _ = self.run("true", check=False, show=False)
            if code == 0:
                return
            time.sleep(2)
        fail("Could not connect to the instance over SSH.")


def main(argv=None):
    a = parse_args(argv)
    deploy_script = build_deploy_script(a)
    health_script = build_health_script(a)

    if a.dry_run:
        print("### Deployment name:", a.name)
        print("### --- docker setup ---" + SETUP_DOCKER)
        print("### --- deploy ---\n" + deploy_script)
        print("### --- health check ---\n" + health_script)
        return

    log("Looking for an EC2 instance in Floci")
    instance_id = get_instance(a.instance_id)
    port = ssh_port(instance_id)
    log(f"Instance: {instance_id} | SSH port on your machine: {port}")

    remote = Remote(port)
    remote.wait_ready()

    log("Checking Docker inside the instance")
    remote.run(SETUP_DOCKER)

    log(f"Deploying {a.name}")
    remote.run(deploy_script)

    log(f"Health check: http://localhost:{a.host_port}{a.health_path} (inside the instance)")
    code, _ = remote.run(health_script, check=False)
    if code != 0:
        fail("Deployed, but the application did not answer the health check.")
    print(f"\nDeployed '{a.name}' successfully on {instance_id}")


if __name__ == "__main__":
    main()
