"""Diagnostic client supporting DeepSeek API (incident-only, manual, and MCP modes)."""
import argparse
import asyncio
import csv
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openai import OpenAI

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = Path(os.environ.get("LAB_ROOT", BASE_DIR.parent)).resolve()
MCP_DIR = REPO_ROOT / "mcp"
SERVER_SCRIPT = MCP_DIR / "server.py"
PROMPTS_DIR = BASE_DIR / "prompts"
REPORTS_DIR = BASE_DIR / "incidents"
CSV_PATH = Path(os.environ.get("CSV_PATH", BASE_DIR / "trials_registry.csv"))
RESULTS_DIR = Path(os.environ.get("RESULTS_DIR", BASE_DIR / "results"))
DEFAULT_BASE_URL = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEFAULT_MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-flash")

sys.path.insert(0, str(MCP_DIR))
import kube_read  # noqa: E402

VARIANT_MAP = {
    "sam_opis": ("V1", "v1_wariant1_sam_opis"),
    "reczny": ("V2", "v1_wariant2_reczny"),
    "mcp": ("V3", "v1_wariant3_mcp"),
}


def load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def extract_usage(response) -> tuple[int, int, int]:
    usage = getattr(response, "usage", None)
    if not usage:
        return 0, 0, 0
    prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
    completion_tokens = getattr(usage, "completion_tokens", 0) or 0
    cached = getattr(usage, "prompt_cache_hit_tokens", None)
    if cached is None:
        details = getattr(usage, "prompt_tokens_details", None)
        cached = getattr(details, "cached_tokens", 0) if details else 0
    return int(prompt_tokens), int(cached or 0), int(completion_tokens)


def call_deepseek(client: OpenAI, model: str, messages: list[dict], tools: list[dict] | None = None):
    kwargs = {
        "model": model,
        "messages": messages,
        "extra_body": {"thinking": {"type": "enabled"}},
    }
    if tools:
        kwargs["tools"] = tools
    return client.chat.completions.create(**kwargs)


def msg_to_dict(message) -> dict:
    item = {"role": "assistant", "content": message.content or ""}
    reasoning = getattr(message, "reasoning_content", None)
    if reasoning:
        item["reasoning_content"] = reasoning
    if getattr(message, "tool_calls", None):
        item["tool_calls"] = [
            {
                "id": tc.id,
                "type": tc.type,
                "function": {"name": tc.function.name, "arguments": tc.function.arguments},
            }
            for tc in message.tool_calls
        ]
    return item


def tally_status(stats: dict[str, int], status: str) -> None:
    stats["ops_total"] += 1
    if status == "denied":
        stats["ops_denied"] += 1
    elif status == "not_found":
        stats["ops_not_found"] += 1
    elif status == "timeout":
        stats["ops_timeout"] += 1
    elif status != "ok":
        stats["ops_kubectl_error"] += 1


def update_csv(row_data: dict[str, str]) -> None:
    rows = []
    with CSV_PATH.open("r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames
        for row in reader:
            if row["trial_id"] == row_data["trial_id"]:
                row.update(row_data)
            rows.append(row)
    with CSV_PATH.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


async def run_trial(options) -> None:
    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("Set the DEEPSEEK_API_KEY environment variable first.")

    v_code, prompt_name = VARIANT_MAP[options.variant]
    trial_id = options.trial_id or f"S{options.scenario:02d}-{v_code}-R{options.repeat}"
    out_dir = RESULTS_DIR / trial_id
    out_dir.mkdir(parents=True, exist_ok=True)

    report = load_text(REPORTS_DIR / f"s{options.scenario:02d}.txt")
    prompt = load_text(PROMPTS_DIR / f"{prompt_name}.txt")
    timeout_prompt = load_text(PROMPTS_DIR / "v1_komunikat_po_limicie.txt")

    namespaces = [f"thesis-lab-{options.scenario}"]
    if options.scenario in {4, 5, 8}:
        namespaces.append(f"thesis-lab-{options.scenario}-peer")

    client = OpenAI(api_key=api_key, base_url=DEFAULT_BASE_URL)
    messages: list[dict] = [{"role": "user", "content": f"{report}\n\n{prompt}"}]
    events: list[dict] = []
    stats = {"ops_total": 0, "ops_denied": 0, "ops_not_found": 0, "ops_kubectl_error": 0, "ops_timeout": 0}
    tok_in = tok_cached = tok_out = 0
    end_reason = "model_answer"
    final_answer = ""

    t_start = time.monotonic()
    deadline = t_start + options.time_limit
    collect_time_s = 0.0
    answer_start = t_start

    if options.variant == "sam_opis":
        answer_start = time.monotonic()
        resp = call_deepseek(client, options.model, messages)
        ti, tc, to = extract_usage(resp)
        tok_in += ti
        tok_cached += tc
        tok_out += to
        msg = msg_to_dict(resp.choices[0].message)
        messages.append(msg)
        final_answer = msg["content"]

    elif options.variant == "reczny":
        history_path = out_dir / "operator_history.jsonl"
        print("\n[2-terminal mode] In Terminal 2 run: ./experiments/operator_shell.py")
        while True:
            resp = call_deepseek(client, options.model, messages)
            ti, tc, to = extract_usage(resp)
            tok_in += ti
            tok_cached += tc
            tok_out += to
            msg = msg_to_dict(resp.choices[0].message)
            messages.append(msg)
            content = msg["content"]

            if "ODPOWIEDŹ KOŃCOWA" in content.upper():
                final_answer = content
                break

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                end_reason = "timeout"
                collect_time_s = time.monotonic() - t_start
                answer_start = time.monotonic()
                messages.append({"role": "user", "content": timeout_prompt})
                resp = call_deepseek(client, options.model, messages)
                ti, tc, to = extract_usage(resp)
                tok_in += ti
                tok_cached += tc
                tok_out += to
                msg = msg_to_dict(resp.choices[0].message)
                messages.append(msg)
                final_answer = msg["content"]
                break

            print(f"\n==================== MODEL ({remaining:.0f} s remaining) ====================\n{content}\n" + "=" * 68)
            print("Paste output from Terminal 2. Finish with a line containing 'END' (or type '/timeout'):")
            pasted_lines = []
            while True:
                line = input()
                if line.strip() == "END":
                    if pasted_lines:
                        break
                    continue
                if line.strip() == "/timeout" and not pasted_lines:
                    pasted_lines = ["/timeout"]
                    break
                pasted_lines.append(line)

            if pasted_lines == ["/timeout"] or time.monotonic() >= deadline:
                end_reason = "timeout"
                collect_time_s = time.monotonic() - t_start
                answer_start = time.monotonic()
                messages.append({"role": "user", "content": timeout_prompt})
                resp = call_deepseek(client, options.model, messages)
                ti, tc, to = extract_usage(resp)
                tok_in += ti
                tok_cached += tc
                tok_out += to
                msg = msg_to_dict(resp.choices[0].message)
                messages.append(msg)
                final_answer = msg["content"]
                break

            user_reply = "\n".join(pasted_lines)
            messages.append({"role": "user", "content": user_reply})
            collect_time_s = time.monotonic() - t_start
            answer_start = time.monotonic()

        if history_path.is_file():
            for line in history_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                tally_status(stats, rec.get("status", "execution_error"))
                events.append(rec)

    elif options.variant == "mcp":
        if not options.kubeconfig:
            raise SystemExit("For the mcp variant, provide --kubeconfig.")
        server_params = StdioServerParameters(
            command=sys.executable,
            args=[str(SERVER_SCRIPT), "--kubeconfig", str(options.kubeconfig.resolve()), "--scenario", str(options.scenario)],
        )
        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                mcp_tools = (await session.list_tools()).tools
                openai_tools = [
                    {
                        "type": "function",
                        "function": {
                            "name": t.name,
                            "description": t.description or "",
                            "parameters": t.inputSchema,
                        },
                    }
                    for t in mcp_tools
                ]
                while True:
                    resp = call_deepseek(client, options.model, messages, tools=openai_tools)
                    ti, tc, to = extract_usage(resp)
                    tok_in += ti
                    tok_cached += tc
                    tok_out += to
                    msg = msg_to_dict(resp.choices[0].message)
                    messages.append(msg)

                    tool_calls = msg.get("tool_calls") or []
                    if not tool_calls:
                        final_answer = msg["content"]
                        break

                    if time.monotonic() >= deadline:
                        end_reason = "timeout"
                        for tc_item in tool_calls:
                            messages.append({
                                "role": "tool",
                                "tool_call_id": tc_item["id"],
                                "content": json.dumps({"status": "timeout", "stderr": "Data collection time limit exceeded."}),
                            })
                        collect_time_s = time.monotonic() - t_start
                        answer_start = time.monotonic()
                        messages.append({"role": "user", "content": timeout_prompt})
                        resp = call_deepseek(client, options.model, messages, tools=None)
                        ti, tc, to = extract_usage(resp)
                        tok_in += ti
                        tok_cached += tc
                        tok_out += to
                        msg = msg_to_dict(resp.choices[0].message)
                        messages.append(msg)
                        final_answer = msg["content"]
                        break

                    for tc_item in tool_calls:
                        fn_args = json.loads(tc_item["function"]["arguments"] or "{}")
                        mcp_res = await session.call_tool(tc_item["function"]["name"], fn_args)
                        data = mcp_res.structuredContent or {"status": "execution_error", "stderr": str(mcp_res.content)}
                        tally_status(stats, data.get("status", "execution_error"))
                        events.append({"t_rel_s": round(time.monotonic() - t_start, 2), "args": fn_args, "result": data})
                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc_item["id"],
                            "content": json.dumps(data, ensure_ascii=False),
                        })
                    collect_time_s = time.monotonic() - t_start
                    answer_start = time.monotonic()

    t_end = time.monotonic()
    total_time_s = round(t_end - t_start, 2)
    answer_time_s = round(t_end - answer_start, 2)
    collect_time_s = round(collect_time_s, 2)

    transcript_path = out_dir / "transcript.json"
    answer_path = out_dir / "answer.md"
    transcript_path.write_text(
        json.dumps(
            {
                "trial_id": trial_id,
                "scenario": options.scenario,
                "variant": options.variant,
                "repeat": options.repeat,
                "model": options.model,
                "thinking": "enabled",
                "time_limit_s": options.time_limit,
                "collect_time_s": collect_time_s,
                "answer_time_s": answer_time_s,
                "total_time_s": total_time_s,
                "end_reason": end_reason,
                "stats": stats,
                "tokens": {"input": tok_in, "cached_input": tok_cached, "output": tok_out},
                "events": events,
                "messages": messages,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    answer_path.write_text(final_answer + "\n", encoding="utf-8")

    if not options.no_csv:
        update_csv(
            {
                "trial_id": trial_id,
                "date": dt.date.today().isoformat(),
                "client": "diagnostic_client.py",
                "model": options.model,
                "reasoning_effort": "thinking=enabled",
                "collect_time_s": str(collect_time_s),
                "answer_time_s": str(answer_time_s),
                "total_time_s": str(total_time_s),
                "ops_total": str(stats["ops_total"]),
                "ops_denied": str(stats["ops_denied"]),
                "ops_not_found": str(stats["ops_not_found"]),
                "ops_kubectl_error": str(stats["ops_kubectl_error"]),
                "ops_timeout": str(stats["ops_timeout"]),
                "tokens_input": str(tok_in),
                "tokens_cached_input": str(tok_cached),
                "tokens_output": str(tok_out),
                "end_reason": end_reason,
                "transcript_path": str(transcript_path.relative_to(BASE_DIR.parent)),
            }
        )

    print(f"\n=== FINISHED {trial_id} ===")
    print(f"Time: collect={collect_time_s}s, answer={answer_time_s}s, total={total_time_s}s | ops={stats['ops_total']} | tokens in={tok_in} (cache={tok_cached}), out={tok_out}")
    print(f"Saved: {answer_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", required=True, type=int, choices=range(1, 9))
    parser.add_argument("--variant", required=True, choices=list(VARIANT_MAP))
    parser.add_argument("--repeat", type=int, default=1, choices=range(1, 4))
    parser.add_argument("--kubeconfig", type=Path, help="Read-only kubeconfig for manual and MCP variants")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--time-limit", type=int, default=300, help="Data collection time limit in seconds (default: 300)")
    parser.add_argument("--trial-id", help="Custom trial identifier (e.g. PILOT-S01-V2)")
    parser.add_argument("--no-csv", action="store_true", help="Do not update trials_registry.csv (useful for pilot runs)")
    options = parser.parse_args()
    asyncio.run(run_trial(options))


if __name__ == "__main__":
    main()
