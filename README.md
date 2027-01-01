# check-cloud-lab

Read-only checks for [bootstrap-cloud-lab](https://github.com/labonsky/bootstrap-cloud-lab/blob/c2f3ee10c67b5644c2a610d8a06a85f89231f9a54ee92ff6b657ae0248af2379/bootstrap.sh) and its pinned installers.

- After reboot, open a fresh Fish login on `labonsky-lab` and run from this checkout.
- Keep the script under your regular account so it checks your own shell, PATH and configuration.
- `sudo -v` allows protected reads of backup metadata, CoolerControl settings and Tailscale Serve status. Without it, unavailable checks produce warnings.

```fish
sudo -v
and ./check-cloud-lab.py
```

- **0** — all checks passed. **1** — at least one failure. **2** — warnings or skipped checks only.
- Checks Debian packages, APT sources, Fish, CLI tools, Fastfetch, USB boot flags, kernel, DKMS, both NICs, bonding, routing and Tailscale.
- The managed bond must match the installer’s stanza, including option indentation. Check for extra options, comments inside the block and duplicate declarations under `interfaces.d`.
- Checks the [model library](https://github.com/labonsky/models-cloud-lab) service, local inventory API and tailnet-only HTTPS route on port `28443`. Tailnet HTTPS must be enabled. Extra handlers, foreground conflicts and Funnel on that route fail the check. No loaded model or download is required. The dashboard scans LAB and Warm only. Warm can be unavailable while the local inventory check passes. The check never requests a Cold scan.
- Checks virtualization packages and tools, nested AMD KVM, active `libvirt` membership, system libvirt access and matching guest SSH key fingerprints. Use a fresh Zellij session after group changes.
- Leave free RAM and subnet checks to `bash host/lab.sh check` in [cloud-lab](https://github.com/labonsky/cloud-lab) before VM creation.
- Checks that `btop` resolves to `/usr/local/bin/btop`, reports 1.4.8 with GPU support and uses the lab’s Tctl and embedded GPU settings. Open btop to verify both GPU rows visually.
- Checks GPU services, persistence, both live power limits, CUDA, clock requests, fan RPM, PWM, profile mappings, curves, calibrations and first-boot recovery.
- Clock checks verify the loaded service commands. The checker does not measure under load, trigger failover, change settings or restart services.
- For `installing`, `manual` or `attempted`, follow [interrupted cooling setup](https://github.com/labonsky/bootstrap-cloud-lab#interrupted-cooling-setup). After an interrupted restoration, preserve the backup and inspect manually before acknowledging recovery. Manual acknowledgement leaves live cooling checks enabled. A pending restore or conflicting markers still fail.
- Existing installations can skip first-boot cooling restore. A missing staging directory is normal in that case.
