"""Create a short-lived kubeconfig scoped to one laboratory scenario."""
import argparse
import base64
import json
import os
import subprocess
from pathlib import Path

from kube_read import valid_name

ACCOUNT = "thesis-diagnostics"
RULES = [
    {"apiGroups": [""], "resources": ["pods", "services", "endpoints", "configmaps", "events",
                                    "resourcequotas", "persistentvolumeclaims"], "verbs": ["get", "list"]},
    {"apiGroups": [""], "resources": ["pods/log"], "verbs": ["get"]},
    {"apiGroups": ["apps"], "resources": ["deployments", "replicasets", "statefulsets"],
     "verbs": ["get", "list"]},
    {"apiGroups": ["discovery.k8s.io"], "resources": ["endpointslices"], "verbs": ["get", "list"]},
    {"apiGroups": ["networking.k8s.io"], "resources": ["networkpolicies"], "verbs": ["get", "list"]},
    {"apiGroups": ["events.k8s.io"], "resources": ["events"], "verbs": ["get", "list"]},
]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Operator kubectl context for the test cluster")
    parser.add_argument("--scenario", required=True, type=int, choices=range(1, 9))
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--nodes", nargs=2, metavar=("NODE_A", "NODE_B"))
    options = parser.parse_args()
    if options.scenario == 7:
        if not options.nodes or len(set(options.nodes)) != 2 or not all(map(valid_name, options.nodes)):
            parser.error("For scenario 7, pass two distinct Node names via --nodes.")
    elif options.nodes:
        parser.error("--nodes is only valid for scenario 7.")
    if options.output.exists() or options.output.is_symlink():
        parser.error("Output file already exists. Provide a new path.")

    kubectl_bin = os.environ.get("KUBECTL_BIN", "kubectl")

    def kubectl(*args, input_data=None):
        return subprocess.run(
            [kubectl_bin, f"--context={options.context}", *args],
            input=input_data, text=True, stdout=subprocess.PIPE, check=True,
        ).stdout

    namespace = f"thesis-lab-{options.scenario}"
    namespaces = [namespace]
    if options.scenario in {4, 5, 8}:
        namespaces.append(f"{namespace}-peer")
    primary = json.loads(kubectl("get", "namespace", namespace, "-o", "json"))
    if primary["metadata"].get("labels", {}).get("thesis-lab.example/owned") != "true":
        parser.error("Target namespace is not owned by the laboratory.")
    for peer in namespaces[1:]:
        kubectl("get", "namespace", peer)

    cluster = json.loads(kubectl("config", "view", "--minify", "--flatten", "--raw", "-o", "json"))
    cluster = cluster["clusters"][0]["cluster"]
    ca = cluster.get("certificate-authority-data")
    if not cluster["server"].startswith("https://") or cluster.get("insecure-skip-tls-verify") or not ca:
        parser.error("Cluster configuration must use HTTPS with a valid CA certificate.")
    base64.b64decode(ca, validate=True)

    def apply(obj):
        kubectl("apply", "--server-side", "--field-manager=thesis-diagnostics", "-f", "-",
                input_data=json.dumps(obj))

    apply({"apiVersion": "v1", "kind": "ServiceAccount",
           "metadata": {"name": ACCOUNT, "namespace": namespace}, "automountServiceAccountToken": False})
    subject = {"kind": "ServiceAccount", "name": ACCOUNT, "namespace": namespace}
    group = "rbac.authorization.k8s.io"

    def rbac(kind, metadata, **body):
        apply({"apiVersion": f"{group}/v1", "kind": kind, "metadata": metadata, **body})

    for target in namespaces:
        metadata = {"name": ACCOUNT, "namespace": target}
        rbac("Role", metadata, rules=RULES)
        rbac("RoleBinding", metadata, subjects=[subject],
             roleRef={"apiGroup": group, "kind": "Role", "name": ACCOUNT})

    if options.scenario == 7:
        name = f"{namespace}-diagnostics"
        metadata = {"name": name, "ownerReferences": [{
            "apiVersion": "v1", "kind": "Namespace", "name": namespace,
            "uid": primary["metadata"]["uid"],
        }]}
        rbac("ClusterRole", metadata, rules=[
            {"apiGroups": [""], "resources": ["nodes"], "resourceNames": options.nodes, "verbs": ["get"]},
            {"apiGroups": [""], "resources": ["persistentvolumes"], "resourceNames": [f"{namespace}-data"],
             "verbs": ["get"]},
        ])
        rbac("ClusterRoleBinding", metadata, subjects=[subject],
             roleRef={"apiGroup": group, "kind": "ClusterRole", "name": name})

    token = kubectl("-n", namespace, "create", "token", ACCOUNT, "--duration=1h").strip()
    config = {
        "apiVersion": "v1", "kind": "Config", "current-context": "lab",
        "clusters": [{"name": "lab", "cluster": {
            **{key: cluster[key] for key in ("server", "tls-server-name", "proxy-url") if key in cluster},
            "certificate-authority-data": ca,
        }}],
        "users": [{"name": ACCOUNT, "user": {"token": token}}],
        "contexts": [{"name": "lab", "context": {"cluster": "lab", "user": ACCOUNT, "namespace": namespace}}],
    }
    descriptor = os.open(options.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        json.dump(config, stream)
        stream.write("\n")
    print(f"Saved kubeconfig: {options.output}")


if __name__ == "__main__":
    main()
