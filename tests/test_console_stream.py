"""Stream translation: claude's stream-json output becomes console entries (text, status) plus the session id
and the outcome. Line shapes follow real `claude -p --output-format stream-json --verbose` logs."""
import json
import unittest

try:
    from opsctl import console_stream
except ImportError:  # red: the module does not exist yet
    console_stream = None

SID = "c9f37e7b-755f-4329-b1d1-eb1b1eb1bbaa"


def line(d):
    return json.dumps(d) + "\n"


def assistant(*content):
    return line({"type": "assistant", "message": {"role": "assistant", "content": list(content)}, "session_id": SID})


def tool_result(tid, content, is_error=False):
    return line({"type": "user", "message": {"role": "user", "content": [
        {"tool_use_id": tid, "type": "tool_result", "content": content, "is_error": is_error}]}, "session_id": SID})


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(console_stream, "opsctl.console_stream is missing")
        self.t = console_stream.Translator()


class TestContext(Case):
    def test_context_is_the_last_main_assistant_usage_not_the_result_or_a_subagent(self):
        u = lambda n: {"input_tokens": 3, "cache_read_input_tokens": n, "cache_creation_input_tokens": 7}
        self.t.feed(line({"type": "assistant", "message": {"content": [], "usage": u(1000)}}))
        self.t.feed(line({"type": "assistant", "message": {"content": [], "usage": u(2000)}}))
        self.t.feed(line({"type": "assistant", "parent_tool_use_id": "t1", "message": {"content": [], "usage": u(9)}}))
        self.t.feed(line({"type": "assistant", "message": {"content": []}}))
        self.t.feed(line({"type": "result", "result": "ok", "usage": u(99999)}))
        self.assertEqual(self.t.context, 2010)


class TestText(Case):
    def test_AC_2_1_assistant_text_is_a_text_entry(self):
        self.t.feed(assistant({"type": "thinking", "thinking": "", "signature": "x"},
                              {"type": "text", "text": "Job 12 is stuck; restarting its Builder."}))
        self.assertEqual(self.t.take(), [{"kind": "text", "body": {"text": "Job 12 is stuck; restarting its Builder."}}])
        self.assertEqual(self.t.take(), [])

    def test_AC_2_1_long_text_is_split_into_bodies_under_16kb(self):
        text = "".join("line %05d ünïcode\n" % i for i in range(3000))  # about 60 KB
        self.t.feed(assistant({"type": "text", "text": text}))
        out = self.t.take()
        self.assertGreater(len(out), 1)
        self.assertTrue(all(e["kind"] == "text" for e in out))
        for e in out:
            self.assertLess(len(json.dumps(e["body"]).encode("utf-8")), 16 * 1024)
        self.assertEqual("".join(e["body"]["text"] for e in out), text)


class TestTools(Case):
    def test_AC_2_2_a_tool_call_emits_no_entry_and_the_status_names_only_the_tool(self):
        self.t.feed(assistant({"type": "tool_use", "id": "toolu_1", "name": "Bash",
                               "input": {"command": "systemctl --user restart opsctl-listen", "description": "x"}}))
        self.assertEqual(self.t.take(), [])
        self.assertEqual(self.t.status, "Bash")
        self.t.feed(tool_result("toolu_1", [{"type": "text", "text": "restarted"}]))
        self.assertEqual(self.t.take(), [])
        self.assertIsNone(self.t.status)

    def test_AC_2_2_a_failed_or_huge_tool_call_emits_no_entry(self):
        self.t.feed(assistant({"type": "tool_use", "id": "toolu_2", "name": "Write",
                               "input": {"file_path": "/home/agent/notes.md", "content": "x" * 50000}}))
        self.t.feed(tool_result("toolu_2", "y" * 50000))
        self.t.feed(assistant({"type": "tool_use", "id": "toolu_3", "name": "Read", "input": {"file_path": "/x"}}))
        self.t.feed(tool_result("toolu_3", "file not found", is_error=True))
        self.assertEqual(self.t.take(), [])


class TestSessionAndOutcome(Case):
    def test_AC_2_3_init_gives_session_and_result_gives_outcome(self):
        self.t.feed(line({"type": "system", "subtype": "init", "cwd": "/home/agent", "session_id": SID}))
        self.assertEqual(self.t.session_id, SID)
        self.assertIsNone(self.t.outcome)
        self.t.feed(line({"type": "result", "subtype": "success", "is_error": False, "result": "done", "session_id": SID}))
        self.assertEqual(self.t.outcome, "done")

    def test_AC_2_3_error_result(self):
        self.t.feed(line({"type": "result", "subtype": "error_max_turns", "is_error": True, "result": "",
                          "session_id": "other"}))
        self.assertEqual(self.t.outcome, "error")
        self.assertEqual(self.t.session_id, "other")


class TestFraming(Case):
    def test_AC_2_4_partial_line_waits_for_its_newline(self):
        raw = assistant({"type": "text", "text": "hello"})
        self.t.feed(raw[:20])
        self.assertEqual(self.t.take(), [])
        self.t.feed(raw[20:])
        self.assertEqual(self.t.take(), [{"kind": "text", "body": {"text": "hello"}}])

    def test_AC_2_4_junk_lines_are_ignored(self):
        self.t.feed("not json\n[1,2]\n\n" + line({"type": "rate_limit_event", "rate_limit_info": {}}))
        self.t.feed(assistant({"type": "text", "text": "ok"}))
        self.assertEqual(self.t.take(), [{"kind": "text", "body": {"text": "ok"}}])


class TestClose(Case):
    def test_AC_2_5_unpaired_tool_emits_nothing_on_close(self):
        self.t.feed(assistant({"type": "tool_use", "id": "toolu_9", "name": "Bash", "input": {"command": "sleep 99"}}))
        self.t.close()
        self.assertEqual(self.t.take(), [])


class TestSpoken(Case):
    """v3.89: a last `Spoken:` line becomes body.spoken, cleaned for speech."""

    def body(self, text):
        self.t.feed(assistant({"type": "text", "text": text}))
        return [e["body"] for e in self.t.take()]

    def test_a_trailing_spoken_line_is_lifted(self):
        self.assertEqual(self.body("Approved job x.\n\nSpoken: I approved the job."),
                         [{"text": "Approved job x.", "spoken": "I approved the job."}])

    def test_b_no_spoken_line_no_key(self):
        self.assertEqual(self.body("Approved job x.\nSpoken in the middle: no."), [{"text": "Approved job x.\nSpoken in the middle: no."}])
        self.assertEqual(self.body("Spoken: not last.\nMore text."), [{"text": "Spoken: not last.\nMore text."}])

    def test_c_long_reply_spoken_on_last_chunk_only(self):
        text = "x" * 9000
        out = self.body(text + "\nSpoken: All done.")
        self.assertGreater(len(out), 2)
        self.assertEqual("".join(b["text"] for b in out), text)
        self.assertEqual([b.get("spoken") for b in out], [None] * (len(out) - 1) + ["All done."])

    def test_d_markdown_and_links_cleaned_and_capped(self):
        out = self.body("Done.\nSpoken: **Two** jobs `x` are   _done_, see [the PR](https://x/1) # > now.")
        self.assertEqual(out[0]["spoken"], "Two jobs x are done, see the PR now.")
        long = " ".join(["word"] * 100)
        sp = self.body("Done.\nSpoken: " + long)[0]["spoken"]
        self.assertLessEqual(len(sp), 300)
        self.assertTrue(long.startswith(sp))
        self.assertTrue(sp.endswith("word"))

    def test_e_a_block_of_only_the_spoken_line(self):
        self.assertEqual(self.body("Spoken: I restarted the Builder.\n"),
                         [{"text": "I restarted the Builder.", "spoken": "I restarted the Builder."}])

    def test_blank_spoken_stays_text(self):
        self.assertEqual(self.body("Done.\nSpoken: ** **"), [{"text": "Done.\nSpoken: ** **"}])


if __name__ == "__main__":
    unittest.main()
