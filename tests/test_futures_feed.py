import json
import subprocess
import unittest

FUTURES = r"""
import('./functions/futures.js').then(async m => {
  const end = Number(process.argv[1]);
  const t = Array.from({ length: 2000 }, (_, i) => end - (1999 - i) * 300);
  const asked = [];
  globalThis.fetch = async u => { asked.push(String(u)); return new Response(JSON.stringify({ chart: { result: [{ timestamp: t, indicators: { quote: [{ open: t.map(() => 7300), high: t.map(() => 7310), low: t.map(() => 7290), close: t.map(() => 7305), volume: t.map(() => 1) }] } }] } })); };
  const r = await m.onRequestGet({ env: {} });
  const d = await r.json();
  console.log(JSON.stringify({ status: r.status, asked, first: d.bars[0].t, last: d.bars[d.bars.length - 1].t }));
});
"""

AI = r"""
import('./functions/ai.js').then(async m => {
  globalThis.fetch = async () => new Response(process.argv[1], { status: 403 });
  const env = { XAI_API_KEY: 'k', MUSIC_KV: { get: async () => null, put: async () => {} } };
  const r = await m.onRequestPost({ env, request: new Request('https://x/ai', { method: 'POST', body: '{"messages":[]}' }) });
  console.log(JSON.stringify({ status: r.status, error: (await r.json()).error }));
});
"""


def node(script, arg):
    r = subprocess.run(["node", "--input-type=module", "-e", script, arg], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().split("\n")[-1])


class FuturesFeed(unittest.TestCase):
    def test_more_than_seven_days_are_requested(self):
        r = node(FUTURES, "1700000000")
        self.assertEqual(r["status"], 200)
        self.assertIn("range=10d", r["asked"][0])

    def test_with_the_market_closed_the_last_thirty_hours_traded_are_shown(self):
        r = node(FUTURES, "1700000000")
        self.assertEqual(r["last"], 1700000000)
        self.assertLessEqual(r["last"] - r["first"], 30 * 3600)
        self.assertGreater(r["last"] - r["first"], 29 * 3600)

    def test_the_stored_history_asks_for_a_month(self):
        with open("fetch_and_analyze.py", encoding="utf-8") as f:
            self.assertIn('period="60d" if not have else "1mo", interval="5m"', f.read())


class AiErrors(unittest.TestCase):
    def test_the_reason_given_by_the_provider_reaches_the_page(self):
        self.assertEqual(node(AI, '{"code":"x","error":"Team has no credits"}'), {"status": 403, "error": "Team has no credits"})
        self.assertEqual(node(AI, '{"error":{"message":"Key is blocked"}}'), {"status": 403, "error": "Key is blocked"})
        self.assertEqual(node(AI, '{}'), {"status": 403, "error": "xAI API returned 403"})


if __name__ == "__main__":
    unittest.main()
