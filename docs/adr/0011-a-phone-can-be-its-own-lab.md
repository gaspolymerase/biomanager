# A phone can be a lab of its own, never merged with a server's

The phone apps opened a lab's server and nothing else: their first screen
asked for its address, and their offline screens (`app/static/offline/`)
worked only on a copy synced from a server. A lab with no server, or a
person trying BioManager on a phone, could do nothing with them; an app
store's reviewer couldn't either.

What was decided:

- **A phone can keep a lab of its own.** The setup screen offers **Start a
  lab on this phone** beside the server's address. That lab is its own
  master copy (ADR 0003): one JSON file in the app's private storage, in the
  shapes of the server's snapshot (`app/sync.py`), sent nowhere.
- **Its rules are written once, in the shared screens.** `lab.js` holds the
  lab and every change to it (racks, cages, mice, matings, litters,
  genotyping, weaning, weights, to-dos, tanks, vials), and `offline.js`
  shows it with the same screens as a server's copy. The three phone stores
  only keep the file (`save`), hand files to the system (`export`) and read
  one back (`restore`). A phone lab has no queue.
- **It is never merged with a server's lab.** It leaves the phone by
  **Export sheets**, CSV files in the columns the desktop app's **Import
  from Excel** matches (`app/sheet_import.py`), and is copied whole between
  phones by **Back up** and **Restore**. Connecting to a server keeps the
  phone's lab to come back to, apart.

## Consequences

- The phone lab does what the offline screens can, plus making and editing
  records; anything else (the notebook, inventories, experiments, the AI
  panel) needs a server or the desktop app.
- Its due days are worked out on the phone, as `app/litter_dates.py` does
  (weaning P21, genotyping P28, P18 the earliest wean), from days the
  phone's lab can change; a change to those rules belongs in both.
- The CSV columns follow `sheet_import`'s fields: `tests/test_phone_lab.py`
  imports the exported sheets on a test lab, so a renamed field fails there.
