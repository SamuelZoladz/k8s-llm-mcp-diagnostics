import argparse
import json
import logging
from pathlib import Path
from typing import Any

from kube_read import read_kubernetes


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--kubeconfig", required=True, type=Path)
    parser.add_argument("--scenario", required=True, type=int, choices=range(1, 9))
    parser.add_argument("--manual", nargs=argparse.REMAINDER, metavar="ARG")
    options = parser.parse_args()
    if not options.kubeconfig.is_file():
        parser.error("Provide an existing diagnostic kubeconfig file.")

    logging.basicConfig(level=logging.INFO)
    namespace = f"thesis-lab-{options.scenario}"
    namespaces = [namespace]
    if options.scenario in {4, 5, 8}:
        namespaces.append(f"{namespace}-peer")

    def read(args):
        return read_kubernetes(args, options.kubeconfig, namespaces, options.scenario == 7)

    if options.manual is not None:
        print(json.dumps(read(options.manual), ensure_ascii=False, indent=2))
        return

    from mcp.server.fastmcp import FastMCP
    from mcp.types import ToolAnnotations

    server = FastMCP("Kubernetes Lab")

    @server.tool(
        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False),
        structured_output=True,
    )
    def kubernetes_read(args: list[str]) -> dict[str, Any]:
        """Execute an approved read-only kubectl query. Pass separate tokens without 'kubectl'.

        Example: ["get", "pods", "-n", "thesis-lab-1", "-o", "wide"]
        get RESOURCE [NAME] -n NAMESPACE [-o yaml|wide] [--show-labels]
        describe RESOURCE NAME -n NAMESPACE
        logs POD -n NAMESPACE [--previous] [--tail=N]

        Allowed resources: all, pods, services, endpoints, configmaps, events,
        resourcequotas, persistentvolumeclaims, deployments, replicasets,
        statefulsets, endpointslices, networkpolicies (comma-separated allowed for get).
        In scenario 7, named get nodes and get persistentvolumes [-o yaml] are also allowed.
        """
        return read(args)

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
