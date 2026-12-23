// What a form holds against what the app has saved, while a save is on its way. No imports, so
// Node loads it directly.

/** After a save: the fields that were sent take the values as stored (a password comes back
 *  masked), except those changed again meanwhile. */
export function takeSaved(draft, sent, saved) {
  const next = { ...draft };
  for (const key of Object.keys(sent)) if (key in saved && draft[key] === sent[key]) next[key] = saved[key];
  return next;
}

const KEEP = 10000; // ms after the save: then the state counts, whatever it says

/** Changes sent but not in the state yet: { patch, saved: when, 0 while on its way } without what
 *  the state shows by now, or null when nothing is left. */
export function stillPending(pending, state, now) {
  if (pending.saved && now - pending.saved > KEEP) return null;
  const patch = Object.fromEntries(Object.entries(pending.patch).filter(([k, v]) => !pending.saved || state[k] !== v));
  return Object.keys(patch).length ? Object.assign(pending, { patch }) : null;
}
