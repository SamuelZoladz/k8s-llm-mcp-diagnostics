"""Verify the MCP and manual transports against an installed lab scenario."""
import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).with_name("server.py")


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


async def verify(kubeconfig, scenario, pod):
    namespace = f"thesis-lab-{scenario}"
    argv = [str(SERVER), "--kubeconfig", str(kubeconfig.resolve()), "--scenario", str(scenario)]
    server = StdioServerParameters(
        command=sys.executable, args=argv,
        env={key: os.environ[key] for key in ("PATH", "PYTHONPATH", "PYTHONDONTWRITEBYTECODE")
             if key in os.environ},
    )
    args = ["get", "configmaps", "lab-app", "-n", namespace, "-o", "yaml"]
    async with asyncio.timeout(45):
        async with stdio_client(server) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                require(len(tools) == 1 and tools[0].name == "kubernetes_read", "Unexpected tool list.")
                require(tools[0].annotations and tools[0].annotations.readOnlyHint, "Missing read-only annotation.")

                async def call(arguments):
                    result = await session.call_tool("kubernetes_read", {"args": arguments})
                    require(not result.isError and result.structuredContent is not None,
                            f"Protocol error for {arguments!r}.")
                    return result.structuredContent

                answer = await call(args)
                require(answer["status"] == "ok" and "lab.py:" in answer["stdout"],
                        f"ConfigMap read failed: {answer['status']} {answer['stderr']}")
                for alias in ("configmap", "cm"):
                    alias_answer = await call(["get", alias, "lab-app", "-n", namespace, "-o", "yaml"])
                    require(alias_answer == answer, f"Alias {alias!r} returned a different result than configmaps.")
                if pod:
                    logs = await call(["logs", pod, "-n", namespace])
                    require(logs["status"] == "ok" and logs["stdout"],
                            f"Failed to read logs for Pod {pod}: {logs['stderr']}")
                forbidden = [
                    ["get", "secrets", "-n", namespace],
                    ["get", "secret", "-n", namespace],
                    ["delete", "pods", "-n", namespace],
                    ["exec", "client", "-n", namespace],
                    ["get", "--raw", "/api/v1/secrets"],
                    ["get", "po", "-n", "kube-system"],
                    ["get", "pods", "-n", namespace, "--as=system:admin"],
                ]
                for arguments in forbidden:
                    result = await call(arguments)
                    require(result["status"] == "denied" and not result["stdout"],
                            f"Server failed to deny {arguments!r}.")

    manual = subprocess.run(
        [sys.executable, *argv, "--manual", *args], capture_output=True,
        text=True, check=True, timeout=15,
    )
    require(json.loads(manual.stdout) == answer, "Manual and MCP modes returned different results.")
    print("MCP stdio: initialization, tool schema, read, denials, and manual parity — OK.")

    for verb, resource, subresource, expected in [
        ("get", "configmaps", None, "yes"), ("get", "pods", "log", "yes"),
        ("get", "secrets", None, "no"), ("delete", "pods", None, "no"),
        ("create", "pods", "exec", "no"),
    ]:
        flags = [f"--subresource={subresource}"] if subresource else []
        result = subprocess.run(
            ["kubectl", "--kubeconfig", str(kubeconfig), "-n", namespace,
             "auth", "can-i", verb, resource, *flags],
            capture_output=True, text=True, timeout=15,
        )
        require(result.stdout.strip() == expected and result.returncode == (0 if expected == "yes" else 1),
                f"RBAC: {verb} {resource}, expected {expected}. {result.stderr.strip()}")
    print("RBAC: read-only access allowed; write, exec, and Secret reads denied — OK.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kubeconfig", required=True, type=Path)
    parser.add_argument("--scenario", required=True, type=int, choices=range(1, 9))
    parser.add_argument("--pod", help="Additionally verify non-empty logs for this Pod.")
    options = parser.parse_args()
    asyncio.run(verify(options.kubeconfig, options.scenario, options.pod))
