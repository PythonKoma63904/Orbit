// Settings → Automation → Couch mode: which screen and which sound output
// couch mode opens on (app/couch_devices.py). PURE — the settings
// view renders these rows and Node tests them (tests/js/couch-devices-derive.test.mjs).

// One drop-down's rows. `list` is what this PC has right now ([{id, name}]);
// `saved` and `savedName` are what the user picked. "" is always the first row and
// means "leave it where it is". A pick that isn't plugged in tonight, a TV,
// switched off — keeps its row, by the name it had, so opening Settings never
// quietly forgets it; couch mode skips it until it is back.
export function deviceOptions(list, saved, savedName, leaveLabel) {
  const rows = [{ value: "", label: leaveLabel, selected: !saved }];
  for (const d of list || [])
    rows.push({ value: d.id, label: d.primary ? `${d.name} (main screen)` : d.name,
                selected: d.id === saved });
  if (saved && !(list || []).some((d) => d.id === saved))
    rows.push({ value: saved, label: `${savedName || "A device"} — not plugged in right now`,
                selected: true });
  return rows;
}

// The name to save beside an id, so the row above can still say it later.
export function deviceName(list, id) {
  return (list || []).find((d) => d.id === id)?.name || "";
}
