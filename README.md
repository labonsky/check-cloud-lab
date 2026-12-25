# check-cloud-lab

Read-only checks for [bootstrap-cloud-lab](https://github.com/labonsky/bootstrap-cloud-lab/blob/b31fdc5f93f4c11f829d279bc3247022fcf7f31b5baa16251498b62c921f75cd/bootstrap.sh) and its pinned installers.

- After reboot, open a fresh Fish login on `labonsky-lab` and run from this checkout.
- Keep the script under your regular account so it checks your own shell, PATH and configuration.
- `sudo -v` allows protected reads of backup metadata, CoolerControl settings and Tailscale Serve status. Without it, unavailable checks produce warnings.

```fish
sudo -v
and ./check-cloud-lab.py
```

- **0** — all checks passed. **1** — at least one failure. **2** — warnings or skipped checks only.
- Checks Debian packages, APT sources, Fish, CLI tools, Fastfetch, USB boot flags, kernel, DKMS, both NICs, bonding, routing and Tailscale.
- Checks virtualization packages and tools, nested AMD KVM, active `libvirt` membership, system libvirt access and guest SSH key files. Use a fresh Zellij session after group changes.
- Leave free RAM and subnet checks to `bash host/lab.sh check` in [cloud-lab](https://github.com/labonsky/cloud-lab) before VM creation.
- Checks that `btop` resolves to `/usr/local/bin/btop`, reports 1.4.8 with GPU support and uses the lab’s Tctl and embedded GPU settings. Open btop to verify both GPU rows visually.
- Checks GPU services, persistence, both live power limits, CUDA, clock requests, fan RPM, PWM, profile mappings, curves, calibrations and first-boot recovery.
- Clock checks verify the loaded service commands. The checker does not measure under load, trigger failover, change settings or restart services.
- Existing installations can skip first-boot cooling restore. A missing staging directory is normal in that case.
