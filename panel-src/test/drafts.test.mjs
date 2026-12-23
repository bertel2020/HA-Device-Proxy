import assert from "node:assert/strict";
import { test } from "node:test";
import { stillPending, takeSaved } from "../src/drafts.js";

test("what was typed while a save was on its way stays", () => {
  const draft = { mqtt_password: "typed", history_days: 9 }, sent = { mqtt_password: "typed", history_days: 7 };
  assert.deepEqual(takeSaved(draft, sent, { mqtt_password: "••••", history_days: 7 }), { mqtt_password: "••••", history_days: 9 });
});

test("a choice not in the state yet is kept until it is", () => {
  const pending = { patch: { incident_triggers: "a", trace: "rx" }, saved: 0 };
  assert.deepEqual(stillPending(pending, { trace: "rx" }, 1000).patch, { incident_triggers: "a", trace: "rx" });
  pending.saved = 1000;
  assert.deepEqual(stillPending(pending, { trace: "rx" }, 2000).patch, { incident_triggers: "a" });
  assert.equal(stillPending(pending, { incident_triggers: "a" }, 2000), null);
  assert.equal(stillPending({ patch: { trace: "rx" }, saved: 1000 }, {}, 20000), null);
});
