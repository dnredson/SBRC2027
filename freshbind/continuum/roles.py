"""Continuum-v2 inventory: explicit separation of service, decision, monitoring and transport.

Inventory v2 (addresses and SSH aliases stay in a git-ignored local file):
{
 "schema": "continuum-v2",
 "controller": {"name": "controller", "role": "controller+loadgen", "host": "...", "hardware": "x86_64 desktop"},
 "service_sites": [
   {"name": "mist", "tier": "mist", "hardware_pattern": "Raspberry Pi 4", "ssh": "...", "host": "...",
    "port": 7100, "slots": 1, "transport": "wifi"},
   {"name": "fog",  "tier": "fog",  "hardware_pattern": "Jetson Nano", "power_mode": "5W", ...,
    "transport": "ethernet"},
   {"name": "cloud", "tier": "cloud", "provider": "...", "instance_type": "...", "region": "...",
    "transport": "wan", "evidence": "provider API instance id hash"}          # future
 ],
 "deciders": [
   {"name": "ctl-cpu", "kind": "heuristic", "site": "controller"},
   {"name": "llm-local", "kind": "ollama", "site": "controller-gpu", "accelerator": "R9700",
    "model": "qwen3.6:35b", "url_env": "FRESHBIND_OLLAMA_URL"},
   {"name": "llm-remote", "kind": "openai|anthropic", "site": "public-api", "model": "...",
    "key_env": "...", "enabled": false}
 ],
 "monitoring": {"interval_s": 5, "agents_on": ["mist", "fog", "cloud"], "store": "controller"},
 "transport": {"physical": true, "emulation": null}
}
"""
from freshbind.continuum.guards import GuardError, check, no_injection

TIERS = ("mist", "fog", "cloud")
DECIDER_KINDS = ("heuristic", "ollama", "openai", "anthropic", "mock")


def validate_inventory(inv, physical=True):
    check(inv.get("schema") == "continuum-v2", "inventory schema must be continuum-v2")
    ctl = inv.get("controller") or {}
    check(ctl.get("host"), "controller host required")
    sites = inv.get("service_sites") or []
    check(len(sites) >= 2, "at least two service sites")
    names = [s["name"] for s in sites]
    check(len(set(names)) == len(names), "duplicate service site names")
    check("cloud-luffyub" not in names, "historical name cloud-luffyub is retired: the desktop is not a cloud")
    for s in sites:
        check(s.get("tier") in TIERS, "%s: tier must be one of %s" % (s["name"], TIERS))
        check(s.get("hardware_pattern"), "%s: declare the expected hardware" % s["name"])
        check(s.get("transport") in ("wifi", "ethernet", "wan"), "%s: declare the transport" % s["name"])
        if physical:
            host = str(s.get("host", "")).strip().lower()
            check(host and host != str(ctl["host"]).strip().lower() and host not in ("localhost", "::1")
                  and not host.startswith("127."), "%s: service site on the controller host" % s["name"])
            check(s.get("ssh"), "%s: explicit SSH target required (no local fallback)" % s["name"])
        if s["tier"] == "cloud":
            for k in ("provider", "instance_type", "region"):
                check(s.get(k), "cloud site must document %s" % k)
            check(s.get("transport") == "wan", "cloud site must be reached over a real WAN path")
    decs = inv.get("deciders") or []
    check(decs, "declare at least one decider")
    for d in decs:
        check(d.get("kind") in DECIDER_KINDS, "%s: unknown decider kind" % d.get("name"))
        check(d.get("site"), "%s: declare where the decision runs" % d.get("name"))
        if d["kind"] in ("openai", "anthropic"):
            check("key" not in d and "api_key" not in d, "%s: credentials never go in the inventory" % d["name"])
    tr = inv.get("transport") or {}
    if physical:
        check(tr.get("physical") is True and not tr.get("emulation"), "physical arm forbids transport emulation")
        no_injection(inv)
    return dict(service=names, deciders=[d["name"] for d in decs])


def to_legacy_nodes(inv):
    """Inventory for freshbind.testbed.campaign (node list), without any emulated delay field."""
    out = dict(controller_host=inv["controller"]["host"], python=inv.get("python", "python3"),
               ports=inv.get("ports", {}), nodes=[])
    for s in inv["service_sites"]:
        n = {k: s[k] for k in ("name", "ssh", "host", "port", "python", "repo", "slots", "ncpu", "rtt_ms",
                               "us_per_point", "speed") if k in s}
        out["nodes"].append(n)
    for d in inv.get("deciders", []):
        if d["kind"] == "ollama" and d.get("url"):
            out["ollama_url"] = d["url"]
    return out


__all__ = ["validate_inventory", "to_legacy_nodes", "GuardError"]
