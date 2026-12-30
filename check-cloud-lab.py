#!/usr/bin/python3 -I
"""Read-only, post-reboot checks for labonsky-lab. Run from the login user's Fish."""
import csv
import json
import os
import platform
import pwd
import re
import shutil
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

counts = Counter()
home = Path.home()
config = Path(os.getenv("XDG_CONFIG_HOME") or home / ".config")
kernel = platform.release()
# Use system tools for diagnostics. Keep the caller's PATH for shell checks.
system_env = dict(os.environ, LC_ALL="C", PATH="/usr/sbin:/usr/bin:/sbin:/bin")


def report(status, label):
    counts[status] += 1
    print(f"  {status:4}  {label}")


def check(label, ok, detail="", *, warn=False):
    if not ok and detail:
        label += f" — {detail}"
    report("PASS" if ok else ("WARN" if warn else "FAIL"), label)


def query(*args, stdin=subprocess.DEVNULL):
    try:
        p = subprocess.run(args, env=system_env, stdin=stdin,
                           capture_output=True, text=True, timeout=15)
        if p.returncode == 0:
            return p.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def run(*args):
    return query(*args) or ""


def success(*args):
    return query(*args) is not None


def read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def service(name):
    for state in ("enabled", "active"):
        check(f"{name} {state}", run("systemctl", "is-" + state, name) == state)


def packages():
    check("Debian 13 amd64", platform.freedesktop_os_release().get("VERSION_CODENAME") == "trixie"
          and run("dpkg", "--print-architecture") == "amd64")
    installed = {}
    db = run("dpkg-query", "-W", r"-f=${Package} ${db:Status-Status} ${Version}\n")
    if not db:
        report("FAIL", "Cannot read dpkg package inventory")
        return
    for line in db.splitlines():
        fields = line.split()
        if len(fields) == 3 and fields[1] == "installed":
            installed[fields[0]] = fields[2]
    groups = {
        "CLI": """ca-certificates curl git python3 tar gzip xz-utils unzip gpg micro bat eza
                  iproute2 fastfetch fzf tealdeer hwinfo wget bsdextrautils man-db
                  procps ncurses-term passwd fish""",
        "Virtualization": """qemu-system-x86 qemu-utils ovmf libvirt-daemon-system
                             libvirt-daemon-driver-qemu libvirt-daemon-driver-network
                             libvirt-clients dnsmasq-base virt-install cloud-image-utils openssh-client python3-venv""",
        "Cooling": "lm-sensors dkms build-essential it87-dkms coolercontrold",
        "GPU": "cuda-keyring nvidia-driver-cuda nvidia-kernel-open-dkms cuda-toolkit-13-5",
        "Network and kernel": f"ifenslave firmware-realtek linux-image-amd64 linux-headers-amd64 linux-headers-{kernel}",
    }
    for name, group in groups.items():
        missing = sorted(set(group.split()) - installed.keys())
        check(name + " packages", not missing, "missing " + ", ".join(missing))
    fish = installed.get("fish", "")
    check("Fish >= 4.1", fish and success("dpkg", "--compare-versions", fish, "ge", "4.1"))
    apt = Path("/etc/apt/sources.list.d")
    major = fish.split(":")[-1].split(".")[0]
    check("Fish APT source and signing key",
          read(apt / "labonsky-fish.list") == "deb [arch=amd64 signed-by=/etc/apt/keyrings/fish-stable.gpg] "
          f"https://download.opensuse.org/repositories/shells:/fish:/release:/{major}/Debian_13/ /"
          and Path("/etc/apt/keyrings/fish-stable.gpg").is_file())
    pins = read("/etc/apt/preferences.d/labonsky-fish.pref")
    check("Fish APT priorities 500 / -1", all(
        f'Package: {pkg}\nPin: origin "download.opensuse.org"\nPin-Priority: {priority}' in pins
        for pkg, priority in (("fish", 500), ("*", -1))))
    sources = "\n".join(read(p) for p in apt.glob("*") if p.suffix in (".list", ".sources"))
    sources = "\n".join(line.split("#")[0] for line in sources.splitlines())
    for name, url in (("CoolerControl", "apt.coolercontrol.org"),
                      ("CUDA", "developer.download.nvidia.com/compute/cuda/repos/debian13/x86_64")):
        check(name + " APT source", url in sources)
    # APT can supply contrib via debian.sources or an equivalent one-line entry.
    targets = run("apt-get", "indextargets", "--format", "$(CODENAME) $(COMPONENT) $(ARCHITECTURE)",
                  "Identifier: Packages")
    check("Debian contrib for NVIDIA", "trixie contrib amd64" in targets.splitlines(),
          "no trixie contrib amd64 package index in local APT metadata", warn=not targets)
    backports = read(apt / "lab-backports.sources")
    check("Backports with firmware", all(x in backports for x in
          ("Suites: trixie-backports", "Components: main non-free-firmware", "Types: deb")))


def boot():
    check("Running Backports kernel " + kernel,
          "~bpo13" in run("dpkg-query", "-W", "-f=${Version}", "linux-image-amd64") and
          "linux-image-" + kernel in run("dpkg-query", "-W", "-f=${Depends}", "linux-image-amd64"),
          "check kernel selection or pending reboot")
    check("Boot image and initramfs", all(Path("/boot", x + kernel).is_file()
          for x in ("vmlinuz-", "initrd.img-")))
    dkms = run("dkms", "status", "-k", kernel)
    for module in ("it87", "nvidia"):
        check(f"{module} DKMS for running kernel", any(
            row.startswith(module + "/") and kernel in row and ": installed" in row
            for row in dkms.splitlines()))
        check(module + " loaded", Path("/sys/module", module).is_dir())
    grub = read("/etc/default/grub.d/99-usb-timeout.cfg")
    cmdline = read("/proc/cmdline").split()
    for flag in ("usbcore.initial_descriptor_timeout=500", "usbcore.use_both_schemes=0"):
        check(flag + " in GRUB and running kernel", flag in grub and flag in cmdline)


def shell():
    check("Fish login shell", pwd.getpwuid(os.getuid()).pw_shell == "/usr/bin/fish"
          and shutil.which("fish") == "/usr/bin/fish")
    check("Micro is EDITOR and VISUAL", all(os.getenv(k) == "micro" for k in ("EDITOR", "VISUAL")))
    paths = os.get_exec_path()
    missing = [p for p in (str(home / ".local/bin"), "/usr/local/sbin", "/usr/sbin",
                            "/usr/local/cuda/bin") if p not in paths]
    check("User, admin and CUDA PATH", not missing, ", ".join(missing))
    for tool in ("codex", "zellij"):
        binary = home / ".local/bin" / tool
        check(tool + " installed and selected", binary.is_file() and os.access(binary, os.X_OK)
              and shutil.which(tool) == str(binary))
    check("bat command", shutil.which("bat"))
    fish = config / "fish"
    loader = fish / "conf.d/zz-labonsky.fish"
    cachy = fish / "labonsky/cachyos.fish"
    check("Fish loader and adapted CachyOS defaults", "labonsky/cachyos.fish" in read(loader)
          and all(x in read(cachy) for x in ("# Generated from CachyOS/", "fastfetch", "eza",
                                            "function big", "alias update=")))
    managed = read(loader)
    expected = {"local bin": "$HOME/.local/bin", "local sbin": "/usr/local/sbin",
                "system sbin": "/usr/sbin", "CUDA": "/usr/local/cuda/bin",
                "EDITOR": "set -gx EDITOR micro", "VISUAL": "set -gx VISUAL micro"}
    missing = [key for key, value in expected.items() if value not in managed]
    check("Fish loader matches bootstrap", not missing,
          "missing directives: " + ", ".join(missing), warn=True)
    for path in (loader, cachy):
        check(path.name + " syntax", success("fish", "--no-config", "--no-execute", str(path)))
    plugins = {line.strip().split("@")[0] for line in read(fish / "fish_plugins").splitlines()}
    for plugin, pattern in (("jorgebucaran/fisher", "functions/fisher.fish"),
                            ("pure-fish/pure", "functions/*pure*.fish"),
                            ("jorgebucaran/autopair.fish", "**/*autopair*.fish")):
        check("Fish plugin " + plugin, plugin in plugins and any(fish.glob(pattern)))
    check("Previous login shell saved", any(read(p) for p in
          (home / ".local/state/bootstrap-cloud-lab").glob("fish.*/previous-shell")), warn=True)
    try:
        rows = json.loads(read(config / "fastfetch/config.jsonc"))["modules"]
        labels = [(m.get("key"), m.get("text", "")) for m in rows if isinstance(m, dict)]
        for label, dev in (("NIC 1", "lan5g"), ("NIC 2", "lan10g"), ("Bond", "bond0"), ("VPN", "tailscale0")):
            check(f"Fastfetch {label} → {dev}", any(k == label and f"dev {dev} " in t for k, t in labels),
                  "check the layout or run bootstrap.sh --fastfetch-only", warn=True)
    except (ValueError, KeyError, TypeError):
        report("WARN", "Fastfetch layout missing or custom JSONC")


def btop():
    binary = "/usr/local/bin/btop"
    check("Local btop selected", shutil.which("btop") == binary)
    build = re.sub(r"\x1b\[[0-9;]*m", "", run(binary, "--version"))
    check("btop 1.4.8 with GPU support", re.search(r"btop version: 1\.4\.8(?:\+|\s|$)", build)
          and "GPU_SUPPORT=true" in build.split())
    expected = {"cpu_sensor": '"k10temp/Tctl"', "check_temp": "true", "show_coretemp": "false",
                "show_gpu_info": '"On"', "cpu_graph_lower": '"Auto"', "shown_boxes": '"cpu mem net proc"'}
    settings = {}
    for line in read(config / "btop/btop.conf").splitlines():
        key, _, value = line.partition("=")
        settings[key.strip()] = value.strip()
    # btop writes lowercase booleans when saving the bootstrap configuration.
    for key in ("check_temp", "show_coretemp"):
        settings[key] = settings.get(key, "").lower()
    wrong = [key for key, value in expected.items() if settings.get(key) != value]
    check("btop Tctl and embedded GPU layout", not wrong, "check " + ", ".join(wrong))


def network():
    service("networking")
    # The installer splits the auto line, then consumes the next six lines verbatim.
    lines = Path("/etc/network/interfaces").read_text().splitlines()
    expected = ["iface bond0 inet dhcp", "    bond-mode active-backup", "    bond-miimon 100",
                "    bond-updelay 200", "    bond-slaves lan10g lan5g", "    bond-primary lan10g"]
    start = next((i for i, line in enumerate(lines) if line.split() == ["auto", "bond0"]), len(lines))
    end = start + 1 + len(expected)
    following = next((s.strip() for s in lines[end:] if s.strip() and not s.lstrip().startswith("#")), "")
    declaration = r"^(?:iface|mapping|auto|allow-\S+|source|source-directory)(?:\s|$)"
    extra = lines[:start] + lines[end:]
    for path in Path("/etc/network/interfaces.d").rglob("*"):
        if path.is_file():
            extra.extend(read(path).splitlines())
    conflict = re.compile(r"^\s*(?:iface|auto|allow-auto|allow-hotplug)\s+.*\b(?:lan5g|lan10g|bond0)\b")
    check("Persistent ifupdown active-backup configuration",
          lines[start + 1:end] == expected and (not following or re.match(declaration, following))
          and not any(conflict.match(s) for s in extra))
    proc = read("/proc/net/bonding/bond0")
    check("Active-backup, preferred lan10g, automatic failback",
          "fault-tolerance (active-backup)" in proc and "Primary Slave: lan10g (primary_reselect always)" in proc)
    check("100 ms polling and 200 ms up delay",
          "MII Polling Interval (ms): 100" in proc.splitlines() and "Up Delay (ms): 200" in proc.splitlines())
    check("Both ports attached", set(re.findall(r"Slave Interface: (\S+)", proc)) == {"lan10g", "lan5g"})
    active = read("/sys/class/net/bond0/bonding/active_slave")
    check("Active member " + (active or "missing"), active == "lan10g", warn=active == "lan5g")
    for dev, pci, speed in (("lan10g", "0x8127", "10000"), ("lan5g", "0x8126", "5000")):
        path = Path("/sys/class/net") / dev
        check(dev + " Realtek " + pci[2:], read(path / "device/vendor") == "0x10ec"
              and read(path / "device/device") == pci)
        member = proc.partition("Slave Interface: " + dev)[2].split("Slave Interface:")[0]
        mac = re.search(r"Permanent HW addr: ([a-f0-9:]{17})", member, re.I)
        link = read(f"/etc/systemd/network/10-{dev}.link").splitlines()
        check(dev + " permanent MAC binding", mac and "PermanentMACAddress=" + mac[1] in link
              and "Name=" + dev in link)
        check(f"{dev} {speed} Mb/s full duplex", "MII Status: up" in member and
              f"Speed: {speed} Mbps" in member and "Duplex: full" in member,
              "check cable and negotiation", warn=active not in ("", dev))
    addresses = json.loads(run("ip", "-j", "-4", "address", "show") or "[]")
    ports = {d["ifname"] for d in addresses if d.get("addr_info")}
    check("LAN IPv4 on bond0 only", ports & {"bond0", "lan5g", "lan10g"} == {"bond0"})
    routes = json.loads(run("ip", "-j", "-4", "route", "show", "default") or "[]")
    check("One IPv4 default route via DHCP on bond0",
          len(routes) == 1 and routes[0].get("dev") == "bond0" and routes[0].get("protocol") == "dhcp")


def remote():
    service("tailscaled")
    status = json.loads(run("tailscale", "status", "--json") or "{}")
    check("Tailscale connected", status.get("BackendState") == "Running")
    serve = query("sudo", "-n", "tailscale", "serve", "status", "--json")
    if serve is None:
        report("WARN", "Cannot read Tailscale Serve status with sudo -n")
    else:
        routes = json.loads(serve or "{}") or {}
        tcp = routes.get("TCP") or {}
        check("Tailscale Serve TCP 11987 → localhost", tcp.get("11987", {}).get("TCPForward")
              in ("127.0.0.1:11987", "tcp://127.0.0.1:11987"))
        dns = (status.get("Self") or {}).get("DNSName", "").rstrip(".")
        host = dns + ":28443"
        handlers = (routes.get("Web") or {}).get(host, {}).get("Handlers", {})
        occupied = any((entry.get("TCP") or {}).get("28443") is not None
                       or (entry.get("Web") or {}).get(host) is not None
                       or (entry.get("AllowFunnel") or {}).get(host)
                       for entry in (routes.get("Foreground") or {}).values())
        check("Tailscale Serve HTTPS 28443 → model library (tailnet only)",
              dns in (status.get("CertDomains") or [])
              and tcp.get("28443") == {"HTTPS": True}
              and handlers == {"/": {"Proxy": "http://127.0.0.1:28443"}}
              and not (routes.get("AllowFunnel") or {}).get(host) and not occupied)
    check("CoolerControl listening on IPv4 loopback", "127.0.0.1:11987" in run("ss", "-H", "-lnt"))


def models():
    service("models-cloud-lab")
    check("Model library listening on IPv4 loopback",
          "127.0.0.1:28443" in run("ss", "-H", "-lnt", "sport = :28443"))
    body = run("curl", "--noproxy", "*", "-fsS", "--max-time", "5", "http://127.0.0.1:28443/api/models")
    data = json.loads(body or "{}")
    check("Model library inventory API", isinstance(data.get("models"), list) and bool(data.get("scanned_at")))
    if data.get("warning"):
        report("WARN", "Model library reported a warning. Check the dashboard.")


def virtualization():
    check("KVM device", Path("/dev/kvm").is_char_device())
    check("Nested AMD KVM", read("/sys/module/kvm_amd/parameters/nested") in {"1", "Y"})
    tools = ("virsh", "virt-install", "qemu-img", "cloud-localds")
    missing = [tool for tool in tools if not shutil.which(tool, path=system_env["PATH"])]
    check("Virtualization tools", not missing, "missing " + ", ".join(missing))
    check("Active libvirt group", "libvirt" in run("id", "-nG").split(),
          "use a fresh login and a new Zellij session")
    check("System libvirt access", success("virsh", "-c", "qemu:///system", "list", "--all"))
    key = home / ".ssh/id_ed25519"
    pub = key.with_suffix(".pub")
    match = False
    if key.is_file() and pub.is_file() and not key.stat().st_mode & 0o077:
        with key.open("rb") as private, pub.open("rb") as public:
            # Avoid ssh-keygen reading the adjacent .pub for both fingerprints.
            private_fp = (query("ssh-keygen", "-lf", "/dev/stdin", stdin=private) or "").split()
            public_fp = (query("ssh-keygen", "-lf", "-", stdin=public) or "").split()
            match = (len(private_fp) > 1 and len(public_fp) > 1 and private_fp[1] == public_fp[1]
                     and private.readline().rstrip(b"\n") == b"-----BEGIN OPENSSH PRIVATE KEY-----"
                     and re.fullmatch(r"[ \t]*ssh-ed25519[ \t]+.+\n?", pub.read_text()))
    check("Matching guest SSH keys", match, "check key files and private key permissions")


def gpu():
    nvcc = Path("/usr/local/cuda-13.5/bin/nvcc")
    check("CUDA Toolkit 13.5", "release 13.5," in run(str(nvcc), "--version"))
    check("nvcc resolves to CUDA 13.5", shutil.which("nvcc") and
          Path(shutil.which("nvcc")).resolve() == nvcc.resolve())
    unit = "lab-gpu-limits.service"
    state = run("systemctl", "show", unit, "-p", "LoadState", "--value")
    if state != "loaded":
        report("FAIL", unit + " — " + (state or "cannot query systemd"))
    else:
        service("lab-gpu-limits")
        commands = run("systemctl", "show", unit, "-p", "ExecStart", "--value")
        check("GPU unit matches loaded version",
              run("systemctl", "show", unit, "-p", "NeedDaemonReload", "--value") == "no")
        check("Loaded GPU service requests persistence", "nvidia-smi -pm 1 " in commands)
        for index in ("0", "1"):
            prefix = f"nvidia-smi -i {index} "
            check(f"GPU {index} configured 400 W and 180–2400 MHz",
                  all(prefix + arg + " " in commands for arg in ("-pl 400", "-lgc 180,2400")))
    out = run("nvidia-smi", "--query-gpu=index,name,persistence_mode,power.limit,temperature.gpu",
              "--format=csv,noheader,nounits")
    rows = {r[0]: r for r in csv.reader(out.splitlines(), skipinitialspace=True) if len(r) == 5}
    check("Both NVIDIA devices visible", set(rows) == {"0", "1"})
    for index in ("0", "1"):
        gpu_id = "GPU " + index
        if index not in rows:
            report("FAIL", gpu_id + " readings unavailable from nvidia-smi")
            continue
        _, name, mode, power, temp = rows[index]
        check(gpu_id + " RTX 5090", "RTX 5090" in name)
        check(gpu_id + " persistence enabled", mode == "Enabled")
        check(gpu_id + " live limit 400 W", re.fullmatch(r"400(?:\.0+)?", power), power)
        check(gpu_id + " temperature " + temp + " °C", re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", temp))


def fans():
    service("coolercontrold")
    check("it87 loaded at boot", "it87" in read("/etc/modules-load.d/it87.conf").splitlines())
    devices = {read(p / "name"): p for p in Path("/sys/class/hwmon").glob("hwmon*")}
    check("IT87952E detected", any(k.startswith("it87952") for k in devices), warn=True)
    chip = next((p for k, p in devices.items() if k.startswith("it8696")), None)
    check("IT8696E detected", chip)
    if chip:
        for i, label in ((1, "AIO"), (2, "intake"), (5, "exhaust")):
            rpm = read(chip / f"fan{i}_input")
            pwm = read(chip / f"pwm{i}")
            check(f"fan{i} {label} {rpm or '?'} RPM, PWM {pwm or '?'}/255",
                  rpm.isdecimal() and int(rpm) > 0 and pwm.isdecimal() and int(pwm) > 0,
                  "inspect fan and controller readings")


def restore():
    for path in ("/root/interfaces.before-lab-ethernet", "/root/interfaces.before-bond0"):
        check("Saved " + path, success("sudo", "-n", "test", "-s", path), warn=True)
    stage = "/var/lib/cloud-lab-cooling"
    if not success("sudo", "-n", "test", "-d", stage):
        if Path("/etc/systemd/system/lab-cooling.service").exists():
            report("FAIL", "Cooling restore service exists without its staging directory")
        else:
            report("INFO", "No first-boot restore staged (normal for existing installations)")
        return
    if success("sudo", "-n", "test", "-e", stage + "/pending"):
        report("FAIL", "First-boot restore pending — check journalctl -u lab-cooling after reboot")
        return
    for marker in ("installing", "manual", "attempted"):
        if success("sudo", "-n", "test", "-e", stage + "/" + marker):
            report("FAIL", f"Cooling setup {marker} — see Interrupted cooling setup in the bootstrap README")
            return
    if success("sudo", "-n", "test", "-f", stage + "/verified"):
        if success("sudo", "-n", "test", "-e", stage + "/restored"):
            report("FAIL", "Conflicting manual and automatic cooling recovery markers")
        else:
            report("INFO", "Manual cooling recovery acknowledged. Checking live settings.")
        return
    check("First-boot restore enabled", run("systemctl", "is-enabled", "lab-cooling") == "enabled")
    check("Restore completed and rollback archive saved",
          success("sudo", "-n", "test", "-f", stage + "/restored") and
          success("sudo", "-n", "test", "-s", stage + "/before.tar.gz"))
    # Check staged files, not user-editable live settings, against bootstrap.
    digests = {
        "coolercontrol/alerts.json": "f43c62200c7815091a6fe618461fbcb6ffd38e0f8ff7aaa9ee863ab0f5d47092",
        "coolercontrol/calibrations.json": "d74662185ba5a2595478217ab6f1a058fcdbfe71ba35b3376d6e65aa6421fe41",
        "coolercontrol/config-ui.json": "946ab0e371f958f2da5a435a6e0ac0bda50809bcebf04095fd4b4c2cb4ecee67",
        "coolercontrol/config.toml": "3ad16897418f7cf359015901486d702e099526bf43971c02a4b395b37b97ef0d",
        "coolercontrol/modes.json": "c682f696ac0c59b0f0d03f04e1eb60b29e871fad0876fa1c832fac4a520ce270",
        "coolercontrol/overrides.toml": "acaf5f824b5af0e547e4eaa43cddf98324dba63d057eb4e01105a72129e33cc4",
        "restore.sh": "f99e8bc90aadaefc2279c26a2a807cfa5e3c2d89666689cd1a933135c9c3a727",
    }
    for file, digest in digests.items():
        check("Staged " + file, run("sudo", "-n", "sha256sum", stage + "/" + file).startswith(digest + " "))


def cooling():
    def settings(name):
        data = run("sudo", "-n", "cat", "/etc/coolercontrol/" + name)
        try:
            parsed = tomllib.loads(data) if name.endswith(".toml") else json.loads(data)
            if not parsed:
                raise ValueError
            return parsed
        except ValueError:
            report("FAIL", f"Missing, unreadable or invalid CoolerControl {name}")
            return {}

    cfg = settings("config.toml")
    if not cfg:
        return
    options = cfg["settings"]
    check("Apply cooling at startup with 2 s delay", options.get("apply_on_boot") is True
          and options.get("startup_delay") == 2 and not options.get("no_init"))
    chip = "fa49f4645cba12961942172e0455e53675b4adbc2ed077a740863e40266e9803"
    channels = {"fan1": "ARCTIC Liquid Freezer III Pro 420 A-RGB", "fan2": "Intake", "fan5": "Exhaust"}
    assignments = cfg["device-settings"].get(chip, {})
    profiles = {p["uid"]: p for p in cfg["profiles"]}
    mix = profiles.get(assignments.get("fan1", {}).get("profile_uid"), {})
    check("All three IT8696E channels use the same Max mix",
          cfg["devices"].get(chip, "").startswith("it8696") and mix.get("p_type") == "Mix"
          and mix.get("mix_function_type") == "Max"
          and all(assignments.get(c, {}).get("profile_uid") == mix["uid"] for c in channels))
    functions = {f["uid"]: f["f_type"] for f in cfg["functions"]}
    members = [profiles.get(uid, {}) for uid in mix.get("member_profile_uids", [])]
    check("Three inputs with identity function", len(members) == 3 and
          all(functions.get(p.get("function_uid")) == "Identity" for p in [mix] + members))
    sources = {
        "CPU": ("c1c4f573af5adb37f4b2b21c38e7ab00131dec4e073a10af87799b5e930fee88", "temp1"),
        "Gigabyte": ("85a21d26eab0bd35669dd0bc1dc6512052143644133a26fa9f93b6f814cfc72e", "GPU Temp"),
        "ASUS": ("b6d02588487877ec3238ea90ec100fdbb64c4a4bd72a37fcaf8961bbe9f9741f", "GPU Temp"),
    }
    curve = [[0, 10], [60, 10], [70, 70], [80, 100], [100, 100]]
    for name, (uid, sensor) in sources.items():
        check(f"{name} source and curve", uid in cfg["devices"] and any(
            p.get("p_type") == "Graph" and p.get("temp_source") == {"device_uid": uid, "temp_name": sensor}
            and p.get("speed_profile") == curve for p in members))
    labels = settings("overrides.toml").get("devices", {}).get(chip, {}).get("channels", {})
    check("AIO, intake and exhaust labels", all(labels.get(k, {}).get("label") == v for k, v in channels.items()))
    calibration = {c["channel_name"]: c["calibration"] for c in settings("calibrations.json").get("calibrations", [])
                   if c["device_uid"] == chip}
    for c in channels:
        cal = calibration.get(c, {})
        check(c + " calibration supports 10% duty", cal.get("rpm_max", 0) > 0
              and cal.get("min_start_duty", 101) <= 10 and cal.get("min_sustain_duty", 101) <= 10)
    check("No active override mode", settings("modes.json").get("current_active_mode", "unknown") is None)
    check("Alert settings readable", isinstance(settings("alerts.json").get("alerts"), list))
    ui = settings("config-ui.json")
    check("Three IT8696E channels pinned in UI",
          all(chip + "_" + c in ui.get("pinnedIds", []) for c in channels), warn=True)


def main():
    if os.getuid() == 0:
        sys.exit("Run from your normal Fish login with sudo -v first.")
    print("Cloud lab | bootstrap 7c327e7e | post-reboot checks")
    sections = [packages, boot, shell, btop, network, remote, models, virtualization, gpu, fans]
    if success("sudo", "-n", "true"):
        sections.extend([restore, cooling])
    else:
        report("WARN", "Protected backup and cooling checks skipped. Run sudo -v first.")
    for section in sections:
        print(f"\n{section.__name__.upper()}")
        try:
            section()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            # Do not echo raw configuration, logs or credentials.
            report("FAIL", f"{section.__name__} incomplete ({type(exc).__name__})")
    print("\n" + "  ".join(f"{key} {counts[key]}" for key in ("PASS", "WARN", "FAIL")))
    return 1 if counts["FAIL"] else 2 if counts["WARN"] else 0


if __name__ == "__main__":
    sys.exit(main())
