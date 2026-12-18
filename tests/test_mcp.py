#!/usr/bin/env python3
"""The speak tool's server: it speaks when asked, never asks to be called after every reply, and adds nothing to a session."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import support  # noqa: E402
from voice_companion import mcp_server  # noqa: E402

# What these tests reach other than by an import, for scripts/dev/run_tests.py --changed: the `vc` command.
REACHES = ["voice_companion/cli.py"]

CLI = os.path.join(ROOT, "voice_companion", "cli.py")


def request(identifier, method, **params):
    return {"jsonrpc": "2.0", "id": identifier, "method": method, "params": params}


class ProtocolTest(unittest.TestCase):
    def test_handshake_and_tool_list(self):
        answer = mcp_server.handle(request(0, "initialize", protocolVersion="2025-03-26", capabilities={},
                                           clientInfo={"name": "t", "version": "1"}))["result"]
        self.assertEqual(answer["protocolVersion"], "2025-03-26")
        self.assertIn("tools", answer["capabilities"])
        # Instructions given here would go into the system prompt of every session that has the server,
        # and the plugin declares it in every session: in Read mode the agent is told nothing.
        self.assertNotIn("instructions", answer)
        self.assertIn("only when the user or Voice Companion asks you to", mcp_server.TOOLS[0]["description"])
        # The standing order to speak after every reply went with the Chat tab: where a hook
        # reads the replies too, an agent that obeyed it made every reply heard twice.
        tools_text = json.dumps(mcp_server.TOOLS)
        self.assertNotIn("each reply", tools_text)
        self.assertNotIn("every reply", tools_text)
        newer = mcp_server.handle(request(1, "initialize", protocolVersion="2099-01-01"))["result"]
        self.assertEqual(newer["protocolVersion"], mcp_server.PROTOCOLS[-1])
        tools = mcp_server.handle(request(2, "tools/list"))["result"]["tools"]
        self.assertEqual([tool["name"] for tool in tools], ["speak", "stop_speaking", "unlock"])
        self.assertEqual(tools[0]["inputSchema"]["required"], ["text"])
        self.assertEqual(mcp_server.handle(request(3, "ping"))["result"], {})

    def test_notifications_get_no_answer_and_unknown_methods_an_error(self):
        self.assertIsNone(mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(mcp_server.handle(request(4, "resources/list"))["error"]["code"], -32601)
        self.assertEqual(mcp_server.handle(request(5, "tools/call", name="nosuch"))["error"]["code"], -32602)
        self.assertEqual(mcp_server.handle([])["error"]["code"], -32600)

    def test_speak_needs_text(self):
        result = mcp_server.handle(request(6, "tools/call", name="speak", arguments={"text": "  "}))["result"]
        self.assertTrue(result["isError"])

    def test_a_spoken_version_reads_as_a_final_reply(self):
        # Brief's spoken version goes into the list of final replies, where Previous and Next reach it.
        # A stand-in takes the reading: nothing is said.
        calls = []

        def read_aloud(text, now=False, kind="prompt", by="reader"):
            calls.append((text, now, kind, by))
            return True, "Reading %d characters with Voice." % len(text)

        with mock.patch.object(mcp_server.say, "read_aloud", side_effect=read_aloud):
            result = mcp_server.handle(request(7, "tools/call", name="speak",
                                               arguments={"text": "The tests pass. Shall I push?"}))["result"]
        self.assertFalse(result["isError"], result)
        # An agent called the tool: the state names the reading by its session, not as a selection.
        self.assertEqual(calls, [("The tests pass. Shall I push?", False, "final", "agent")])

    def test_a_spoken_version_that_was_taken_closes_the_exchange(self):
        # Brief asks the agent to write nothing after the call: a result that tells what was read (how many
        # characters, which voice) drew a comment on screen in every trial run. A failure still says why.
        for answer in ((True, "Reading 29 characters with Voice."),
                       (True, "Kept in the list, where Previous reaches it: a microphone is in use.")):
            with mock.patch.object(mcp_server.say, "read_aloud", return_value=answer):
                result = mcp_server.call_tool("speak", {"text": "The tests pass. Shall I push?"})
            self.assertEqual(result, {"content": [{"type": "text", "text": mcp_server.DONE}], "isError": False})
        self.assertEqual(mcp_server.DONE, "Done: Voice Companion has the text. Nothing more is needed for it.")
        # A statement, not an order: an order in a tool's result can read as an injection, and a reading the user
        # asked for in the middle of other work must not end the turn.
        for order in ("end your turn", "do not", "write nothing", "stop"):
            self.assertNotIn(order, mcp_server.DONE.lower())
        self.assertNotIn("characters", mcp_server.DONE)
        with mock.patch.object(mcp_server.say, "read_aloud", return_value=(False, "Voice Companion is off.")):
            result = mcp_server.call_tool("speak", {"text": "Hello."})
        self.assertEqual((result["isError"], result["content"][0]["text"]), (True, "Voice Companion is off."))


class UnlockTest(unittest.TestCase):
    """The unlock tool only answers: the front end that holds the agent's tools acts on the call before it runs."""

    def test_it_takes_go_or_drop_and_says_what_comes_next(self):
        self.assertEqual(mcp_server.call_tool("unlock", {"answer": "go"}),
                         {"content": [{"type": "text", "text": "Done: the request goes ahead."}], "isError": False})
        self.assertEqual(mcp_server.call_tool("unlock", {"answer": "drop"}),
                         {"content": [{"type": "text", "text": "Done: the request is dropped."}], "isError": False})
        for wrong in ({"answer": "yes"}, {"answer": "GO"}, {}, {"answer": 1}, None):
            result = mcp_server.call_tool("unlock", wrong)
            self.assertEqual((result["isError"], result["content"][0]["text"]),
                             (True, 'Give the answer as "go" or "drop".'), wrong)

    def test_it_is_called_only_when_asked_and_names_no_host_and_no_rule_of_a_front_end(self):
        tool = [tool for tool in mcp_server.TOOLS if tool["name"] == "unlock"][0]
        self.assertIn("only when Voice Companion asks you to", tool["description"])
        self.assertEqual(tool["inputSchema"]["required"], ["answer"])
        self.assertEqual(tool["inputSchema"]["properties"]["answer"]["enum"], ["go", "drop"])
        told = json.dumps(tool)
        for name in ("Claude", "PreToolUse", "hook", "mcp__", "Confirm", "restate", "yes"):
            self.assertNotIn(name, told, name)
        # Statements, as the speak tool's answer is: no order that could read as an injection.
        for said in mcp_server.UNLOCKED.values():
            for order in ("you must", "do not", "now call", "end your turn"):
                self.assertNotIn(order, said.lower())

    def test_it_changes_nothing_and_starts_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "home")
            env = dict(os.environ, VC_HOME=home, VC_MEDIA="0")
            done = subprocess.run([sys.executable, CLI, "mcp"], text=True, capture_output=True, env=env, timeout=30,
                                  input=json.dumps(request(1, "tools/call", name="unlock",
                                                           arguments={"answer": "go"})) + "\n")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(json.loads(done.stdout)["result"]["content"][0]["text"], "Done: the request goes ahead.")
            self.assertFalse(os.path.exists(home))  # no home, no controller, no state


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        support.write_executable(os.path.join(self.dir, "say-stub"), support.STUB_SAY)
        support.write_config(self.dir)
        self.env = support.env_for(self.dir)

    def tearDown(self):
        support.stop_controllers(self.dir)
        self.tmp.cleanup()

    def talk(self, *messages):
        lines = "".join((message if isinstance(message, str) else json.dumps(message)) + "\n" for message in messages)
        done = subprocess.run([sys.executable, CLI, "mcp"], input=lines, text=True, capture_output=True,
                              env=self.env, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [json.loads(row) for row in done.stdout.splitlines()]

    def test_the_tool_speaks_and_stops(self):
        answers = self.talk(
            request(0, "initialize", protocolVersion="2025-06-18"),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            "this is not json",
            request(1, "tools/call", name="speak", arguments={"text": "The report is ready. Open `docs/report.md`."}),
        )
        self.assertEqual([answer.get("id") for answer in answers], [0, None, 1])
        self.assertEqual(answers[1]["error"]["code"], -32700)
        spoken = answers[2]["result"]
        self.assertFalse(spoken["isError"], spoken)
        self.assertEqual(spoken["content"][0]["text"], mcp_server.DONE)
        log = support.wait_for(os.path.join(self.dir, "say.log"), "The report is ready.")
        self.assertIn("Open this.", support.wait_for(os.path.join(self.dir, "say.log"), "Open this."))
        self.assertNotIn("docs/report.md", log)
        stopped = self.talk(request(2, "tools/call", name="stop_speaking", arguments={}))[0]["result"]
        self.assertFalse(stopped["isError"])

    def test_speak_reports_when_the_voice_is_off(self):
        open(os.path.join(self.dir, "home", "disabled"), "w").close()
        result = self.talk(request(1, "tools/call", name="speak", arguments={"text": "Hello."}))[0]["result"]
        self.assertTrue(result["isError"])
        self.assertIn("is off", result["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()

if sys.platform == "win32":  # skipped on Windows, for the reason given
    import unittest as _win_unittest
    _win_skip = _win_unittest.skip("needs a POSIX shell (the voice stand-ins are /bin/sh scripts) and POSIX signals")
    for _win_name, _win_value in list(globals().items()):
        if (isinstance(_win_value, type) and issubclass(_win_value, _win_unittest.TestCase)
                and _win_value is not _win_unittest.TestCase):
            globals()[_win_name] = _win_skip(_win_value)
