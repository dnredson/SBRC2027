"""Guards for the continuum-v2 physical arm (Python >= 3.6, stdlib only).

1. No artificial delay:  any configuration key that injects delay, loss, shaping or emulated RTT
   must be absent or zero (recursive scan, not a fixed field list), and no shaping qdisc
   (netem/tbf/htb/...) may be installed on the controller or a service host.
2. Worker identity:     each service site produces a receipt bound to a common session nonce with
   hashed boot_id and machine-id, CPU/board model and the hash of the service code.  The live worker
   must report the same boot/machine hashes in its `info` reply, so the process answering the port is
   on the kernel that produced the receipt.  Two receipts may not share boot_id or machine-id, and no
   service site may share the controller's.
3. Functional equivalence: every site returns identical agri_ts outputs for fixed reference inputs.
4. Separation of roles:  service sites, decision site and controller are declared separately
   (see roles.py); a service site on the controller host is refused in the physical arm.

A distinct boot/machine identity does not prove a distinct physical machine (two VMs on one host
pass); provider/instance evidence is recorded separately for the cloud site.
"""
import hashlib
import json
import os
import platform
import re
import subprocess

INJECTION_KEY = re.compile(r"(^|_)(delay|emulated|netem|loss|jitter|shap|throttl|latency_inject|extra_rtt|"
                           r"wan_rtt|sleep)(_|$)", re.I)
# keys that legitimately contain a matching word but carry measurements, not injections
MEASURED_KEYS = {"rtt_ms", "measured_rtt_ms", "rtt_p50_ms", "rtt_p95_ms", "decision_latency_budget_ms"}
SHAPING_QDISC = ("netem", "tbf", "htb", "hfsc", "cake", "red", "sfb", "choke", "cbq", "ingress", "clsact")
REFERENCE_INPUTS = (("low", 90521), ("low", 90522), ("medium", 90521), ("medium", 90522))


class GuardError(ValueError):
    pass


def check(ok, why):
    if not ok:
        raise GuardError(why)


def _h(text):
    return hashlib.sha256(text.encode()).hexdigest()


def scan_injection(obj, path="$"):
    """Return the list of injected-delay settings with a non-zero value anywhere in obj."""
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = "%s.%s" % (path, k)
            if isinstance(k, str) and INJECTION_KEY.search(k) and k not in MEASURED_KEYS:
                if isinstance(v, (dict, list)):
                    found.extend(scan_injection(v, p))
                    if v:
                        found.append(p)
                elif v not in (None, 0, 0.0, False, "", "none", "0"):
                    found.append(p)
            else:
                found.extend(scan_injection(v, p))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found.extend(scan_injection(v, "%s[%d]" % (path, i)))
    elif isinstance(obj, str) and re.search(r"--(extra-delay-ms|decision-delay|probe-delay-ms|loss)\s+(?!0(\.0*)?\b)",
                                            obj):
        found.append(path)
    return found


def no_injection(*configs):
    bad = []
    for c in configs:
        bad.extend(scan_injection(c))
    check(not bad, "artificial delay/loss settings present: %s" % ", ".join(bad))


def shaping_qdiscs(tc_output):
    """Parse `tc qdisc show` and return the lines that install a shaping discipline."""
    bad = []
    for line in tc_output.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "qdisc" and parts[1] in SHAPING_QDISC:
            bad.append(line.strip())
    return bad


def local_tc():
    # non-interactive SSH shells often lack /usr/sbin in PATH (seen on the Pi 4, 22/12/2026)
    for exe in ("tc", "/usr/sbin/tc", "/sbin/tc"):
        try:
            return subprocess.check_output([exe, "qdisc", "show"], universal_newlines=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            continue
    return None


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip("\x00\n ")
    except OSError:
        return None


def host_identity():
    """Hashed identity of this kernel/installation.  No raw identifiers leave the host."""
    model = _read("/proc/device-tree/model")
    if not model:
        for line in (_read("/proc/cpuinfo") or "").splitlines():
            if line.startswith("model name"):
                model = line.split(":", 1)[1].strip()
                break
    boot = _read("/proc/sys/kernel/random/boot_id") or ""
    machine = _read("/etc/machine-id") or _read("/var/lib/dbus/machine-id") or ""
    return dict(boot_sha=_h("boot:" + boot) if boot else None, machine_sha=_h("machine:" + machine) if machine else None,
                model=model, arch=platform.machine(), cpus=os.cpu_count(), kernel=platform.release(),
                python=platform.python_version())


def reference_outputs():
    from freshbind.testbed import apps
    out = {}
    for demand, seed in REFERENCE_INPUTS:
        task, params = apps.DEMANDS[demand]
        out["%s-%d" % (demand, seed)] = apps.run_task(task, dict(params, seed=seed))
    return out


def apps_sha():
    from freshbind.testbed import apps
    src = apps.__file__[:-1] if apps.__file__.endswith(".pyc") else apps.__file__
    with open(src, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def receipt(nonce, role):
    check(len(nonce) >= 16, "use a fresh common session nonce (>= 16 chars)")
    ident = host_identity()
    tc = local_tc()
    return dict(nonce=nonce, role=role, identity=ident,
                session_tag=_h(nonce + (ident["boot_sha"] or "")), apps_sha256=apps_sha(),
                outputs=reference_outputs(), tc_shaping=None if tc is None else shaping_qdiscs(tc),
                tc_available=tc is not None)


def validate_receipts(receipts, service_sites, controller="controller"):
    """receipts: {site_name: receipt}.  Raises GuardError on any identity or equivalence failure."""
    check(controller in receipts, "missing controller receipt")
    check(set(receipts) == set(service_sites) | {controller}, "missing or extra receipts: %s" % sorted(receipts))
    ref = receipts[controller]
    boots, machines = {}, {}
    for name, rec in sorted(receipts.items()):
        check(rec["nonce"] == ref["nonce"], "%s: nonce from another session" % name)
        check(rec["apps_sha256"] == ref["apps_sha256"], "%s: service code differs" % name)
        check(rec["outputs"] == ref["outputs"], "%s: functional outputs differ" % name)
        check(rec.get("tc_available") is True, "%s: tc qdisc state not verified" % name)
        check(not rec.get("tc_shaping"), "%s: shaping qdisc installed: %s" % (name, rec.get("tc_shaping")))
        ident = rec["identity"]
        check(ident.get("boot_sha") and ident.get("machine_sha"), "%s: incomplete identity" % name)
        check(ident["boot_sha"] not in boots, "%s shares a kernel with %s" % (name, boots.get(ident["boot_sha"])))
        check(ident["machine_sha"] not in machines,
              "%s shares an installation with %s" % (name, machines.get(ident["machine_sha"])))
        boots[ident["boot_sha"]] = name
        machines[ident["machine_sha"]] = name
    return True


def check_live_identity(info_reply, rec, site):
    """`info` reply of the running worker must match its session receipt."""
    ident = (info_reply or {}).get("identity") or {}
    check(ident.get("boot_sha") == rec["identity"]["boot_sha"]
          and ident.get("machine_sha") == rec["identity"]["machine_sha"],
          "%s: live worker is not on the host that produced the receipt" % site)
    check(info_reply.get("apps_sha256") in (None, rec["apps_sha256"]), "%s: live worker runs other service code" % site)


def check_expected_model(rec, pattern, site):
    model = (rec["identity"].get("model") or "")
    check(re.search(pattern, model, re.I) is not None, "%s: hardware model %r does not match %r" % (site, model, pattern))


def dumps(obj):
    return json.dumps(obj, sort_keys=True)
