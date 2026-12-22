"""Shared command policy for MCP and the manual operator."""
import logging
import os
import re
import selectors
import subprocess
import time

RESOURCES = {
    "pods": "pods",
    "pod": "pods",
    "po": "pods",
    "services": "services",
    "service": "services",
    "svc": "services",
    "endpoints": "endpoints",
    "endpoint": "endpoints",
    "ep": "endpoints",
    "configmaps": "configmaps",
    "configmap": "configmaps",
    "cm": "configmaps",
    "events": "events",
    "event": "events",
    "ev": "events",
    "resourcequotas": "resourcequotas",
    "resourcequota": "resourcequotas",
    "quota": "resourcequotas",
    "persistentvolumeclaims": "persistentvolumeclaims",
    "persistentvolumeclaim": "persistentvolumeclaims",
    "pvc": "persistentvolumeclaims",
    "deployments": "deployments.apps",
    "deployment": "deployments.apps",
    "deploy": "deployments.apps",
    "deployments.apps": "deployments.apps",
    "replicasets": "replicasets.apps",
    "replicaset": "replicasets.apps",
    "rs": "replicasets.apps",
    "replicasets.apps": "replicasets.apps",
    "statefulsets": "statefulsets.apps",
    "statefulset": "statefulsets.apps",
    "sts": "statefulsets.apps",
    "statefulsets.apps": "statefulsets.apps",
    "endpointslices": "endpointslices.discovery.k8s.io",
    "endpointslice": "endpointslices.discovery.k8s.io",
    "endpointslices.discovery.k8s.io": "endpointslices.discovery.k8s.io",
    "networkpolicies": "networkpolicies.networking.k8s.io",
    "networkpolicy": "networkpolicies.networking.k8s.io",
    "netpol": "networkpolicies.networking.k8s.io",
    "networkpolicies.networking.k8s.io": "networkpolicies.networking.k8s.io",
}
CLUSTER_RESOURCES = {
    "nodes": "nodes",
    "node": "nodes",
    "no": "nodes",
    "persistentvolumes": "persistentvolumes",
    "persistentvolume": "persistentvolumes",
    "pv": "persistentvolumes",
}
NAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
TIME_LIMIT = 10
STREAM_LIMIT = 24_000


def valid_name(value):
    return bool(NAME.fullmatch(value))


ALL_RESOURCES = "pods,services,deployments.apps,replicasets.apps,statefulsets.apps"


def command(args, namespaces, allow_volume_diagnostics=False):
    """Rebuild an approved kubectl command from its parsed fields."""
    if not args or len(args) > 10 or any(len(arg) > 260 for arg in args):
        raise ValueError("Provide up to 10 short kubectl arguments.")

    positional = []
    namespace = None
    output_fmt = None
    previous = False
    show_labels = False
    tail_lines = 100
    index = 0
    while index < len(args):
        token = args[index]
        if token in {"-n", "--namespace"}:
            if namespace is not None or index + 1 >= len(args):
                raise ValueError("Specify -n/--namespace with a value at most once.")
            namespace = args[index + 1]
            index += 2
        elif token.startswith("--namespace="):
            if namespace is not None:
                raise ValueError("Specify -n/--namespace at most once.")
            namespace = token.split("=", 1)[1]
            index += 1
        elif token in {"-o", "--output"}:
            if output_fmt is not None or index + 1 >= len(args):
                raise ValueError("Specify -o/--output with a value at most once.")
            output_fmt = args[index + 1]
            index += 2
        elif token.startswith(("-o=", "--output=")):
            if output_fmt is not None:
                raise ValueError("Specify -o/--output at most once.")
            output_fmt = token.split("=", 1)[1]
            index += 1
        elif token in {"--previous", "-p"}:
            if previous:
                raise ValueError("Flag --previous/-p may appear at most once.")
            previous = True
            index += 1
        elif token == "--timestamps":
            index += 1
        elif token == "--show-labels":
            show_labels = True
            index += 1
        elif token == "--tail":
            if index + 1 >= len(args) or not args[index + 1].isdigit():
                raise ValueError("Flag --tail requires a positive line count.")
            tail_lines = max(1, min(200, int(args[index + 1])))
            index += 2
        elif token.startswith("--tail="):
            val = token.split("=", 1)[1]
            if not val.isdigit():
                raise ValueError("Flag --tail requires a positive line count.")
            tail_lines = max(1, min(200, int(val)))
            index += 1
        elif token.startswith("-"):
            raise ValueError("Disallowed kubectl flag.")
        else:
            positional.append(token)
            index += 1

    if len(positional) < 2:
        raise ValueError("Allowed verbs: get, describe, logs.")
    verb = positional[0]
    if verb == "logs":
        if len(positional) != 2 or output_fmt is not None or show_labels or not valid_name(positional[1]) or namespace not in namespaces:
            raise ValueError("Usage: logs POD -n NAMESPACE [--previous] [--tail=N]")
        return ["-n", namespace, "logs", positional[1], "--timestamps", f"--tail={tail_lines}", *(["--previous"] if previous else [])]

    if verb not in {"get", "describe"} or previous or len(positional) not in (2, 3):
        raise ValueError("Allowed verbs: get, describe, logs.")
    raw_resource = positional[1].lower()
    name = positional[2] if len(positional) == 3 else None
    if name is not None and not valid_name(name):
        raise ValueError("Invalid resource name.")

    if raw_resource in CLUSTER_RESOURCES:
        if (
            not allow_volume_diagnostics
            or not name
            or verb != "get"
            or namespace is not None
            or output_fmt not in (None, "yaml")
        ):
            raise ValueError("Named get on nodes/persistentvolumes is only allowed in scenario 7.")
        return ["get", CLUSTER_RESOURCES[raw_resource], name, *(["-o", output_fmt] if output_fmt else []), *(["--show-labels"] if show_labels else [])]

    if namespace not in namespaces:
        raise ValueError("Specify an allowed resource and an explicit -n NAMESPACE.")

    if verb == "describe":
        if raw_resource not in RESOURCES or not name or output_fmt is not None or show_labels:
            raise ValueError("For describe, pass a single allowed resource and name without -o.")
        return ["-n", namespace, "describe", RESOURCES[raw_resource], name]

    if raw_resource == "all":
        if name is not None:
            raise ValueError("Do not pass a resource name with get all.")
        resolved_resource = ALL_RESOURCES
    elif "," in raw_resource:
        if name is not None:
            raise ValueError("Do not pass a resource name with a comma-separated resource list.")
        parts = [p.strip() for p in raw_resource.split(",") if p.strip()]
        if not parts or any(p not in RESOURCES for p in parts):
            raise ValueError("All resources in a comma-separated list must be allowed.")
        resolved_resource = ",".join(dict.fromkeys(RESOURCES[p] for p in parts))
    elif raw_resource in RESOURCES:
        resolved_resource = RESOURCES[raw_resource]
    else:
        raise ValueError("Specify an allowed resource and an explicit -n NAMESPACE.")

    if output_fmt not in (None, "yaml", "wide"):
        raise ValueError("Allowed output formats: -o yaml and -o wide (get only).")
    return [
        "-n", namespace, "get", resolved_resource,
        *([name] if name else []),
        *(["-o", output_fmt] if output_fmt else []),
        *(["--show-labels"] if show_labels else []),
    ]


def bounded_run(argv):
    """Read both streams concurrently, keeping a bounded prefix of each."""
    data = {"stdout": bytearray(), "stderr": bytearray()}
    truncated = {"stdout": False, "stderr": False}
    deadline = time.monotonic() + TIME_LIMIT
    timed_out = False
    with subprocess.Popen(
        argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, "KUBECTL_KUBERC": "false"},
    ) as process:
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ, "stdout")
            selector.register(process.stderr, selectors.EVENT_READ, "stderr")
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    timed_out = True
                    break
                for key, _ in selector.select(remaining):
                    chunk = key.fileobj.read1(8192)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    stream = key.data
                    room = STREAM_LIMIT - len(data[stream])
                    data[stream].extend(chunk[:room])
                    truncated[stream] |= len(chunk) > room
        if not timed_out:
            try:
                process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                timed_out = True
        if timed_out:
            process.kill()
            process.wait()
    streams = {name: buffer.decode("utf-8", errors="replace") for name, buffer in data.items()}
    if timed_out:
        status = "timeout"
    elif process.returncode == 0:
        status = "ok"
    elif streams["stderr"].startswith("Error from server (Forbidden):"):
        status = "forbidden"
    elif streams["stderr"].startswith("Error from server (NotFound)"):
        status = "not_found"
    else:
        status = "kubectl_error"
    return {
        "status": status,
        "exit_code": None if timed_out else process.returncode,
        **streams,
        "truncated": truncated,
    }


def read_kubernetes(args, kubeconfig, namespaces, allow_volume_diagnostics=False):
    try:
        approved = command(args, namespaces, allow_volume_diagnostics)
    except ValueError as error:
        logging.warning("Operation denied: %s", error)
        return {"status": "denied", "exit_code": None, "stdout": "", "stderr": str(error)}
    try:
        kubectl_bin = os.environ.get("KUBECTL_BIN", "kubectl")
        result = bounded_run([kubectl_bin, "--kubeconfig", str(kubeconfig), *approved])
        logging.info("Read %s: %s", args[0], result["status"])
        return result
    except OSError as error:
        logging.error("Failed to run kubectl: %s", type(error).__name__)
        return {"status": "execution_error", "exit_code": None, "stdout": "", "stderr": "Failed to execute kubectl."}
