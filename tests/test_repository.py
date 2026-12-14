"""
Repository tests. Standard library only:

    python3 -m unittest discover -s tests -v

They keep the indicator, the packet docs, the examples, the agent prompt and the
receiver in sync, so a change in one place cannot silently break another.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PINE = ROOT / "candle-signal-indicator.pine"
PACKET = ROOT / "examples" / "sample_packet.json"
SIGNAL = ROOT / "examples" / "sample_signal.json"
SIGNAL_SCHEMA = ROOT / "agent" / "signal.schema.json"
PACKET_DOC = ROOT / "docs" / "PACKET_SCHEMA.md"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


receiver = load_module("webhook_receiver", ROOT / "examples" / "webhook_receiver.py")
agent = load_module("signal_agent", ROOT / "examples" / "signal_agent.py")


def keys_of(obj, out=None):
    """Every key used anywhere in a JSON value."""
    out = set() if out is None else out
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            keys_of(v, out)
    elif isinstance(obj, list):
        for v in obj:
            keys_of(v, out)
    return out


def validate(value, schema, path="$"):
    """Tiny JSON-schema checker for the keywords the signal schema uses."""
    types = schema.get("type")
    if types is not None:
        types = [types] if isinstance(types, str) else types
        py = {
            "object": dict, "array": list, "string": str, "integer": int,
            "number": (int, float), "boolean": bool, "null": type(None),
        }
        ok = any(isinstance(value, py[t]) and not (t in ("integer", "number") and isinstance(value, bool)) for t in types)
        if not ok:
            raise AssertionError(f"{path}: {value!r} is not {types}")
    if "enum" in schema and value not in schema["enum"]:
        raise AssertionError(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, dict):
        for req in schema.get("required", []):
            if req not in value:
                raise AssertionError(f"{path}: missing {req}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            extra = set(value) - set(props)
            if extra:
                raise AssertionError(f"{path}: unexpected {sorted(extra)}")
        for k, v in value.items():
            if k in props:
                validate(v, props[k], f"{path}.{k}")
    if isinstance(value, list) and "items" in schema:
        for i, v in enumerate(value):
            validate(v, schema["items"], f"{path}[{i}]")


class TestPineScript(unittest.TestCase):
    src = PINE.read_text(encoding="utf-8")

    def test_version_and_single_declaration(self):
        self.assertEqual(len(re.findall(r"^//@version=6$", self.src, re.M)), 1)
        self.assertLess(self.src.index("//@version=6"), self.src.index("indicator("))
        self.assertEqual(len(re.findall(r"^indicator\(", self.src, re.M)), 1)

    def test_indentation_is_spaces_in_steps_of_four(self):
        for n, line in enumerate(self.src.splitlines(), 1):
            self.assertNotIn("\t", line, f"tab on line {n}")
            if line.strip() and not line.lstrip().startswith("//"):
                indent = len(line) - len(line.lstrip(" "))
                self.assertEqual(indent % 4, 0, f"line {n} indented {indent} spaces")

    def test_brackets_balance(self):
        code = re.sub(r"//.*", "", self.src)
        code = re.sub(r'"(?:\\.|[^"\\])*"' + r"|'(?:\\.|[^'\\])*'", "", code)
        for a, b in ("()", "[]", "{}"):
            self.assertEqual(code.count(a), code.count(b), f"unbalanced {a}{b}")

    def test_schema_name(self):
        self.assertIn('\'{"schema":"candle-signal/v1"\'', self.src)

    def test_every_sample_key_is_emitted_by_the_indicator(self):
        packet = json.loads(PACKET.read_text())
        missing = [k for k in sorted(keys_of(packet)) if f'"{k}"' not in self.src and f'\\"{k}\\"' not in self.src]
        self.assertEqual(missing, [], "keys in sample_packet.json that the indicator never writes")

    def test_no_repaint_guards(self):
        self.assertIn("lookahead = barmerge.lookahead_on", self.src)
        self.assertIn("high[1], lookahead", self.src)
        self.assertIn("bool longSig   = longCond and not shortCond and barstate.isconfirmed", self.src)
        self.assertIn("alert(packet, alert.freq_once_per_bar_close)", self.src)


class TestSamplePacket(unittest.TestCase):
    packet = json.loads(PACKET.read_text())

    def test_header(self):
        self.assertEqual(self.packet["schema"], "candle-signal/v1")
        self.assertTrue(self.packet["state_code"].startswith("CSIG|"))

    def test_fits_in_one_alert(self):
        compact = json.dumps(self.packet, separators=(",", ":"), ensure_ascii=False)
        self.assertLess(len(compact), 4096)

    def test_scores_are_the_sum_of_their_factors(self):
        s = self.packet["scores"]
        self.assertEqual(sum(s["long_factors"].values()), s["long"])
        self.assertEqual(sum(s["short_factors"].values()), s["short"])
        for side in ("long_factors", "short_factors"):
            self.assertEqual(sorted(s[side]), ["htf", "momentum", "strength", "trend", "volume"])
            for v in s[side].values():
                self.assertTrue(0 <= v <= 20)

    def test_recent_candles(self):
        rc = self.packet["recent_candles"]
        self.assertEqual([c["bars_ago"] for c in rc], list(range(len(rc) - 1, -1, -1)))
        self.assertEqual(rc[-1]["c"], self.packet["candle"]["close"])
        self.assertEqual(rc[-1]["pattern"], self.packet["candle"]["pattern"])

    def test_risk_map(self):
        t = self.packet["trade"]
        risk = t["entry"] - t["stop"]
        self.assertAlmostEqual(risk, 1.5 * self.packet["volatility"]["atr"], places=1)
        self.assertAlmostEqual(t["target_1"], t["entry"] + 1.5 * risk, places=1)
        self.assertAlmostEqual(t["target_2"], t["entry"] + 3.0 * risk, places=1)

    def test_every_top_level_field_is_documented(self):
        doc = PACKET_DOC.read_text()
        for k in self.packet:
            self.assertIn(f"`{k}`", doc, f"{k} is not documented in PACKET_SCHEMA.md")


class TestSignal(unittest.TestCase):
    def test_sample_signal_matches_schema(self):
        validate(json.loads(SIGNAL.read_text()), json.loads(SIGNAL_SCHEMA.read_text()))

    def test_schema_is_strict_mode_ready(self):
        schema = json.loads(SIGNAL_SCHEMA.read_text())
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(sorted(schema["required"]), sorted(schema["properties"]))

    def test_position_size_follows_the_prompt_rule(self):
        s = json.loads(SIGNAL.read_text())
        risk = abs(s["entry"] - s["stop"])
        self.assertLessEqual(s["position_size_units"] * risk, 10000 * 0.01 + 1e-9)
        self.assertAlmostEqual(s["risk_amount"], s["position_size_units"] * risk, places=1)


class TestSignalAgent(unittest.TestCase):
    def test_prompt_block_loads(self):
        text = agent.load_instructions()
        self.assertIn("<role>", text)
        self.assertIn("candle-signal/v1", text)
        self.assertIn("<hard_rules>", text)

    def test_request_body(self):
        packet = json.loads(PACKET.read_text())
        body = agent.build_request(packet, "gpt-4.1", "high")
        self.assertEqual(body["model"], "gpt-4.1")
        self.assertEqual(body["reasoning"], {"effort": "high"})
        fmt = body["text"]["format"]
        self.assertEqual(fmt["type"], "json_schema")
        self.assertTrue(fmt["strict"])
        self.assertNotIn("$schema", fmt["schema"])
        self.assertIn('"schema":"candle-signal/v1"', body["input"])
        self.assertNotIn("reasoning", agent.build_request(packet, "gpt-4.1"))

    def test_extract_text(self):
        reply = {"output": [
            {"type": "reasoning", "summary": []},
            {"type": "message", "content": [{"type": "output_text", "text": '{"decision":"WAIT"}'}]},
        ]}
        self.assertEqual(json.loads(agent.extract_text(reply))["decision"], "WAIT")
        with self.assertRaises(RuntimeError):
            agent.extract_text({"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]})


class TestReceiver(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        receiver.Handler.out_dir = Path(cls.tmp.name)
        receiver.Handler.token = "secret"
        receiver.Handler.quiet = True
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), receiver.Handler)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def post(self, body: bytes, token="secret"):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/webhook?token={token}", data=body,
            headers={"Content-Type": "application/json"}, method="POST",
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=5) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_saves_a_valid_packet(self):
        self.assertEqual(self.post(PACKET.read_bytes()), 200)
        out = Path(self.tmp.name)
        latest = json.loads((out / "latest.json").read_text())
        self.assertEqual(latest["state_code"], "CSIG|BTCUSDT.P|60|TREND_UP|L86|S0|LONG:ACTIVE")
        self.assertTrue((out / "latest" / "BINANCE_BTCUSDT.P_60.json").exists())
        self.assertGreaterEqual(len((out / "history.jsonl").read_text().splitlines()), 1)

    def test_rejects_a_bad_token(self):
        self.assertEqual(self.post(PACKET.read_bytes(), token="wrong"), 401)

    def test_rejects_another_schema(self):
        self.assertEqual(self.post(b'{"schema":"something-else/v1"}'), 400)
        self.assertEqual(self.post(b"not json"), 400)


if __name__ == "__main__":
    unittest.main()
# Checks the indicator, the samples, and the docs still agree.
