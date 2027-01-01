<p align="center">
  <img src="app/static/icon.svg" width="112" alt="BioManager icon">
</p>

<h1 align="center">BioManager</h1>

<p align="center">
  <b>Your lab's animals, stocks and supplies — in one place, instead of twenty spreadsheets.</b><br>
  Mice · zebrafish · flies · worms · plasmids · samples · orders · reagents · chemicals · antibodies · viruses · calendar · notebook
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="Flask" src="https://img.shields.io/badge/Flask-web%20app-000000?logo=flask&logoColor=white">
  <img alt="SQLite or PostgreSQL" src="https://img.shields.io/badge/database-SQLite%20%7C%20PostgreSQL-4169E1?logo=postgresql&logoColor=white">
  <img alt="macOS, Windows, Linux" src="https://img.shields.io/badge/runs%20on-macOS%20%7C%20Windows%20%7C%20Linux-555555">
  <img alt="Dark mode" src="https://img.shields.io/badge/dark%20mode-yes-1f2937">
  <a href="LICENSE"><img alt="MITNC-1.0 licence" src="https://img.shields.io/badge/licence-MITNC--1.0-2ea44f"></a>
</p>

<p align="center">
  <a href="#-what-you-can-track">What it tracks</a> ·
  <a href="#-features-across-the-app">Features</a> ·
  <a href="#-ways-to-run-it">Ways to run it</a> ·
  <a href="#-getting-started">Get started</a> ·
  <a href="#-a-first-week-with-biomanager">First week</a> ·
  <a href="#-documentation">Docs</a>
</p>

<p align="center">
  <img src="docs/screenshots/home.webp" alt="The BioManager home page: mice older than 30 weeks, upcoming weanings, the genotyping queue, fly vials due, expiring reagents and the daily brief" width="100%">
  <br><sub><i>Home — every morning, what needs doing today.</i></sub>
</p>

---

BioManager replaces the pile of spreadsheets, whiteboards and paper cage
cards most labs run on. You edit records **the way you would in a
spreadsheet**, but underneath is a real database. It knows which mouse is
in which cage, when a litter needs weaning, which fly vials need flipping
and which antibody is about to expire — and it tells you.

It runs as a **desktop app** for one person, or on a **lab server** that
everyone signs in to from a browser, including on their phone at the rack.

<table>
  <tr>
    <td width="33%" valign="top">
      <h3>🧑‍🔬 Lab members</h3>
      Manage your own lines, fish, stocks and samples without hunting
      through someone else's spreadsheet.
    </td>
    <td width="33%" valign="top">
      <h3>📋 Lab managers &amp; PIs</h3>
      A census that is actually complete: who owns what, which cages are
      idle, what is overdue.
    </td>
    <td width="33%" valign="top">
      <h3>🧬 Multi-organism labs</h3>
      Mice, fish, flies, worms and plants side by side — plus a database
      for any other organism, set up in a few clicks.
    </td>
  </tr>
</table>

---

## 🔬 What you can track

| | Module | In one line |
|:-:|---|---|
| 🐭 | [**Mouse colony**](#-mouse-colony) | Mice, cages, litters, breeders, strains, experiments and racks |
| 🐟 | [**Zebrafish**](#-zebrafish) | Lines, tanks, fish, clutches, matings and water systems |
| 🪰 | [**Drosophila & C. elegans**](#-drosophila-and-c-elegans) | Vials and plates, crosses, and temperature-aware flip schedules |
| 🌱 | [**Plants and field crops**](#-plants-and-field-crops) | Sowings, trays or plots, harvests kept as seed lots and sown again, generations and the 3:1 |
| 🦎 | [**Any other organism**](#-any-other-organism) | Your own database, in your own words, with no programming |
| 🧬 | [**Plasmids**](#-plasmids) | Maps, sequences and proteins, virtual digests and gels, primers and PCR, clones checked by sequencing, assembly of new ones, and where each tube lives; primers, glycerol stocks and viruses beside them |
| 🧪 | [**Lab inventories**](#-lab-inventories) | Samples, orders, reagents, chemicals, antibodies, viruses, primers, glycerol stocks, cell lines, or a list of your own |
| 📅 | [**Calendar & notebook**](#-calendar-and-notebook) | Experiments, to-dos and colony dates; a shared lab notebook with data sheets, protocols, paper notes and meeting notes |

### 🐭 Mouse colony

The most complete module, built around how a mouse room actually works.
Tabs across the top: **Mice**, **Cages**, **Litters**, **Breeders**,
**Experiments** and **Strains**. **My colony**, **My
groups**, **Shared** and **Everyone** change which mice and cages you see,
never what you may edit.

<p align="center">
  <img src="docs/screenshots/mice.webp" alt="The mouse sheet: one row per mouse with sex, age, status, transgenes, cage, rack, position and owner" width="100%">
</p>

- **Mice** — a spreadsheet of every animal: ID, custom tag, strain, sex, age, status,
  transgenes, cage, rack, owner and notes. IDs are assigned in order and
  never reused; the **Custom tag** beside the ID is however the animal itself
  is marked — an ear tag number, an ear punch such as RF or LB, a tail tattoo
  — so you can find the mouse in your hand, and search finds it by that too.
  A lab that doesn't mark its mice unticks it under **Columns**. **Strain**,
  after it, is the mouse's background — C57BL/6J, BALB/cJ, 129S1/SvImJ… —
  picked from the colony's strain choices (**Dropdown choices** on its
  **Configure** page, which start with the common ones) or typed. A mouse is alive until it has a date of death. The dot
  before its ID shows its age at a glance: blue under 8 weeks, green from
  8 to 30 weeks, red past 30 weeks, and grey once it is not alive.
- **Cages** — every cage with its **Card ID** (the number on the animal
  facility's own cage card, if it has one), rack position, purpose, the
  mice inside (with the sex breakdown), litter born and the P21 weaning
  date side by side, then its genotype and owner. Type over a cage's
  number to renumber it; its mice go with it. A cage's mice show the
  transgene columns the Mice tab shows. A cage's purpose is **Breeding**
  (a mating cage, the only one with Litter born, Genotyping and Wean),
  **Breeder** (the lab's breeding stock, shared with the lab; each person
  keeps part of it) or **Experiment**, and an admin can add the lab's own
  under **Configure → Dropdown choices → Cage purpose**. Above the cages, **All**,
  **Active** (cages with living mice) and a button per purpose show just
  those cages; a purpose's button lists only its cages with living mice,
  and **All** still shows the past ones.
  Each cage shows its mice beneath it, to edit right there and wean
  (**Close all** folds them to one row each), or switch to **Cards**: a
  card per cage with its mice and its actions, as on a rack.
  A position in a rack can hold more than one cage (a new cage is often
  set up there before the old one is ended): the **Rack grid** shows the
  one put there last and marks the position **!** while two or more there
  have living mice; hover over or tap the **!** to list and open them all.
  Its **Unplaced** list holds the cages with living mice that have no
  position yet; empty cages stay out of it (the table still lists them).
  Changing a rack's rows, columns or position names asks first what
  happens to the cages in it, listing each: **Keep each position name**
  (F7 stays F7, in the cell called that now) or **Keep each in the same
  cell** (its name changes); one the new layout has no place for stays in
  the rack, unplaced. Fish racks, fly and worm racks and boxes ask the same.
- **Litters** — on a Breeding (mating) cage, **Litter born** records the birth
  (or type the date in the cage's **Litter born** cell, which only a Breeding
  cage takes) once, and the weaning date (P21) and genotyping date (P28), or the days
  the lab sets in **Settings → General**, follow from it, on Home and the
  calendar. **Genotyping** takes the parents' mouse numbers and how many
  pups were born, and makes the litter (numbered L-1, L-2, L-3…) and a
  mouse for each pup, waiting in the genotyping queue on Home. **Wean**
  starts filled with the cage's pups, females and males apart, and sends
  each row to a new or existing cage; weaning before P18 asks first, and
  a weaned litter leaves every list. Birth dates in the future are
  refused. A cage can have two litters at once (a trio's second female
  gives birth before the first litter is weaned): **Litter born** then
  asks whether it is **Another litter**, kept beside the first with its
  own weaning and genotyping dates, or **Correct the date** of the first.
  The cage lists each litter with its age, Home and the calendar show
  each one ("Wean Cage 101 (born Sep 29)"), and **Genotyping** and
  **Wean** ask which litter, the oldest first. A litter made by mistake
  is deleted on the **Litters** tab (its row's bin, or tick several and
  **Delete**) once it has no mice; the message's **Undo** puts it back,
  and **Batch history** can later.
- **Breeders** — the Breeder cages, the lab's breeding stock, at a glance,
  with the breeders counted by genotype and those past 30 weeks flagged;
  **Pick** takes a breeder as yours to set up a mating, and its owner is
  told. A Breeder cage left empty for over 90 days, and a mouse in one
  that ended that long ago, wait behind **Show them**.
- **Strains** and **Experiments** — your lab's lines with owners, and
  groups of mice under one experiment with a shared treatment group.
  An experiment's page has its details on top (its status a label until
  **Start**, which keeps a copy of the plan; then a pop-up to pause,
  finish or cancel it; the plan itself is the **Regimen** and the
  description); then a **sheet of its
  mice** that switches between **Treatment** (each manipulation day as a
  column: who got it, and how much) and **Body weight** (a column a day,
  typed in place); then the body weight over the days as a chart, the
  manipulation days dashed, each saying what was done when you point at
  it. **Record manipulation** records what you just did (Tamoxifen
  20 mg/kg i.p. to the HDM group, today), or a day of the **Regimen**
  (HDM 25 µg intranasal on days 2–5), with each mouse's dose worked out
  from its latest weight, and the volume given the solution's
  concentration. Day 1 is the start date. A **Stimulation** (optogenetic,
  electrical, TMS…) keeps its frequency, intensity, pulse width and
  duration. The readout can be body weight, tumour volume, a clinical
  score, survival or your own, chosen in **New experiment** or later.
  - **Readouts worked out from what you measure.** Under **Readout**,
    *Worked out by BioManager from what you measure* has tumour volume
    from caliper length and width (L × W² / 2) or three diameters
    (π/6 × L × W × H), whichever your lab uses; ΔCt, ΔΔCt and fold change
    (2^−ΔΔCt) against the **Control group**'s mean ΔCt that day; % of a
    baseline; and absorbance less the blank. You type the length and width
    (or each gene's Ct, or the OD and blank) on the page or in bench mode;
    BioManager works out the value, keeps what you measured with it
    (shown when you point at the value, and in the export), and refuses a
    missing, negative or impossible number in words.
  - **Plates from a plate reader or qPCR machine.** **Plate layout**, above
    the sheet, lays out a 24-, 48-, 96- or 384-well plate: pick an animal,
    **Blank** or **Standard** (with its concentration) and click or drag
    across wells, or **Fill in order** with two or three wells each (an
    animal's replicates). The layout is kept with the experiment, and the
    next plate opens on it (*Same as last plate*). **Read a plate →** takes
    the instrument's export, pasted or as a CSV, TSV or Excel file: a grid
    with row letters and column numbers, or a list of wells and values
    (Well, Target, Ct for a qPCR run with several genes). Each well's value
    shows on the plate, replicates far from the others and wells past what
    the instrument reads are flagged, and a click leaves a well out. Each
    animal's wells are averaged, the blank taken off or the value read off
    the standard curve, or for ΔCt, ΔΔCt and fold change the target and
    reference genes' Cts used; **Save readings** writes them as the day's
    readout, and the plate and its file are kept as where they came from.
    The standard curve is a 4PL (four-parameter logistic, the usual for
    an ELISA) when there are five or more standards over a tenfold
    dilution, a straight line otherwise, or whichever you choose under
    **Curve** (Linear, Log–log, 4PL); it is drawn beside the plate with
    its r², and a value past the standards is marked. **Readout** in the
    plate says what the plate fills: the experiment's main readout, or
    **Another measure…** of the same animals kept beside it, such as an
    IL-6 ELISA in a tumour experiment, or a gene's ΔCt (ΔΔCt, fold
    change) from a qPCR run, typed on the sheet as the two Cts or the ΔCt.
    Each measure gets its own button on the sheet, its own chart and its
    own sheet in **Export**; its **•••** renames it, keeping its
    readings, makes it another kind (its readings worked out again, where
    they can be), or deletes it with them (Batch history can undo each). The
    main readout stays the one the plan and the tests are about. A saved
    plate is one step in **Batch history**, so **Undo** takes all of it
    back.
  - **The regimen reminds you; you record it.** Days still to do are on
    the calendar, and the experiment's owner gets a notification each
    morning of what is due (Settings → Notifications → Experiments).
    Nothing is marked done until someone records it. **Save as a
    regimen…** keeps a regimen to start the next cohort from.
  - **Animals that may need a look**, on Home: a mouse of an experiment
    down the lab's weight-loss threshold from its first weight in it (or
    from its peak of the last 30 days), an animal of any organism not weighed for longer than
    the regimen's weighing days allow (7 days if it plans none; animals
    left out of the analysis aren't counted), and a mouse whose status
    says *experiment* while it is in no experiment, or something else
    (geno, breeder) while it is in an active one.
  - **What was used**: every day recorded keeps the reagent and its lot,
    however it is recorded (the page, bench mode, an AI assistant): the
    bottle the regimen names, or the one in your inventories named as what
    is given, unless you pick another bottle or type another lot. A lot
    already expired that day is recorded with a warning. Tick **Take what
    they got off the inventory** to take the amounts given off the
    bottle's quantity. When a day is a sampling, you can choose to **make
    a sample record for each mouse** in Samples, its source that mouse.
  - **Tests by day**: stars on the chart where the groups differ (Welch's
    t-test for two groups, one-way ANOVA for more, χ² for survival
    counts), with each test in a table below it.
  - **Export** gives an Excel workbook: the readout (long, for Prism or R,
    and wide), each animal's manipulations with the reagent and lot, and
    the tests.
  - **Planned, then started.** An experiment an AI assistant designs with
    you arrives as **Planned**: nothing is due until you press **Start**,
    which keeps a copy of the plan (the groups, the **Main readout day**,
    the **Planned test**). After that, changing the main readout, the
    groups, the test, or leaving an animal out (**Leave out…**) asks for a
    one-line reason; **Changes from the plan** lists each, beside
    **Planned → done**, and the export gets a sheet of them.
  - **Conclusion**: what came of it, written once it is done (**Draft
    with AI** has the AI panel write it from the records and notebook
    pages, for you to approve). The AI reads every past experiment and its
    conclusion before it suggests the next.
  - **Bench mode**, on a phone (scan its QR code): one animal at a time,
    with big numbers: weigh or count each (or type what you measured, a
    tumour's length and width, and see the volume), record another
    measure of the experiment the same way, or give each today's
    manipulation and tick it. **Scan a card** reads a cage, tank or vial
    card with the phone's camera and jumps to the animal in it.
- **Dropdown choices**, on the colony's **Configure** page (Settings →
  Databases) — the choices each column offers (Status, Cage purpose,
  Strain, Genotype, Sex, Owner), so the lab uses the same words. Each
  column's choices are listed in the order its dropdown shows them, with
  how many mice or cages have each. An admin renames one in place (and,
  if they like, on every record that has it), drags it to a new place,
  removes it (putting another choice in its place on its records, if they
  like), or pastes many at once; words typed in the sheet that aren't a
  choice yet are listed to **Make it a choice**. The built-in statuses and
  sexes are always offered; Breeding and Breeder keep their names. Every
  rename or replacement is one change in Batch history, to undo.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/cages.webp" alt="The cage sheet"></td>
    <td width="50%"><img src="docs/screenshots/rack-grid.webp" alt="A rack grid showing which positions hold which cages"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Cages</b> — one row per cage, mice one click away</sub></td>
    <td align="center"><sub><b>Rack grid</b> — drag a cage to move it</sub></td>
  </tr>
</table>

### 🐟 Zebrafish

Lines with their ZFIN names and founders, tanks, individual fish,
clutches, water systems and a sac log. **Set up a mating** records which
tanks went in and when they go back, and they stay on Home until someone
marks them **Returned**; **New clutch** records each fertilisation against
its cross. **Log reading** keeps each system's temperature, pH,
conductivity and salinity, with a chart, and can raise an alarm. A tank
can hold a group with a headcount, or resolve into named individuals.
A tank's purpose is stock, breeder, mating, experiment or quarantine: a
**breeder** tank holds the lab's breeding stock and is shared with the lab,
as a mouse **Breeder** cage is; a **mating** tank is one being crossed now.
A fish row's dot is blue under 3 months post fertilisation, green to 18
months and red after. The **Experiments** tab, beside Tanks and Fish, works as the mouse
colony's does, with fish in mind: start with a tank's fish rows, or a clutch's
larvae, record drug in the water, microinjection, a heat shock or an
injury, and follow survival (how many of those at the start are still
alive), standard length or a phenotype.

### 🪰 Drosophila and C. elegans

Vial (fly) and plate (worm) databases: vials in racks and plates in
boxes, inside incubators, each incubator at its own temperature.

- Label each vial with its genotype and purpose: stock, experiment,
  cross or progeny.
- Set up crosses, **Collect eggs** into a new vial (worms: **Pick
  progeny** onto a new plate), and see when the progeny will be adults.
- **Flip / chunk schedules that follow temperature** — flip every 14 days
  at 25 °C, every 28 at 18 °C, set in the database's **Settings →
  Temperatures and timing** — and a rack moved to another incubator
  changes its schedule by itself. **Schedule** shows what is overdue, due
  today and coming up, and each fly or worm database has its own card on
  Home.
- **Each rack's grid says when it was last flipped** and when the next is
  due (red when overdue), with a **Flipped today** button beside Edit.
- A vial's or plate's dot is blue while its progeny are still developing,
  green once they are adults, and red once it is older than its rack's
  flip or chunk interval.
- Worms: **New frozen lot** records a freeze, to thaw onto a plate when a
  line is lost.
- An **Experiments** tab for vials or plates (a rack's at once), with
  the manipulations flies and worms get: drug in the food or on the plate,
  RNAi feeding, a temperature shift, starvation, infection, flipping to
  fresh food. They have no body weight, so the readout is **survival**
  (how many of those at the start are alive), or eclosion and climbing for
  flies, brood size and paralysis for worms.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/fly-stocks.webp" alt="Fly vials with genotype, purpose, incubator and rack"></td>
    <td width="50%"><img src="docs/screenshots/fly-grid.webp" alt="A fly rack as a grid of vials"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Vials</b> — genotype, purpose, incubator, rack</sub></td>
    <td align="center"><sub><b>Grid</b> — the rack as it sits in the incubator</sub></td>
  </tr>
</table>

### 🌱 Plants and field crops

**Add database → Plants** (pots and trays in growth rooms or a greenhouse)
or **Field crops** (plots in a field, raised first in a nursery and
transplanted) makes a database that speaks of plants: it is **Sown** and
**Harvested**, not born and dead, and has no sex.

- **Sowings** — each with its date, the seed lot it came from, its
  generation (T2, F3) and its stage (seedling, transplanted, flowering…,
  or the nursery for a field crop). The **Schedule** counts days after
  sowing: out of the cold, count germination, transplant, harvest.
- **Seeds** — every seed lot: its line and generation, where it was
  harvested from, how much is left (mg, g, seeds or tubes), where it is
  kept, its germination, and its **descent** back through each sowing and
  harvest to the first lot. The wheat button on a plant, a sowing or a
  cross **harvests** its seed into a new lot a generation on (seed from a
  cross is F1) and can mark the plants harvested; **Sow** on a lot starts a
  sowing from it and takes the seed off what is left. **Labels** prints
  them for tubes or packets.
- **The selection plate** — type a T2 lot's resistant and sensitive
  seedlings and the sheet says whether they fit 3:1 (one insertion),
  15:1 (two), or all resistant (homozygous), by χ².
- **Lines** keep their background, source and stock number, selection
  marker, whether they are transgenic and under which biosafety permit,
  and the **construct**: a plasmid from the Plasmids database, linked.
- **Places** are growth rooms, growth chambers, greenhouses, nurseries or
  fields; a field is a grid of plots, as a rack is of cages. Readings log
  temperature, humidity, light and day length.
- A plant's dot is blue while it is a seedling (under 14 days), green, then
  red past 70; every number and word here can be changed in **Configure**.

<p align="center">
  <img src="docs/screenshots/plant-seeds.webp" alt="The Seeds tab: seed lots with their line, generation, descent, amount left, germination and a selection plate that fits 3:1" width="100%">
</p>

### 🦎 Any other organism

Choose **Add database** in the sidebar, start from a mouse-like,
zebrafish-like, plant-like or blank organism, and describe it:

- **The words it uses** — cage, tank, vial or plate; strain, line or
  stock; litter, clutch or progeny. The interface then speaks your
  language. Age can be counted in days, weeks, days post-fertilisation,
  generations or passages.
- **How it is counted** — individual animals, groups with a headcount,
  or both.
- **What it needs**, from a checklist — crosses, cohorts, a nursery
  stage, genotyping, environment logs, cryo inventory, seed lots, census
  and more.
- **Its own words** for its dates (Hatched, Sown), its stages and the
  kinds of place it keeps them in, under **Configure**; leave **Sexes**
  empty and the Sex column goes. **Young until** and **Old after** colour
  the dot before an ID by age.
- **Schedules** like "wean at P21", which can vary with rearing
  temperature. Each rule counts from its own last **Done** (feeding
  doesn't restart the split's clock), and Done can be dated to the day it
  was really done.
- **Your own columns** — text, numbers, dates, dropdowns, people, links
  or a plasmid, edited in the sheet like the others and set on many rows
  at once.
- An **Experiments** tab, the same as the mouse colony's, on your
  animals, groups or cohorts (a housing's at once), with body weight,
  length, survival or your own readout.
- **Who it is for** — just you (a personal database only you and admins
  see), or the whole lab.

<p align="center">
  <img src="docs/screenshots/new-database.webp" alt="The Add database page with presets for flies, worms, inventories and organisms" width="100%">
</p>

> [!TIP]
> Xenopus, axolotls, cell lines, yeast strains — anything you keep in
> containers and breed or passage fits here. No code and no migration.

**Only what your lab keeps, in the order you work.** No database is there
by default, the mouse colony, zebrafish and plasmids included: the lab
adds what it uses (from the setup survey, or **Add database**, where the
ones it hasn't got are marked **Ready-made**), and an admin can switch one off in **Settings → Databases**
without deleting anything; its records come back when it is switched on.
An admin drags the databases into the lab's order right in the sidebar
(or **All databases → Order in the sidebar**), the same for everyone.
**All databases** shows each as a card with the number that matters (alive
mice, active tanks, vials), grouped into Animals and plants and Molecular &
supplies; its ⋯ menu configures or shares it. **Add database** picks a
template, shows its features as switches, and for animals and plants asks
how the lab times its reminders (wean at P21, genotype at P21, flip every 14
days at 25 °C), with the template's own days to change. Every database has the same
two buttons beside its name: **Configure** (for whoever may change it) and
**All databases**. Icons are picked from a grid of the icons themselves.

### 🧬 Plasmids

Upload a GenBank, FASTA or SnapGene file, or fetch one by its Addgene
number or GenBank accession, and BioManager keeps the sequence and its
features, and draws the plasmid itself: a map, every base, the
cuts, the gel, the primers and the protein. Plasmid boxes sit
on the same rack grid as everything else, so every tube has an address.
Each tube keeps its miniprep's concentration (ng/µL) and 260/280, and a
plasmid can be **Lab common**: anyone can edit it (or, shared with a
project group, its members), while its owner still decides whose it is. A plasmid's page lists the notebook pages that
`@plasmid` it, and its address is its number (plasmid #12 is `/plasmid/12`).
Show them as a **Table**, by storage **Boxes**, or as a **List**, where
each one has its small map and says when it was verified. In the
sheet, **Sequence** beside a plasmid's number opens its sequence and map
(**Add sequence** when it has none yet). A new plasmid named as one the
lab already has, in **New plasmid** or **Import from Excel**, is still
made, with a note naming the other and where it is.

A plasmid's page has seven tabs. **Overview** is its map, ready to
download as SVG or PNG for a lab meeting or a paper, what it is (backbone,
resistance, where the tube is, whether a clone was verified, what it was
made from), and its features; a feature opens the sequence on it.
**Compare with…** lines it up against another plasmid and lists
every base that differs, with the feature and protein effect and the two
maps side by side — which of two near-identical constructs is in the tube,
and what a colleague's "same plasmid" changed.
**Sequence** shows every base with its complement, the features, the
enzymes that cut once, the lab's primers as arrows, and the protein under
each coding sequence (**6 frames** shows every open reading frame of 100
codons or more instead). Drag across bases and a small bar gives their
length, Tm and GC: **Forward primer** or **Reverse** checks them as a
primer (Tm, GC, a G/C clamp, hairpins, self-dimers, whether it binds
only once, and whether the lab already has one there) and **Save to
Primers** files it, to order. **Mutagenesis…** (one base is enough) designs a
site-directed mutagenesis: replace, insert or delete bases, or write the
amino acid change (*K80A*); it gives the two back-to-back primers, what
the change does to each protein, the silent changes nearby that add or
remove an enzyme's site, and **Make it** adds the new plasmid, made from
this one, with its primers in Primers to order. Click a coding feature for its protein:
length, mass, pI, extinction coefficient and the amino acids. **Edit…**
on picked bases changes the plasmid itself: type over them, insert after
them or delete them (or just type a base letter, or press Delete), or add
a feature on them; click a feature to rename, retype, turn round or remove
it. Each edit is saved at once, the features move with it, and **Undo**
(⌘Z) takes it back.
**Digest** cuts it: tick enzymes (the ones that cut once, twice, or that
the lab has in its Reagents) and see the cuts on the map, the pieces and
what each holds, and the gel they would run as, beside a ladder and the
uncut plasmid, with lanes kept side by side. A suggested check picks
enzymes whose pieces sit well apart and, when the plasmid was made from
a backbone, look different from the backbone's. Sites that Dam or Dcm
methylation blocks in DNA from an ordinary *E. coli* (XbaI next to GATC)
are drawn uncut and said, and **Put my gel beside it** sets a photo of
your own gel next to the expected one. **Verify** keeps the clones checked
by sequencing (below), and **Primers** lists every primer the lab has
that binds the plasmid, exactly or with up to two mismatches away from
the 3′ end, on a strip of the plasmid; pick a forward and a reverse one
for a **PCR**: its product, what it holds, what the backbone would give
instead (for a colony PCR), and **Put it on the gel** adds it as a lane on
the Digest tab. **Download** gives it as
GenBank or FASTA, and **Versions** keeps every earlier sequence to
restore. **Made from** records its backbone, insert or template (in the
lab or from Addgene) and how it was made; its page shows what it was made
from and what was made from it, with a family tree. The **Backbone** and
**Insert** columns offer the lab's plasmids as you type (and the usual
vectors, pcDNA3.1, pLKO.1, pAAV…): pick one, or type `@` and its name, and
the plasmid is listed as made from it, so a gene's plasmid shows every
construct made with it. **Link them**, for an admin, does the same for
Backbones and Inserts written before. Searching the sheet also lists the
plasmids that carry what you typed on their map (*WPRE*, *GCaMP*), whatever
their Insert says. **Assemble a
plasmid** builds the next one from the ones you have: fill a tray with
fragments — a whole plasmid, one feature, a region, or a piece an enzyme
leaves — and put them together by **digest and ligation**, by **Gibson /
NEBuilder HiFi**, by **In-Fusion**, or by **Golden Gate**. Every junction
shows its own bases, and one line says what is wrong and which end it is
("Fragment 2's 3′ end has no overlap with fragment 3") before you make
anything. The product arrives as an ordinary plasmid, with every fragment's
features at their new places, each fragment marked on its map, **Made from**
filled in for all of them, and — for a Gibson or In-Fusion — the primers it
needs designed, costed by melting temperature and waiting in the Primers
database to order. **Gateway** is there too: pick an attB or attL plasmid
and its attP or attR partner, and BP or LR makes the entry or expression
clone, moving the gene onto the other's backbone, converting the att sites
and removing the ccdB cassette — both parents kept under **Made from**. Primers, glycerol stocks and viruses each name the plasmid they came
from, so they are tabs of one area rather than four entries in the
sidebar: **Molecular biology**, called just **Plasmids** while the lab
has none of them. The **Feature library**
keeps the lab's elements (promoters, ITRs, LTRs, WPRE, resistance genes)
by sequence, from any well-annotated map, and **Detect features** marks
them on another plasmid; a lab that installs [pLannotate](https://github.com/mmcguffi/pLannotate) on its server also gets
**Annotate with pLannotate**, which finds elements by alignment rather than
exact matching. Nothing is built into the library: its elements come from
your own files (**Add to library** above a map, or **Read elements from
files**), and an admin can **Add the common-features pack**, about 1,900
elements from widely used plasmids, downloaded when asked for. **Files** on its Storage tab keeps
the sequencing reads, gel photos and datasheets that belong with it, and
they come along in Export my data. The **Verify** tab
checks Sanger reads of each clone against the map: drop the `.ab1`
chromatograms (or FASTA, or paste the bases), named by clone like
`C4_CAG-F.ab1`, and each clone is listed with what its reads showed. Each read is trimmed of
its poor ends, placed on the map on either strand (across the origin
too), and compared base by base. You get a line for the clone ("Matches
the map across 425–1,359, covering EGFP", or "1 difference from the map:
C→A at 740 in EGFP (A14D)"), where the reads lie over the map, and every
mismatch, insertion and deletion with the read's quality there, the
features it falls in and what it does to a coding sequence's amino acid;
one at low quality is marked as a likely sequencing error. From an
`.ab1`, each difference shows its stretch of trace, and a read with
second peaks under many bases is said to look like a mix of two clones
(and where they part, when an insertion or deletion splits them). Opening
a clone shows where its reads fall and each difference with a wide stretch
of its trace, the map's base beside the read's, and what it does to the
protein ("In EGFP, codon 61: CTC → CTT, L → L (silent)"). **Accept** marks
the plasmid verified with that clone, shown at the top of its page and in
the list. The reads are kept with the plasmid's **Files**; someone who may
only view the plasmid can still check reads, and nothing is kept. An
assistant can do the same with `verify_sequencing`, from reads uploaded
as captures. A primer drawn on the
map is kept in the Primers database, linked to the plasmid; the page lists
where each binds, and **Copy for ordering** or **Export for ordering**
gives the ticked ones to your oligo supplier. Before ordering another,
**Find saved primers** looks through every primer the lab has saved,
whichever plasmid it was made for, and lists the ones that bind this
sequence — exact matches, and those matching at the 3′ end with a 5′
tail — and **Show on map** draws them on the map to look at, without
saving them into it.

<p align="center">
  <img src="docs/screenshots/plasmid-map.webp" alt="A plasmid's Overview: its map, what it is and its features" width="100%">
</p>
<p align="center">
  <img src="docs/screenshots/plasmid-digest.webp" alt="The Digest tab: EcoRI and NotI cut out EGFP, and the gel they would run as" width="49%">
  <img src="docs/screenshots/plasmid-verify.webp" alt="The Verify tab: a clone's reads, a silent change and its trace" width="49%">
</p>

Every database takes **columns of your own** — *Configure → Your own
columns*, on the mouse colony, zebrafish and plasmids as on the others: a
weight, a score, a date, a choice from your own list. They show in the
sheet and in each record, and come along in Export my data. Taking a column
away hides it without losing what your records hold in it.

### 🧪 Lab inventories

Every inventory runs on the same engine, starting from a preset you can
change:

| Preset | Tracks |
| --- | --- |
| 🧫 **Samples** | harvested tissue and material, linked to the animal it came from (type its ID in **Source**, or set a whole harvest at once), with that mouse's **Custom tag** beside it and its **Genotype** from the colony, and its sex, age, genotype, status, owner and cage on hovering its ID or the arrow that opens it; a tab for each type the lab keeps (picked when Samples is first opened, from tissue, blood, DNA, RNA… or its own, and more with **+**), each numbered on its own after its prefix (tissue T1, T2…; blood BL1…) and with its own columns: a tissue's **Tissue**, **Fixation** and **Orientation**, a DNA's or RNA's concentration, unit, 260/280, 260/230 and volume as numbers; stored at RT / 4 °C / −20 °C / −80 °C / LN₂ in a box position |
| 🛒 **Orders** | a board from *requested* to *ordered* to *received*, with vendor, catalogue number, price and grant account, and what it all costs |
| ⚗️ **Reagents** | quantity (with a **Low at** level that marks a bottle low as it runs down), concentration, CAS number, hazards (several per bottle), supplier and lot, and expiry dates with warnings |
| 🧂 **Chemicals** | your lab's chemical list: name, abbreviation, CAS number, molecular weight, purity and density, with lot, expiry and where each bottle is, and its hazards, several at once, including the controlled classes a safety office asks about (drug and explosive precursors, highly toxic); a **Formulation** in the notebook picks from it and works out the moles, and Utilities' calculators know each molecular weight |
| 🔬 **Antibodies** | host, clonality, clone, conjugate, reactivity, applications, dilution, RRID and where each vial is stored |
| 🦠 **Viruses** | AAV, lentivirus, rabies and other vectors: serotype, promoter, payload, titer, biosafety level, the date made, and the plasmid each was made from — which opens that plasmid, or its sequence and map to read, and whose page lists every virus made from it |
| 🧬 **Primers & oligos** | sequence, direction, target and pair, with length, GC % and Tm worked out from the sequence; **Add primer pair** makes the forward and reverse at once, linked and side by side in a box; a primer drawn on a plasmid's map lands here with the plasmid named, **Find saved primers** on a plasmid lists the ones here that already bind it, a sequence typed, pasted or imported that the lab already has (or its reverse complement) is named under it as *Already in the lab*, with its owner, state and box, and **Copy for ordering** / **Export for ordering** hand the ticked ones to your supplier |
| 🧪 **Glycerol stocks** | bacteria carrying each plasmid: the plasmid, strain, colony, resistance (filled in from the plasmid's and the strain's), how it was checked and the date frozen, and its place in a −80 °C box; the plasmid's page lists its stocks and where each is |
| 🧫 **Cell lines** | frozen vials of each line and clone: species, parent, passage, freeze date, cells per vial, mycoplasma result and date, and where each vial sits in the LN₂ boxes |
| 📝 **Custom** | whatever you define |

Each inventory can keep **your own stock** apart from **lab common
stock**, and statuses and categories can be renamed without losing items.
Renaming a database moves it to its new name's address; the old one keeps
working, so printed labels, bookmarks and `@mentions` still find it. Every
database has a name of its own (one another database has is refused), so
`@` and a name in a notebook page always means one database.

- **A tab for each type** — Samples opens on **All**, with a tab beside it
  for each type: **Tissue** shows only tissue, with the columns a tissue
  has, and its boxes; **DNA** shows its concentrations and purities. A new
  sample made from a tab is of that type, and the dialog asks only for the
  columns used for the type chosen. **+** at the end adds a type; which
  columns each type uses is **Used for** in Configure, and any inventory can
  turn on **A tab for each type**.
- **Numbered by type** — a new Samples asks which types the lab keeps and a
  **Prefix** for each. A sample left without a Sample ID is named after its
  type's prefix and that type's next number (tissue T1, T2…; blood BL1…),
  however it was added (a notebook page's **Samples** block too); one you
  type is kept, and a deleted one's name is
  not given again. Configure changes a type's prefix; the # stays each
  sample's number in Samples as a whole.
- **Split notes** — a sheet brought in from somewhere else often left
  everything in the notes ("Tissue: Lung; Fixation: 4% PFA; control 2w").
  Tick the rows and **Split notes**: each "Column: value" goes into the
  column of that name, the rest stays in the notes, and Batch history can
  undo it.
- **Filter orders by status** — one tap shows only what is requested,
  ordered, received or cancelled.
- **Expired is red** — a reagent, chemical, antibody or virus past its expiry date
  has a red dot, number, name and date; **Expired** and **Expiring soon**
  show only those.
- **Low stock says so itself** — give a reagent, chemical, antibody, virus
  or primer a **Low at** level, in the unit of its quantity. When the
  quantity falls to it the status turns *low* (at 0, *empty*) and its owner
  is told; a reagent, chemical, antibody or virus is then listed on Home's
  **Expiring & low stock** with what is left. Topped up above it, it is
  *in stock* again. A quantity in words
  ("half a bottle") is left as it is, and so is a status set by hand.
- **Kept in ampoules, used in mL** — an item counted in ampoules, vials,
  tubes or bottles can have a **Pack size**, what one of them holds
  (`10 mL`), in the dialog and as a column you can show in the sheet.
  An AI assistant told "2 mL used" then takes 0.2 of an ampoule off its
  quantity; without one it says what is missing rather than guess.
- **Nothing half-filled** — an order can't be placed without its item,
  vendor, catalogue number and quantity. Configure chooses what any
  inventory requires.
- **Type it once** — every column suggests what the lab has typed before;
  pick an earlier item or catalogue number and the vendor, price and grant
  fill themselves in.
- **Order again** — one click on a reagent, chemical, antibody or virus starts a new order
  with its details, and the quantity, price and grant of the last time. A
  record that is already on order shows **On order**, and Order again says
  which order is open and who asked for it.
- **Requests reach the lab manager** — a new order tells the lab's admins,
  and whoever asked for it is told as it moves.
- **What the orders cost** — the orders page's **Spending** view adds up
  what was asked for, month by month, in a chart you can point at, by
  **Person**, **Project group**, **Vendor** or **Category**, over the last
  12 months, this year, the last 3 months, all of it or months you choose.
  Each order costs its Price times its Quantity (or its Price alone, if
  your lab writes the whole order's price there) and counts in the month
  it was ordered; a cancelled one counts nowhere, and one still requested
  shows as waiting, in the month it was asked for. **Download CSV** gives
  the same table for a spreadsheet.
- **Spending limits** — an admin sets a limit per year (from the month your
  year starts) or per month, for the lab, a person or a project group, in
  **Limits and settings**. The Spending view shows how much of each is
  used, near the limit or over it, and saving an order that takes its
  asker, their group or the lab past a limit says so and tells the admins.
- **One list of vendors** — **Vendors** (on the orders page and every list
  with a vendor) lists every vendor your records name, with its orders,
  other records, what its orders cost in the last 12 months and when it was
  last ordered from. Keep its website, contact, email, phone and your
  customer number there; a vendor kept there is offered when you type one,
  and a record's dialog shows them beside its Vendor.
  An admin or a facility manager can rename a vendor, or tick several
  spellings (*Sigma*, *Sigma-Aldrich*) and **Merge** them, on every order
  and record at once; Batch history can undo it.
- **Boxes that look after themselves** — a tube marked used up, empty or
  discarded leaves its box position free (its location note keeps where it
  was); a box can say where it is kept (−80 °C, LN₂), and what goes in
  takes that as its *Stored at*; a tube put in a box with no position takes
  the next free one. **New box** can make several alike at once
  (*Tower A 1 … 13*).
- **Boxes inside fridges and cabinets** — a box, shelf or drawer can say
  what it is **Kept in**: *Fridge 2*, *Explosion-proof cabinet*. The sheet,
  labels and search then read *Fridge 2 › Box A · B3*, the **Box grid**
  picks the fridge or cabinet first, and typing a cabinet's name in the
  search lists what is in it, so the solvents in the explosion-proof
  cabinet are one search away. A place typed once is offered in every
  inventory.
- **One box for several databases** — a box's **Also holds** lets other
  inventories (antibodies, chemicals…) put their entries in it too: their
  **Box** menu offers it, and the **Box grid** shows every tube in it, each
  of another database marked with its name and opening there. A tube of a
  database you don't see shows only as taken.
- **From the box to the shelf** — when an order is marked received,
  BioManager asks **Add it to stock?**: a new reagent, chemical, antibody
  or virus, or an item in a list of the lab's own (a Consumables list made
  from **Custom list** takes the petri dishes), with the name, vendor,
  catalogue number, lot, quantity and expiry already filled in (later,
  **To stock** on the order does the same). The order and the record then
  link to each other.

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/orders.webp" alt="The orders board with requested, ordered, received and cancelled columns"></td>
    <td width="50%"><img src="docs/screenshots/reagents.webp" alt="The reagents table with CAS numbers, concentration, storage and hazard"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Orders</b> — drag a card when it arrives</sub></td>
    <td align="center"><sub><b>Reagents</b> — what's low, what's expiring</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/screenshots/orders-spending.webp" alt="The orders page's Spending view: a year of orders by month and by person, with the lab's limits"></td>
    <td width="50%"><img src="docs/screenshots/vendors.webp" alt="The Vendors page: every vendor with its orders, records, last 12 months and last order"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Spending</b> — by person, group or vendor, against your limits</sub></td>
    <td align="center"><sub><b>Vendors</b> — one list, details kept, spellings merged</sub></td>
  </tr>
</table>

### 📅 Calendar and notebook

- **Calendar** — experiments and to-dos, with colony dates (weanings,
  genotyping, sac reminders), fly and worm flips, organism schedules and
  reagent expiry filled in for you. Shows your **Google Calendar** and any
  iCal subscription alongside, read-only, under **Connected calendars**
  (an https:// or webcal:// address on the internet; the server won't read
  a file or an address inside the lab's network).
  - **Month** shows the kinds of things as a row of chips above the grid
    (each its colour and count, to hide or show), and beside it the day
    you pick with what is on it, then meetings, equipment and protocols.
    **Week** opens on the working day from 08:00, today's column tinted.
  - **Board**: your to-dos as cards in lists, beside Month, Week, Day and
    List: Inbox, the lists you add (*This week*, *Waiting on*…) and Done.
    Drag a card between lists, into Done to tick it off. Write a card's
    day in it as you would say it (*Order primers Fri*, *明天订抗体*) and
    it is on the calendar that day; a card with no day stays on the
    Board, not on today. Inbox also lists what the calendar has to do
    this week (weanings, genotyping, flips, supplies running low), each
    opening where it is done.
  - **Who sees it**: an event or to-do is yours alone, the lab's or one
    of your project groups'. Your own is seen by nobody else, admins
    included. A shared event is everyone's to see, its owner's and the
    admins' to change; a shared to-do anyone it is for can tick off.
  - **Repeating events**: every so many days, weeks or months (every 2
    weeks, say), or every month on the same weekday ("the first Monday"), until a date. One date can be taken
    out (**Delete this one**) or changed on its own (**Change this one
    only**).
  - **Protocol timelines**: write the steps once in days from day 0
    (tamoxifen days 0–4, implant day 14, perfuse day 42), start them for an
    experiment or cohort, and every step lands on the calendar. Move day 0
    and they all move.
  - **Equipment booking**: time on the confocal or a rig; double bookings
    are refused, saying who has it. A booking can repeat every day, weekday
    or week until a date (if one repeat clashes, none is made), and
    **Duplicate** books the same instrument and times on another day.
    Instruments are added, renamed and removed under **Manage**.
  - **Time away**: leave and conferences, with what falls due while you
    are away and who covers it (they are told).
  - **On your phone**: a private link that Apple, Google or Outlook
    Calendar subscribes to, with just your things or the whole lab; it
    updates about every hour, and **Make a new link** stops the old one.
    Google fetches the link from the internet, so it needs a server open
    to the internet.
  - **Mac Calendar**, in the desktop app on a Mac, with no server needed:
    BioManager keeps a calendar called BioManager up to date in the Mac's
    own Calendar app, which takes it on to iCloud, Google or Outlook, and
    so to your phone. Choose just your things or the whole lab, and where
    it goes. For Google, first make a calendar called BioManager in Google
    Calendar on the web, because a Mac can't add one to a Google account.
    It updates while the app is open: every 15 minutes, and soon after a
    change. The calendar is BioManager's alone, and **Stop** takes it out
    again.
- **Lab notebook** — pages in topics, written like a document and saved as
  Markdown. Topics are folders, and a topic can hold topics of its own, as
  deep as you like: a page stays in the one it was made or moved to,
  whatever its kind. The notebook has a sidebar of its own, beside
  BioManager's (folded to its icons or open, as you keep it): at its top your notebook's name opens **Home**,
  **+** makes a **New page** in the topic you are in, and **Find a page…**
  narrows the list as you type (Enter searches inside every page); **Today**
  and the libraries stay at its foot. In the sidebar, **+** beside *Topics* names a new one,
  a topic's own **+** starts a page in it, and **•••** makes a **New topic
  inside**, changes its **Name and icon** (one of BioManager's icons, any
  emoji from your computer's emoji picker, or an SVG drawing of your own),
  moves it (**Move to…**) or
  deletes it (the topics inside it stay, one level up). Drag to tidy up: a
  page onto a topic moves it there, between two pages puts it there, and a
  topic onto another goes inside it (or above or below, near its edge).
  A topic's name opens its own page: the topics inside it as tiles, then
  its pages as cards or a list, by **Last edited**, **Name** or **Your
  order**. The star on a page or a card keeps it in **Favorites** at the
  top of the sidebar (once there is one), in your order. The notebook opens on **Home**: your
  favourites, what was edited lately and your topics. **Inbox** holds the
  pages in no topic yet; protocols, papers and talks, and a meeting series'
  notes are in **Protocols**, **Reading** and the calendar's meetings instead. The
  sidebar hides (its button, or Ctrl+\ / ⌘\) to give the page the window,
  and **Fit the window** lets a page run the window's width. Home starts a
  **New page**, **Protocol**, **Paper** or **Meeting** note from its top
  right, and shows each page as a card with a sketch of it.
  **New page** asks for a title, the topic, the kind of page and what to
  start from (a built-in starter or one of your templates). A page's kind
  sits above its title, saying what it adds; click it to change the kind,
  which never moves the page. A long title wraps onto more lines, set well
  above the page's headings as in Notion, and **Add cover** puts a picture
  across the top. Above the page its place reads like a path (the topics
  its topic sits in, then its topic); click the topic to move it. A page links to mice, plasmids, orders and any inventory record
  (`@mouse 12`, `@antibodies 5`): type **@** and a name (written as it is,
  `anti-β-actin` or `Waf1/Cip1`), a catalogue number or lot, a database's
  name (`@antib` offers Antibodies and lists its records) or a colleague's
  name, for `@jordan` (**@** alone lists first what you made or changed in
  the last 30 days); a plasmid named what you typed comes before the
  plasmids built on it. The chip shows the record's name only (a mouse its
  number) and wraps inside a table cell; the cursor on it shows what was
  typed, and its popover shows its number, lot and place. The record's
  dialog lists the pages that link it (**Used in notebook pages**), so the
  record and the notes point at each other. A page an AI assistant writes
  links the records it is about the same way. A colleague's `@name` is shown in
  their colour, and hovering it shows who they are: name, what they do,
  admin, member or guest, email, project groups and since when. Type **/** on a new line for
  everything below (Chinese words find things too, `/分栏`).
  - **Writing as in Notion**:
    - headings, lists, checklists, quotes and dividers;
    - **callouts** (note, tip, important, warning, caution);
    - **toggles** that open to show what they hide (each reader opens their own);
    - **2 or 3 columns** side by side, stacked on a phone;
    - **colour and highlight** for text (`==text==` highlights);
    - **pages in pages**: `/page` makes a new page inside this one and opens
      it; **Link to page** (or typing `[[`) links one that exists, and
      **Turn into page** makes a line a page. A link shows the page's title
      as it is now, the sidebar nests a page's pages under it, and **Linked
      from** on a page lists the pages that link it. Links to the app's own
      pages open in a BioManager tab;
    - a **table of contents**, a date, and a
      **reminder**, which puts a to-do in your calendar and links to it.

    It all stays readable Markdown: GitHub's `> [!WARNING]` alerts,
    `<details>`, and Pandoc's `::: column` and `[text]{.red}`.
  - **Experiments**: aim, setup, samples and lot numbers, steps, results
    and a summary.
    **Start experiment** (beside the status) and **Finished** stamp the
    times; running ones are listed at the top of the sidebar.
  - **Sign** a page when it should be the record of your work (your
    choice, page by page): you confirm who you are, its exact text is
    fingerprinted and kept, any live experiment in it is frozen, and it is
    locked (**Sign and lock**). A lab mate can **Witness** it; to change
    it, its owner gives a reason and **Open to amend**, and the reason stays
    in the record with every signature. A signed page can't be deleted,
    nor can a topic holding one: move the page to another topic first.
  - **Colony experiment** (`/experiment`) shows an experiment on any of
    your animals in the page: its manipulations, the reagent and lot each
    day used (marked *(expired)* when the lot was past its expiry), when
    each was done and by whom, the amount each animal got, and its readout as a table and a
    chart (body weight in grams or % of the first, manipulation days
    marked), kept up to date. An experiment with other measures (an ELISA
    a plate filled) has a button for each beside the main readout; the one
    you pick is kept with the block. The block is in the app's language.
    **Freeze a copy** keeps what it shows at that moment in the page. On
    the experiment itself, **Add to notebook** makes your notebook page
    for it with that block already in.
  - **Reading notes** for papers: authors, journal, year, DOI, a link and a
    **Zotero** link as rows under the title. Paste a DOI, a link, or an
    item copied from Zotero (BibTeX, RIS or CSL JSON: set Zotero's Quick
    Copy to one of them) into **Fill in**, or into **Paper** in New page,
    and they are filled in, title too; a DOI alone is looked up at Crossref.
    A DOI already in your Reading is named, with a link, before a second
    note of it is made.
    **Open in Zotero** opens the item in Zotero. Give the note a **cover**
    (a figure from the paper, uploaded or picked from the page's own
    pictures). Keep the paper itself with its note: **Add PDF** on the
    **PDF** row, or drop the file on it; its name opens it, and whoever may
    open the note may open the PDF. **Reading** in the notebook's sidebar
    lists every paper and talk you can open as cards with their covers (a
    **PDF** mark on those whose PDF is kept), or as every picture in them,
    to find a paper by a figure you remember; **With a PDF** and **Without
    a PDF** narrow it, and search reads titles, authors, journals, DOIs,
    tags and picture captions, and the words inside the PDFs: a paper found
    there shows the sentence and its page, and opens its PDF at that page.
    The notebook's own search finds papers by their PDFs too. A scanned PDF
    (pictures of pages) says on its note that its words can't be searched.
    **Ask this paper** beside the PDF asks the AI panel about it, and
    **Papers about this** on a protocol or an experiment finds the papers
    in your Reading about it; the AI (and any connected assistant, with
    `search_papers` and `read_paper`) reads a paper's Methods or pages and
    gives each number with its quote and page. **Draft a protocol** turns a
    paper's Methods into a protocol to approve, each step over the sentence
    it came from and the paper cited, with what the paper leaves out left
    blank; BioManager checks each quote against the paper before you
    approve. **Compare with a paper** sets a protocol beside the paper it
    cites, difference by difference.
  - **Cite a paper** in any page with `[@` or `/cite`: it goes in as
    *(Schultz et al., 1997)*, from the paper note's authors and year (a Chinese
    name whole, *(王小明 等, 2024)*), and
    opens the note when clicked; the note lists the pages citing it.
    `/references` adds a **References** block listing every paper the page
    cites, kept up to date.
  - **Paper notes straight from Zotero**: **Zotero** on the Reading page
    takes a read-only API key from zotero.org, then which library (yours
    or a lab group's), which collection (or all of it) and which topic.
    Each paper you add there becomes a paper note, with its authors,
    journal, year, DOI, abstract, tags and **Open in Zotero** link filled
    in, the next time you open the notebook (it looks at most every five
    minutes; **Check now** looks at once). A paper gets one note, ever,
    and the papers already there are left out unless you ask for them.
    The paper's PDF comes too, into the note's **Paper** slot (from
    Zotero's own storage; **Bring PDFs** turns it off), and the highlights
    and comments you make in Zotero's PDF reader are added under
    **Highlights** in the note, with their page numbers, as you make them.
    Zotero has to sync to zotero.org, and BioManager has to reach it.
  - **Protocols** with numbered versions. **Start experiment**
    copies the steps as a checklist and records which version was followed.
    An AI assistant can write up a run the same way, from your notes or
    captures, with the capture's files (an instrument's export, a gel
    photo) kept in the page: its *Write up a run from its data* command
    also records the readouts on the experiment and the samples taken.
    **Protocols** in the notebook's sidebar opens the lab's protocols as a
    page of their own, as cards with a sketch of their steps and their
    version: search them, open one to read or change it, make one with
    **New protocol**, and sort them into **folders**. A protocol started
    anywhere in the notebook is kept there; protocol pages kept in a
    topic, and pages tagged *#protocol*, are listed with **Move to
    Protocols**, and the calendar's protocol timelines are there to start
    or edit. Folders: **New folder**,
    then drag a protocol onto it, or pick its folder on the card or in the
    protocol's own bar. Each folder has an icon you pick when you make it;
    **Edit folder** changes its name or icon. Folders are the lab's, shared
    by everyone. Below
    them are a dozen common protocols built in (genotyping, perfusion,
    immunofluorescence, western, BCA, transformation, miniprep, TRIzol,
    qPCR, passaging, tamoxifen), to read and **Copy** into one of your own.
    In a page, `/protocol` opens the same protocols beside it, folder by
    folder, to insert one as a checklist.
    **Run the checklist step by step** (▶) goes through it at the bench one step at a time
    in large type: each tick gets the time, a deviation is written under the
    page's Deviations heading, and what is written for a step is shown with
    it as it reads in the page: its sub-bullets and notes, and the table,
    picture, callout or calculator under it (the master mix for that step,
    say), up to the next step or heading.
  - **Data sheets**: paste from Excel or import a CSV, add formula columns
    (`=B/mean(B)*100`), and get a bar, dot, box, scatter or line plot with
    SEM or SD error bars, a fitted line, and a t-test, Mann–Whitney or ANOVA
    (Holm-corrected pairs) with significance stars. Plots download as SVG or
    PNG. A log pasted with its headers (time down the first column and
    readings beside it, such as a reactor's temperature and pressure) is
    drawn as a line over time; **Y** picks which reading.
  - **Plate reader and qPCR**: paste readings onto a 6- to 384-well
    heatmap, mark blanks, standards and samples, and read concentrations off
    the standard curve; paste Ct values and get ΔΔCt fold changes.
  - **Buffer recipes**: final volume and concentrations in, grams and
    millilitres to add out (from molecular weight or a stock); change the
    volume and every amount follows. Common buffers are built in; the lab's
    own are saved to a shared library. **Recipes** in the notebook's
    sidebar opens that library, each recipe a card with its volume, pH and
    what goes in it: open a recipe to change it, make one with
    **New recipe**, sort them into folders as protocols are, and **Save a
    copy** of a built-in one to make it yours. **New recipe** asks whether
    it is made **By volume** (a buffer or medium) or **By mass** (a
    formulation of chemicals, which opens as a Formulation does).
    **Load from library** in a recipe block lists the buffer recipes by
    folder.
  - **Formulations** (`/formulation`): what goes into a reaction or a batch,
    by mass. Type a chemical's name, abbreviation or CAS number and pick it
    from the lab's **Chemicals** database; its molecular weight, purity,
    density and lot come with it. Type what you weigh and get the moles;
    or mark one row as the basis and give the others in equivalents, and
    the mass to weigh follows. Each row shows its weight %, a liquid its
    volume, and the chemical lists the page under **Used in notebook
    pages**. A by-product given off (the water of a condensation) is a
    negative mass, and the total is then the net, what the batch weighs;
    **Make** scales every row to a new total. **Load from library** (or
    the formulation's name, typed at the top) brings in one of the lab's
    as a copy to change: the block says *Based on PET*, and *(changed)*
    once it is. **Save to library** keeps one there.
  - **Samples** (`/samples`): what an experiment made, stored in one of
    the lab's Samples databases: a Sample ID (left empty, named after its
    type, T3), a name (in a column you pick, or Notes) and a type per row.
    **Store** adds them with the page as their source; each row then links
    to its record, and the sample lists the page under **Used in notebook
    pages**.
  - **Calculators**: dilution (C₁V₁ = C₂V₂), molarity, master mix, serial
    dilution, ligation insert, cell counting and seeding, agarose gel,
    DNA/RNA concentration and copy number, and protein concentration from
    A₂₈₀ (µM and mg/mL, with ε and MW worked out from a pasted sequence).
  - **Templates**: ••• → **Save as template** keeps the page's type (an
    Experiment template makes Experiments) and lists it under **Start
    from** when someone makes a page of that kind. **Structure only** keeps the
    headings, steps and table headers and leaves out the results, ticks,
    readings, pictures and the writing under Results, Observations or
    Conclusion; **Who can use it** is you, the whole lab or a project
    group. An AI assistant can make one too, from what you describe or
    from a page's layout.
  - **Timers**: every duration written in a step ("incubate 30 min") gets a
    ⏱ button, named from the step's words; timers keep running across pages and ring, vibrate and notify
    when they end.
  - **Daily log**: *Today* at the foot of the sidebar, **Today's log** on
    Home, or **Daily log** in New page opens the day's page (one a day, in
    Inbox); each quick entry is added with the time. Its Plan starts with
    what's on your calendar that day (events, to-dos, experiment and
    protocol steps, equipment booked) and the lines your last log left
    unticked. With **Open the notebook on each day’s log** ticked, the
    first time you open the notebook each day it makes that day's log and
    opens it.
  - **Meetings and seminars** (kept in the calendar: **New** beside
    **Meetings** in its side panel starts one): a rotation of who
    presents next, notes for each meeting (a notebook page shared with
    everyone in it), the coming meetings on the calendar, and action items (`- [ ] @name order primers, due
    2026-10-02`) sent to each person's to-dos, from any page with ⋯ →
    **Send @name tasks as to-dos**. A **Seminar** page keeps the speaker
    and their affiliation under its title and is listed in **Reading**
    beside the papers.
  - **Markdown, plus**: tables, checklists, code, equations in LaTeX
    (`$…$` inline or an equation block), Mermaid diagrams (flowcharts,
    sequence, Gantt timelines) and mind maps from an indented list. Edit
    the page as Markdown, download it as `.md`, or import `.md` files.
  - **Pictures and files**: paste, drop, or take a photo on the phone.
    They open only for the people who can open the page.
  - **Working together**: share a page, or a whole topic with the topics
    inside it, to read or to edit, with lab mates, the whole lab or a
    project group; a shared topic lists under **Shared with me** with its
    owner's name, and pages added to it later are shared too. Editors write in it at the same time
    and see each other's cursors. Comments sit on a passage of text, and
    an `@name` tells that person, as it does in any record's notes (a
    reagent, an order, a plasmid, a cage). Point at a linked record for its
    details; **↗** (or ⌘/Ctrl-click) opens it in a new BioManager tab.
    Anyone can turn these notebook notices off under **Settings →
    Notifications**.
  - **Version history**: every editing session is kept, compared line by
    line with the page now, and any version can be restored.
  - **Tags and search** across every page you own or that is shared with
    you, by words, kind, status, tag and date.
- **Utilities** — bench calculators and reference tables, found by a
  search that knows the bench's words (c1v1, nanodrop, × g, 稀释, a
  chemical's name), or a sum typed in it (10 mM to 50 µM in 1 mL,
  4000 rpm) answered on the spot, with the tools you pin (and their last
  answer) and opened last on top and the rest as tiles by kind. Each opens on a worked example and answers as you
  type: solutions (make a solution by molarity, percent, from a
  concentrate such as 37 % HCl or in another hydrate; C₁V₁ dilutions, also
  between mg/mL and µM; serial dilutions; buffers at a pH, with what to
  weigh and the acid or base to titrate with), DNA and cloning (A₂₆₀,
  ng ↔ pmol ↔ copies, primer Tm with annealing and extension, restriction
  digests, ligation, HiFi/Gibson, agarose gels), PCR and qPCR (master mixes,
  ΔΔCt from a pasted table of Cts, efficiency, equal RNA input), protein
  (A₂₈₀ with ε from the sequence, BCA/Bradford curves with replicates,
  equal loading, SDS-PAGE from the usual stocks or the lab's own,
  concentrating and dialysis), cell culture
  (counts, seeding, splitting for a day, drug and vehicle including a
  constant-DMSO dose series, transfection and lentivirus packaging, MOI
  and titer, freezing), bacteria (OD₆₀₀, antibiotics, pouring plates), and
  rpm ↔ × g from the lab's saved rotors, a dosing sheet for a list of
  animals and group sizes. Reference tables for plates and flasks, buffer
  pKa, stocks and how they keep, agarose %, DNA ladders, concentrated
  reagents and molecular weights (the lab's own first, from its Chemicals
  database by name or abbreviation).
  A lab can add its own tools too: inputs and answers worked out by
  formulas (`culture * want / (stock - want)`), made on the page and
  shared with everyone; the maker or an admin changes them.

<p align="center">
  <img src="docs/screenshots/utilities.webp" alt="Utilities: the search, pinned tools with their last answers, and every calculator as a tile by kind" width="100%">
</p>

<p align="center">
  <img src="docs/screenshots/calendar.webp" alt="A month calendar with experiments, meetings, weaning and genotyping dates" width="100%">
</p>

---

## ✨ Features across the app

<table>
  <tr>
    <td width="50%" valign="top">
      <h4>☀️ A home page that tells you what to do</h4>
      A <b>Daily brief</b> says the day: today's work by name, what is
      overdue, animals that may need a look, unread notices, and <b>Plan
      my day</b> to open the calendar's day. Below it, built from the databases your lab keeps, in the sidebar's order:
      a count for each database, then each one's own cards — <i>Animals
      that may need a look</i> (below), mice older
      than 30 weeks, upcoming weanings and the genotyping queue for the
      colony, zebrafish tanks to return, recent plasmids, and a card of
      its own for each fly, worm or other animal database with what is
      due — then expiring stock and recent orders.
      Three views, tabs under the greeting (Home opens on the last one
      chosen), each person's own: <b>Overview</b>
      cards, <b>Timeline</b> (the coming weeks on one row of days, a row
      per kind of work) and <b>By place</b> (your racks from above, with
      the jobs numbered in the order you'd walk the room).
      Overview opens with panels of glass: the <b>Daily brief</b> (Monday to
      Sunday, a dot under each day for each kind of work due, and today's
      list, your to-dos among it), the colony in a number, <b>Needs a look</b>, <b>For you</b>,
      <b>Your databases</b> (a tile each, with its count) and the
      notebook's latest pages; the cards follow.
      The cards go two or three across as the window has room.
      <b>Customize</b> opens a small map of Overview: drag the cards
      into your order, make one wide, take one off or add one (bookings
      and the calculators you opened last start off), and
      choose which counts it shows.
      <br><br><b>Animals that may need a look</b> says what the records
      show, never a diagnosis: a living mouse whose latest weight is 15%
      or more below its peak of the last 30 days, or below its first
      weight in an experiment (the lab sets the percentage in
      <b>Settings → General → Weight loss to flag</b>); notes on a mouse,
      tank or fish changed in the last 14 days that use a welfare word
      (hunched, lethargic, not eating, wound, 弓背, 消瘦…, with the line
      itself); mice in an experiment measuring body weight not weighed for
      longer than its regimen allows (7 days if it plans no weighing
      days); and mice whose status and experiments disagree. A member sees
      their own animals and experiments (<b>The lab</b> for the
      rest); animal care, facility managers and admins see the lab's.
    </td>
    <td width="50%" valign="top">
      <h4>📊 Spreadsheet-style editing</h4>
      Click a cell and type; it saves as you go. Every table sorts
      (numbers as numbers: cage 2 before cage 10), filters, exports to CSV
      and prints, and keeps your sort and filter
      (the filter also in its address, for a bookmark). <b>+ Filter</b>
      adds a chip for any column's value (<i>Sex: F</i>), and <b>Save
      view</b> keeps a search, its chips, a sort and the columns shown
      under a name, a tab above the sheet that follows you to any
      computer. <b>Inspector</b> shows the row you click in full beside
      the sheet, with arrows to the row above or below, a mouse's or
      cage's rack drawn with its place lit, and a History tab of the
      record's changes, and
      the initials of anyone else with the sheet open show beside the
      views. Drag a column's
      heading to put the columns you need first (or use the arrows under
      <b>Columns</b>); your order is kept, and an admin sets the lab's
      starting order in <b>Configure</b>. The page scrolls,
      not the table: its search and buttons stay at the top of the window
      and its count at the bottom, with <b>New</b> at the bottom left, which
      adds an empty row at the end to type in (a strain, fish, line, plasmid
      or order needs a name or a tank first, so its sheet has only the
      <b>New</b> at the top, which opens its form). Years of history stay quick:
      mice that died, cages emptied, tubes used up and vials discarded
      more than 90 days ago wait behind <b>Show them</b> at the top of
      the sheet, and are still found by search and in every export. A
      sheet of a thousand rows opens in two or three seconds: the browser
      draws the page you see first, and the rest as you turn to it. A
      sheet of more than 100 entries (an inventory, the mice, cages,
      litters, fish tanks, vials) is paged by the server: it opens with its first page
      and fetches each other page as you turn to it, while search, sorting,
      the chips and the count still cover every entry (<b>Print</b> fetches
      every row first). In
      Chrome, Edge, the Windows app and on Android a sheet's cells are drawn
      as text and become boxes and menus when you click, tap or Tab to them,
      which opens the sheet up to a third sooner.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>➕ Add many at once</h4>
      Describe one mouse and say how many (<code>4 females, 2 males</code>),
      or upload a CSV from the template (Excel's dates are read as
      written). You check an editable preview — IDs included — before
      anything is saved. <b>Fill down</b> (<kbd>Ctrl</kbd> + <kbd>D</kbd>)
      works as in a spreadsheet, and a column of readings pasted into a
      sheet cell fills the cells below (a Nanodrop block steps over the
      unit column, and says which rows it filled).
    </td>
    <td valign="top">
      <h4>↩️ Batch actions with undo</h4>
      Tick rows (shift-click for a range; <kbd>Esc</kbd> lets go) and a
      capsule of glass rises with the commonest actions and their keys —
      on the mouse sheet <b>Move to cage</b> <kbd>M</kbd>, <b>Set status</b>
      <kbd>S</kbd> and <b>Weigh</b> <kbd>W</kbd> (a weight for each) — and
      the rest under <b>•••</b>: <b>Set a field</b> (every column you can
      edit in the sheet, your own included; one the sheet can't set in one
      go is set row by row in place, with no reload), add them to an
      experiment, sac, retire or delete them. Records you may not change
      are skipped and counted. After any of these the page comes back
      where you were: the same page of the sheet, scrolled as it was.
      Every bulk action, an import included, can be <b>undone</b>: right
      away from the message that says it is done, or later from
      <b>Batch history</b> (in the account menu). If someone has edited those records since,
      BioManager says so first and offers <b>Undo anyway</b>, so their work
      is never lost without you knowing. So deleting the ticked rows (or
      a plasmid box, or an experiment's measure) doesn't ask first: its
      message has <b>Undo</b>. Deleting a notebook comment, a page
      template, a library folder or recipe, a meeting series, a card or list
      on the calendar's Board, a protocol, an instrument, a subscribed
      calendar or a plasmid's clone doesn't ask first either: the
      message's <b>Undo</b> puts it back.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>🗄️ Racks named your way</h4>
      <code>D7</code>, <code>4-7</code>, <code>7D</code>, <code>G12</code>
      or plain 1 to 80. Each rack keeps its own scheme, and a grid shows
      what is where. Change a rack's layout and it asks whether each cage
      keeps its position name or its cell.
    </td>
    <td valign="top">
      <h4>🔎 Search and tabs</h4>
      <kbd>⌘</kbd>/<kbd>Ctrl</kbd> + <kbd>K</kbd> searches everything.
      Every page opens as a tab you can reorder, <b>+</b> opens a new one
      on your start page, and your tabs are still there tomorrow.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>🕓 Full change history</h4>
      Every create, edit and delete is recorded with who and exactly what
      changed (<code>genotype: DBH-Cre → ∅</code>). Admins read it in the
      <b>Audit log</b>, from a button on <b>Batch history</b>.
    </td>
    <td valign="top">
      <h4>🔐 Sign-in options and reminders</h4>
      Sign in with Google, Microsoft or a password. If your server sends
      email, a daily digest lists what is overdue or coming up for each
      person (<b>Settings → Notifications → Daily email</b>).
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>💬 Feedback, kept in the lab</h4>
      <b>Send feedback</b>, under Help in the sidebar: say what went wrong, an idea or a
      question, from the page you're on. The lab's admins read it and mark
      it done. <b>Also send this to BioManager's makers</b> (ticked in the
      desktop app) sends it to them as well, with a way to reach you if
      you give one, never your name or the lab's records; or <b>Open as a
      GitHub issue</b>.
    </td>
    <td valign="top">
      <h4>📈 A usage report for a pilot</h4>
      Admins find a <b>Usage report</b> on the Feedback page: for each of
      the last eight weeks, how many people changed something and how many
      changes in each area — counts only, no names — to copy into an email.
      It also shows, word for word, the anonymous counts BioManager sends
      its makers once a day, with <b>Switch off</b>.
    </td>
  </tr>
  <tr>
    <td valign="top">
      <h4>🤖 Tell an AI assistant what you did</h4>
      Claude, ChatGPT, Cursor or another
      assistant you already use can connect to your lab (<b>Help → Connect
      an AI assistant</b>). Tell it what you did, in your words or with a
      photo of your notebook, and it sends one proposal: you <b>Approve</b>
      it whole in BioManager, or <b>Discard</b> it. It never changes
      anything itself, and an approved proposal can be undone like any batch.
      Add the <b>BioManager plugin</b> once (Claude, Codex, VS Code, Qwen Code,
      or download it for Claude, ChatGPT and Kimi Code) and "I want
      to change something in BioManager" is all you need to say.
      At the bench, a <b>Capture</b> (words, dictation or a photo) waits
      for it until later. It can also plan with you: breeding, animals per
      group, random groups, a whole experiment, worked out by BioManager
      from your own records; review the week; draft an experiment's
      methods with its ARRIVE checklist, the animal-use report for your
      annual review (animals per protocol, counted by BioManager), and a
      handover when someone leaves.
          <br><br>An <b>AI panel</b> inside the app: a button in the
      bottom-right corner opens it beside the page, answered by your own
      model: Claude Code, Codex, Gemini CLI or Qwen Code on your own
      subscription, your API key for Anthropic, OpenAI, Gemini, DeepSeek,
      Qwen, Kimi, GLM, Doubao or MiniMax, or a model on your computer or the
      lab's network (Ollama, LM Studio, vLLM). The desktop app keeps your
      models on your own computer, never on the lab's server, and asks
      them from there, also when it works on a lab server: several
      accounts in the order you choose, the next taking over when one is
      out of quota, with what each used. It outlines each record it reads on the page and sends changes
      as proposals, approved in the panel. Send it a photo of your notebook
      page, a spreadsheet or a file with your words (the + button, a drop
      or a paste; an iPhone's HEIC becomes a JPEG on the way) and it reads
      them into records. Before it suggests an experiment it reads every
      past one the lab ran, with its **Conclusion**, and names the one each
      choice comes from; it asks **Remember this?** when you tell it how you
      work, and Settings → AI lists what it remembers. On in every lab, with models in the
      lab only until an admin allows others; an admin can turn it off.
    </td>
    <td valign="top">
      <h4>↕️ Your sidebar, your order</h4>
      An admin drags a database up or down right in the sidebar, and the
      order is saved at once (or <b>All databases → Order in the
      sidebar</b>). It is the lab's order, the same for everyone, and Home
      and ⌘1–⌘9 follow it.
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <h4>📁 Projects and folders</h4>
      <b>Projects</b>, under Workspace in the sidebar, keeps experiments by
      the work they are for: a project (a grant, a paper, a line of work)
      holds folders named as you like (<i>Aim 1</i>, <i>Pilot</i>,
      <i>Reviewer requests</i>), and folders hold folders. Each experiment,
      on any database's animals, is in one folder; <b>New experiment</b> on a
      folder's page starts one there, and its page's <b>Folder</b> moves it,
      as does dragging its row onto a folder. Its animals, readings and
      notebook pages go with it. A folder's page adds up everything in it
      and below it: experiments, animals used, the notebook pages that show
      or link them, analyses (pages tagged <i>analysis</i>, such as a report
      sent back from BioAnalyst) and what the orders filed in it cost. It
      also has its notebook topic, where its files are kept, and a note on
      what it is for. The API lists them (<code>/api/v1/projects</code>) and
      finds experiments by folder (<code>?folder=</code>).
    </td>
  </tr>
</table>

### 📥 Coming from Excel

Every database has **Import from Excel**, under **•••** at the end of the
toolbar above its sheet: mice, fish, plasmids, fly and worm vials, any
organism database and every inventory.
Upload the workbook (.xlsx, any sheet), CSV or TSV you kept your records
in, as it is (up to 15 MB and 5,000 rows):

- **Columns are matched by meaning, not just by name.** *Position*,
  *Slot* and *Well* are the position; *DOB* and *Born* the date of birth;
  *Supplier* the vendor; *Cat. No.* the catalogue number. Where a name
  could mean two things the values decide: a *Location* of `A1`, `B2`…
  is a position in a box, one of `Freezer 2` is a location note. Chinese
  headers count too (*性别*, *出生日期*, *笼号*, *质粒名称*), in a CSV
  saved by Excel on a Chinese Windows as well. Each match says why it was
  made, and you can change any of them.
- **The database adjusts to your sheet.** A column BioManager doesn't have
  becomes a new column (text, number or date) in inventories and organism
  databases, if you may configure them, and a mouse sheet's columns are
  matched to the colony's own columns too. Anything else goes into each
  record's notes as `Header: value` (or **Leave out** skips it), so
  nothing is lost.
- **Must-have columns are filled in.** If your sheet has no owner, say who
  every row belongs to (you, by default); for plasmids and stock, whether
  every row is Personal or Lab common (or a *Lab common* column says so row
  by row).
- **Values are tidied.** Excel dates in any style (day or month first,
  decided per column and otherwise by the lab's date style in
  **Settings → General**, `12-May-26`,
  or a date number; a future date of birth is left blank and kept in the
  notes), `Male`/`m`/`♂`/`公` → `M`, your lab's own statuses, people by
  name, a plasmid's `152.6 ng/µl` as its concentration. A cell merged down
  over several rows (a *Cage #* typed once for its mice) counts for each;
  typed once with blank cells below instead, a cage, rack, box or tank
  column offers **Its blank cells take the value above them**, ticked
  (untick it if a blank means none). Cages the import makes belong to
  their mice's owner.
- **You see a preview first.** It runs through the same checks as the
  database's own dialogs and lists every row that would be skipped and why,
  by its row number in Excel. A *Total* line under the records is left out,
  and a mouse whose ID is taken (by the colony or an earlier row) gets the
  next free one, with the preview saying so. The import itself is one
  batch, so **Batch history** (in the account menu) can undo it.
- **Then renumber, if you like.** An inventory record's **#** follows the
  order its rows came in. **•••** → **Renumber** (for the inventory's
  creator or an admin) gives every record the number in its name (*B12*
  becomes #12, when every name has one, none twice and none missing; it
  names the records in the way) or numbers them in the order of a column
  (B2 before B10). It shows each # now and new first; notebook links
  (`@samples 12`) and orders put into stock follow, printed labels keep the
  old # (their QR code still opens the record), and it is one batch to undo.

### 📱 Cage cards that open on your phone

Print correctly sized cards and labels: **Cage cards** on the Cages tab,
**Tank labels** for zebrafish, **Labels** on a fly or worm database, and
**Labels** on ticked samples, reagents or any inventory's rows. Scan the QR code
with any phone camera at the rack and that cage opens, ready to edit —
nobody walks back to a computer to type an ID. On a phone every sheet row
becomes a card with its columns under their names, and rack grids get a
**Move** button: tap a cage, then where it goes.

- **On a phone**: Android has its own app (**BioManager-Android.apk** from
  the download page; **Scan** reads cage cards). On an iPhone or iPad, open
  the lab server in Safari and **Share → Add to Home Screen**: it opens
  full screen like an app, and the camera scans the cards. Huawei phones on
  HarmonyOS 4 and earlier run the Android app; on HarmonyOS 5, add the server
  to the home screen from the browser's menu. Phones reach a
  lab server, or a desktop that shares its lab on the network. A bar at the
  bottom of the screen holds **Home**, **Calendar**, **Databases**,
  **Notebook** and **Scan**, with **Search** beside it.

- **Label printers**: **Print on** chooses a sheet of cards for any
  printer, or a label printer's roll — Brother QL (62 × 29, 90 × 29,
  100 × 62 mm), Zebra (2 × 1, 3 × 1, 4 × 2, 4 × 2.5 in) or cryo-tube
  labels — and prints one label a page, typed to fit. Each person's
  choice is remembered.
- **What each label says**: for tubes, **On each label** chooses the
  fields (box, position, lot, a column such as concentration, the day
  printed…), remembered for each database, and **Two lines for long
  text** wraps a cryo label's name and place instead of cutting them.
- **Zebra**: **Download for Zebra (.zpl)** gives the labels in the
  printer's own language. Or an admin adds the Zebra's address once,
  under **Send labels straight to a Zebra on the network**, and **Send to
  Zebra** prints them straight away.

<table>
  <tr>
    <td width="62%" valign="top"><img src="docs/screenshots/cage-cards.webp" alt="Printable cage cards with owner, purpose, genotype and a QR code"></td>
    <td width="19%" valign="top"><img src="docs/screenshots/phone-cage.webp" alt="A cage opened on a phone after scanning its card"></td>
    <td width="19%" valign="top"><img src="docs/screenshots/phone-home.webp" alt="The home page on a phone"></td>
  </tr>
  <tr>
    <td align="center"><sub><b>Print</b> the cards</sub></td>
    <td align="center"><sub><b>Scan</b> one…</sub></td>
    <td align="center"><sub>…or check <b>Home</b></sub></td>
  </tr>
</table>

### 🌗 At home on a Mac, and in the dark

The interface follows Apple's Liquid Glass design, over a softly tinted
wallpaper: the sidebar, the row of tabs and each page's buttons float as
clear glass over the page, which scrolls beneath them; cards are a thicker
glass, and sheets and notebook pages the thickest, so the records stay as
easy to read as paper. Prefer no glass? **Settings → Appearance →
Style → Solid** gives white sheets on plain paper instead, and **Mono** black and
white, with colour kept for warnings; either is for you alone. On a Mac the desktop app has no title bar; its close,
minimise and zoom buttons sit at the top of the sidebar, followed, as in
Safari, by buttons to hide the sidebar, search everything, and go back and
forward. The sidebar starts narrow, a column of icons: hover one to see its
name, or hover a database to look inside it (how many records, what is due,
the latest ones) without leaving the page. There is a full
dark mode, following the system's setting, or always light or always dark
for whoever picks **Light** or **Dark** in **Settings → Appearance** (in the
desktop app, **View → Appearance** sets the window's too), and Reduce
Transparency, Increase Contrast and Reduce Motion are honoured. It works in any modern browser on
Windows and Linux too.

Text is set in Geist, which tells I, l and 1 apart in IDs and genotypes and
looks the same on every computer, with each system's own Chinese font.
**Settings → Appearance → Font** switches to Inter or the computer's font,
and **Text size** makes everything smaller or larger in the Mac app. Under
**Sheets and text**, **Row height** (Roomy, Regular or Compact) sets how many
rows fit on a screen, and **Between rows** whether rows are told apart by
divider lines, stripes, both or neither.

**Settings → Appearance** shows each choice as a small picture of the app:
**Automatic**, **Light** or **Dark**, then the **Style**, **Liquid Glass**,
**Solid** or **Mono** (black and white: black buttons, greys for the rest,
white buttons in the dark), then **Colour and app icon** and **Sheets and text**.

**Settings** is laid out like the Mac's System Settings: a list of panes
in a pane of glass, each with what it is set to now under its name
on the left and the chosen one beside it, its settings in grouped rows with
a short line on what each does. Your name at the top opens your profile, how
you sign in, and **Export my data**. Under **You**: **General** (language,
and the page you open on), **Appearance**, **Notifications** and **AI** (the
AI panel's models, what it knows about you, other assistants and API
tokens). Under **Lab**: **General** (name, time zone, dates, the colony's
days, lab icon), **Databases**, **People & access**, **Racks & boxes**,
**Backups & devices** and **Software update**. **Databases** is one list:
each database's switch, with **Configure** beside it. A
change is saved as it is made, and the search box at the top finds a
setting by name. Your **Short name** under Profile (up to 5
letters, THX) is what your round badge says, at the top right and on your
records; without one it shows your initials. The lab's panes hold its setup and its admin
pages: everyone sees them, admins change them (a lab pane says *Only admins
change these.* to everyone else). **Racks & boxes** shows how full each
rack and box is, and who may change it.

Each person can pick their own app icon in **Settings → Appearance**: a double helix,
mouse, zebrafish, *C. elegans*, *Drosophila*, cryobox, microtube or petri
dish, in one of eight colours (jade, ocean, indigo, wisteria, wild rose,
coral, amber and graphite) or in ink, black (white in the dark), on its
colour, on white or on black. It is drawn
as Apple's Liquid Glass icons are: flat shapes, a little of the ground
showing through, a thin light along the edges. The browser tab and the Mac
app's Dock show it, and the app's accent colour follows it. The top of the sidebar shows the lab's own
icon and name when an admin has chosen one in **Settings → General → Lab
icon** (a square PNG, JPEG or WebP picture); otherwise it shows yours.

### 🎁 The year in review

**Help → Year in review** shows a year of the lab as a few numbers: the
records added, a number for each kind (mice added, litters recorded,
plasmids added, plates read, notebook pages written, what went into each
inventory and each database the lab made), how busy each month was, the
busiest day and the longest run of days with something recorded. **You**
shows what you added yourself, and earlier years are an arrow away. In
December and January, Home says in one line that the year is ready.

Beside the numbers is a picture of them to share, in a lab meeting or
online: pick up to six numbers, leave the lab's name on or off, then **Save
picture**, **Copy**, or on a phone **Share picture**. The numbers come from
the change history, so a record deleted or undone afterwards is not counted.
The page counts records and never shows what is in them, a private database
is named only on its owner's own page, and the picture is made on your
computer: nothing leaves the lab unless you share it.

### 🌏 English or 中文

BioManager is in English and Simplified Chinese. It follows the language a
person's computer or browser asks for first (the desktop app, the computer's);
each person can choose for themselves in **Settings → General → Language**, which
changes as soon as they pick, or with the **中文 / English** switch on the
sign-in page, which stays their choice once they sign in. Every page is in both: each database, the calendar, the
notebook and experiments, Settings and the lab's panes in it, and the messages and
notifications, which reach each person in their own language. Names, notes
and everything people type stay as written, and so do exports, labels and the
API. The website has a Chinese version too, at [biomanager.org/zh](https://biomanager.org/zh/).

<table>
  <tr>
    <td width="50%"><img src="docs/screenshots/home.webp" alt="Home in light mode"></td>
    <td width="50%"><img src="docs/screenshots/home-dark.webp" alt="Home in dark mode"></td>
  </tr>
</table>

---

## 🚀 Ways to run it

```mermaid
flowchart TB
    subgraph one["💻 Desktop app"]
        direction LR
        A[You] --> B[BioManager.app] --> C[(SQLite on<br>your computer)]
    end
    subgraph lab["🏫 Lab server"]
        direction LR
        D[Lab members<br>laptops & phones] -- HTTPS --> E[BioManager] --> F[(PostgreSQL)]
        F -. nightly, tested .-> G[Backups]
    end
```

| | 💻 Desktop app | 🏫 Lab server | 🛠️ From source |
| --- | --- | --- | --- |
| **For** | one person, one computer | a whole lab, from any browser | developers |
| **Database** | SQLite, on your computer | PostgreSQL | SQLite (or PostgreSQL) |
| **Setup** | download and open | the desktop app sets it up for you (or Docker by hand) | Python 3.11+ and Node |
| **Backups** | `dbtool.py backup` | automatic, nightly, test-restored weekly, optional off-site copy | `dbtool.py backup` |
| **Phones & QR codes** | — only your computer, unless it shares its lab on the network | ✅ | on your local network |

> [!NOTE]
> Start on the desktop and move to a server later: **Set up a lab server**
> in the desktop app can bring this computer's records along (by hand,
> `scripts/migrate-to-postgres.py` carries an existing database across).

### 🔁 One lab, many devices

One device holds the lab's **master copy**; every other one works on it
through its address, so nothing is ever merged and nothing written in two
places is lost. **Settings → Backups & devices → Devices** says which device it is and lists
every computer linked to the lab:

- **A lab server** is the master copy unless an admin hands it on.
- **A desktop joins the lab as one of your devices** (**Open your lab**, or
  **Open the lab in this window**): you sign in as you do at the lab (or
  approve a code on a device already signed in), and its window works on the
  lab through the app, never the server's page itself. It keeps a daily
  copy, locked with the lab's key and its own. **Go → This Computer's
  BioManager** and **Go → Your Lab's BioManager** switch between the two.
- **A desktop can share its own lab on the network** (**Share this lab on
  the network**, admins): it becomes the master for every device on the same
  network (Wi-Fi or cable), which opens its address. The computer must
  stay on, and the connection isn't encrypted, so only on a network you
  trust.
- **An admin can hand the master copy to a linked desktop**
  (**Make it the master**, for a computer with an admin's key, open, on the
  same version). It takes a last copy, keeps its own data as a backup,
  and shares the lab on its network; the old master turns read only and
  sends everyone there. **Give the master copy back** returns it, with
  everything changed meanwhile. Sign-ins to other services (Google
  Calendar) are not carried along and are connected again.

Every computer, phone and browser you are signed in on is one of **Your
devices** (**Settings → Backups & devices**): rename one, or **Sign out**
one (a lost phone) without changing your password. Admins see everyone's.

### 📴 Working offline in the facility

Animal facilities often have no signal. The Android app and the desktop app
keep a copy of what you need there (the colony's racks, cages, mice, litters
and recent weights, your to-dos for two weeks, vials and tanks, as you may
see them), refreshed when they open, when the network comes back and every
15 minutes on a phone, 5 on the desktop; **Get ready for the facility** (hold the Scan button) takes a
fresh one. When the server can't be reached, the app shows offline screens
instead of an error: find a cage by its ID or card, or scan it, and **Record
a weight**, **Died**, **Move**, **Note**, **Litter born**, **Genotyping**,
**Wean**, tick a to-do, flip or discard a vial. A Breeding cage lists each
litter not yet weaned, and Litter born, Genotyping and Wean ask which, as the
pages do. Each shows at once, marked *waiting*. Back in signal the changes reach the lab in the order you made
them, through the pages' own rules, as you. One that clashes with a change
made meanwhile (the same field, set to something else) waits under **Needs
your decision** (**Keep mine**, **Keep theirs**, **Edit**); a different
field is kept along with yours; one the lab refuses is listed with the
reason. If the lab's server moves to a new address, **Sent → Change server**
on the offline screens follows it, and what waits goes there too.

### 📒 A lab on the phone, no server

A lab with no server can keep its records on a phone instead. On the phone
app's first screen, **Start a lab on this phone** (**Open this phone's
lab** once there is one) makes a lab that lives only on that phone and is
sent nowhere. It is the offline screens with more you can do: **New rack**,
**New cage** (number, purpose, owner, rack and position), **New mouse**,
**Set up mating**, **Edit**, **Retire** an empty cage, and on a Breeding
cage **Litter born**, **Genotyping** (how many males and females: the pups
become numbered mice) and **Wean**, which moves the males and the females
to the cages you name, new or existing, and refuses pups younger than P18
unless **Wean early** is ticked. **To-dos** lists the litters due for
weaning and genotyping (day 21 and 28 unless you change them) beside your
own to-dos. **Settings** names the lab and chooses what it keeps (mice,
zebrafish, flies, worms), with **New tank**, **New fly vial** and **New
worm plate** on their tabs. A phone lab leaves by **Export sheets**: mice,
cages, litters, weights, fish and vials as CSV files that the desktop
app's **Import from Excel** reads, to move the lab to a computer or a
server; **Back up** and **Restore** keep and put back the whole lab as one
file. **Connect to a lab server** switches the app to a server and keeps
the phone's lab to come back to. A phone lab is its own lab: it is never
merged with a server's.

---

## 🏁 Getting started

### 💻 Desktop app

1. Download BioManager for your system from the
   [**BioManager website**](https://biomanager.org/download.html),
   or build it yourself (below).
2. **macOS:** open the download and drag BioManager into Applications.
   The first time, macOS won't open it: choose **Done**, then
   **System Settings → Privacy & Security → Open Anyway** (before macOS 15,
   right-clicking the app and choosing **Open** is enough). **Windows:**
   extract the zip, open the BioManager folder and run `BioManager.exe`;
   at the warning choose **More info → Run anyway**. **Linux:** mark
   `BioManager-Linux.AppImage` executable and open it. The apps aren't
   signed by Apple or Microsoft, so the system asks once per version.
3. It asks whether your lab already uses BioManager. **Yes, open my lab**
   takes the lab's address, then your sign-in, and joins the lab as one of
   your devices; nothing is made on the computer. **No, start a new lab** names the new lab, asks where it
   lives, and makes your account its admin; then answer the short setup
   survey: tick what your lab keeps, and BioManager creates just those
   databases, with racks and incubators to match, and shows the address
   people join at. Home then shows a **Getting started** list of first
   steps. Before moving a
   real colony in, the guide's
   [*Try it first*](https://biomanager.org/guide/try-it-first.html) walks
   through a practice rack, a litter and its weaning date, then throws it
   away.

On a Mac the app has a full menu bar: **File** (New Tab ⌘T, Close Tab
⌘W, Export This Sheet ⇧⌘E, Print ⌘P), **Edit** (the usual editing
commands and Search BioManager ⌘K), **View** (Reload ⌘R, zoom, Light or
Dark whatever the system uses, Full Screen), **Go** (Back ⌘[, Forward ⌘],
Home ⇧⌘H, next and previous tab ⇧⌘] ⇧⌘[, and everything in your sidebar,
the databases on ⌘1 to ⌘9), **Window** and **Help** (the user guide,
keyboard shortcuts, what's new, report a problem). **Settings…** is ⌘,.
On Windows and Linux the same destinations are in File, Go and Help.

**Check for Updates…** (in the BioManager menu, or Help on Windows and
Linux) asks GitHub for the latest release and, if it is newer, shows
what's new. **Install and Restart** downloads it, checks it against the
checksum GitHub publishes, and swaps it in as the app quits (the old one
is kept until the new one opens); where it can't (the Linux .tar.gz, a
folder it can't write to), it opens the download in your browser. The
app also checks by itself, at most once a day; turn that off with
**Check for Updates Automatically**. The check sends nothing but the app's
version.

A **lab server** looks for a new version once a day and tells its admins
(a notification, and **Settings → Software update**, with
what's new and a link to the release notes). **Update now** there takes a
backup, downloads the new version, checks it against the checksum GitHub
publishes, installs it and restarts the server; BioManager is away for a
minute or two and the page comes back on the new version. It needs the
server's helpers installed once (`sudo host/install.sh`, which every set-up
route runs); without them the pane says so, and the runbook's "Updating
the app" does the same by hand. The check sends only the server's version;
turn it off there, or for the server with `BIOMANAGER_UPDATE_CHECK=0`. The
phone apps open the server, so they are always on its version.

After an update (the desktop app's, or the lab server's), the first page
each person opens shows a short **What's new**: what is new, what works
differently and what was fixed, with a link to the full release notes.
**Got it** closes it for good; **Help → What's new** opens it again.

The window keeps you signed in and keeps your tabs from one launch to
the next, as a browser does.

On Windows the window is Microsoft Edge WebView2, which Windows 11 has. A
Windows 10 PC without it gets an offer to download it from Microsoft, and
BioManager opens in the web browser meanwhile (leave its message open while
you use it); once it is installed, BioManager opens in its own window again.

Your data lives outside the app, so updating or reinstalling never
touches it:

| System | Data folder |
| --- | --- |
| macOS | `~/Library/Application Support/Biomanager/` |
| Windows | `%APPDATA%\Biomanager\` |
| Linux | `~/.local/share/Biomanager/` |

<details>
<summary><b>Build the desktop app yourself</b></summary>

```bash
./scripts/build-desktop.sh
open dist/BioManager.app
```

This produces `dist/BioManager.app` on macOS, or `dist/BioManager/` on
Windows and Linux.
</details>

### 🏫 Lab server

**The easy way: let the desktop app do it.** In the desktop app, choose
**Set up a lab server** (when you start a new lab, or in **Settings → Backups &
devices**) and say where it should run:

- a cloud server reached privately over **Tailscale** (recommended; Oracle's
  free tier is enough), or one with the lab's **own web address**;
- a **university or department server**;
- a **Linux computer in the lab** (a NAS with Docker, such as one running
  fnOS, will do), or **this computer** if it has Docker.

It signs in over SSH with your key, or with the account's password if
you have no key (as on a NAS: under **SSH key**, choose **No key: sign in
with a password**), and asks for a password for sudo too when the account
needs one; passwords are used for that one run and never saved. It
installs Docker (and Tailscale) if needed, downloads the release's server
bundle, writes its settings with a fresh database password, can bring the
desktop app's records along, starts it (on ports 80 and 443, or others it
finds free when the machine already uses those, as a NAS's own web pages
often do), sets up alerts and backups, and checks that it answers. Every
step and every command is shown before and while it runs; at the end you
get the address and the setup code for the admin account.

**A lab already in the desktop app** goes to a new server whole: in the
desktop app, **Settings → Backups & devices → Devices → Move this lab to a server**, with the
server's address and setup code. Records, accounts and uploaded files go
there; the desktop then opens the server and keeps a daily copy, and its
own lab stays as it was, read only (**Use this computer's own lab again**
brings it back). A server it can't reach takes the lab as a file instead:
**Save the whole lab** on the desktop, then **Bring a lab from the desktop
app** on the server's *This server has no lab yet* page. To start a
server's lab over, `deploy/RUNBOOK.md` has a script that sets the lab
aside (and puts it back).

**By hand:** the supported setup is the Docker stack in [`deploy/`](deploy/README.md):
HTTPS, PostgreSQL, and a backup service that dumps the database every
night, checks each dump and test-restores one every week.

```bash
git clone <this repository> biomanager && cd biomanager/deploy
cp .env.example .env && chmod 600 .env     # set DOMAIN, POSTGRES_PASSWORD, TZ
host/ports.sh                              # 80 and 443, or free ones if those are taken
docker compose up -d --build
docker compose logs app | grep "setup code"
```

Open `https://<your domain>/register` (with the port, such as `:4443`, if
`host/ports.sh` chose other ones) and create the first account with the
**setup code** from the log. That account is the admin; signing in, it
answers four questions about the lab, and BioManager sets itself up to
match.

> [!IMPORTANT]
> Keep the server off the open internet: on the campus network, a VPN, or
> a private network such as Tailscale — `deploy/README.md` walks through
> it. [`deploy/RUNBOOK.md`](deploy/RUNBOOK.md) covers what to do when
> something goes wrong.

<details>
<summary><b>🛠️ Run from source</b></summary>

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
(cd frontend && npm install && npm run build:css)
PORT=5055 python run.py
```

Open <http://127.0.0.1:5055> (on macOS, AirPlay holds port 5000). The
first account needs the setup code printed in the terminal.

Want something to click around in? `python scripts/demo-data.py
/tmp/biomanager-demo` builds a made-up lab — the one in these
screenshots — and `BIOMANAGER_DATA_DIR=/tmp/biomanager-demo python run.py`
opens it.
</details>

---

## 📆 A first week with BioManager

A walk-through for a mouse colony. The other modules work the same way.

<table>
  <tr>
    <td valign="top" width="25%">
      <h4>Day 1 · Set up</h4>
      <ol>
        <li>Sign in as the admin; approve colleagues in <b>Settings → People &amp; access</b>.</li>
        <li><b>Mouse colony → Cages → Rack grid → New rack</b>, labelled like the stickers on your real racks.</li>
        <li>Add your lines under <b>Strains</b>.</li>
      </ol>
    </td>
    <td valign="top" width="25%">
      <h4>Day 2 · Bring the mice in</h4>
      <ol>
        <li><b>Mice → ••• → Import from Excel</b>: upload your old spreadsheet as it is and check how its columns were matched.</li>
        <li>Or <b>Mice → Add many</b>: describe a group of new mice.</li>
        <li>Check the preview; <b>Fill down</b>, <b>Skip</b>, then save.</li>
        <li>Give each cage a purpose and a rack position.</li>
      </ol>
    </td>
    <td valign="top" width="25%">
      <h4>Day 3 · Label the rack</h4>
      <ol>
        <li><b>Cages → Cage cards → Print.</b></li>
        <li>One card per cage.</li>
        <li>From now on, on a lab server, a phone camera opens any cage.</li>
      </ol>
    </td>
    <td valign="top" width="25%">
      <h4>Every day after</h4>
      <ol>
        <li>Open <b>Home</b>: weanings, genotyping, old breeders, low stock.</li>
        <li>Click an item to go straight to it.</li>
      </ol>
    </td>
  </tr>
</table>

<details>
<summary><b>🍼 When a litter is born</b></summary>

Open the breeding cage, choose **Litter born** and confirm the date of birth
(today unless you change it). The weaning and
genotyping dates appear on Home and the calendar when they come due. At
weaning, add the pups with **Add many** and move them to their new cages.
If the cage's last litter isn't weaned yet, say whether this is
**Another litter** (both are kept, each with its own dates) or
**Correct the date**.
</details>

<details>
<summary><b>🧪 When an experiment starts</b></summary>

Tick the mice on **Mice** (shift-click selects a range). In the bar that
rises from the bottom, choose **Add to experiment** and name the treatment
group. On the experiment, list each injection, challenge or weighing day
under **Regimen**, then **Record manipulation** as each is done: a dose
per body weight is worked out from each animal's latest weight. **Add to
notebook** puts all of it in a notebook page.
</details>

<details>
<summary><b>↩️ When you make a mistake</b></summary>

Open **Batch history** (in the account menu) and undo the bulk action. For a single
edit, the change history shows what the value used to be.
</details>

<details>
<summary><b>🦎 When you need a new kind of database</b></summary>

Choose **Add database**, pick a preset (Drosophila, C. elegans, zebrafish,
mouse, plants, field crops) or start blank, name things your way and choose
what it needs to track.
</details>

<details>
<summary><b>⌨️ Keyboard shortcuts</b></summary>

| Keys | Does |
| --- | --- |
| <kbd>⌘/Ctrl</kbd> + <kbd>K</kbd> | Search everything, go to any place in the sidebar, or ask the user guide |
| <kbd>⌘/Ctrl</kbd> + <kbd>B</kbd> | Show or hide the sidebar |
| <kbd>Alt</kbd> + <kbd>1</kbd>…<kbd>9</kbd> | Switch to tab 1 to 9 |
| <kbd>Alt</kbd> + <kbd>←</kbd> / <kbd>→</kbd> | Previous / next tab |
| <kbd>Alt</kbd> + <kbd>W</kbd> | Close the current tab |
| Middle-click a tab | Close it |
| <kbd>Shift</kbd>-click a row | Select a range |
| <kbd>⌘/Ctrl</kbd> + <kbd>D</kbd> | Fill down, in the mice's **Add many** preview |
| <kbd>Esc</kbd> | Close a menu or dialog |
</details>

---

## 👥 Accounts, permissions and privacy

- **The first page is the lab's sign-in**: its name and what it keeps on
  one side, the form on the other. **Remember me on this computer** offers
  the account by name next time. **Ask to join** sends a new person's
  request to every admin, and their page changes the moment one approves;
  a visitor enters a **guest code**, or, without one, asks the lab's
  admins for one (a notification to each of them, as **Forgot your
  password?** is). Before there is any account, it starts a lab instead:
  on a server it says it has no lab yet; the desktop app first asks
  whether the lab already has a BioManager to open.
- **The first account is the admin.** On a server it needs the setup code,
  so nobody else on the network can claim it first.
- **New sign-ups wait for an admin's approval**, under **Waiting to join**
  in **Settings → People & access**; **Approve** lets them in.
- **A lab nobody can sign in to on the desktop app** (the admin's password
  lost, or someone else made the first account): **Start a new lab** on the
  sign-in page (or **Settings → General**, under Lab) sets it aside in the data folder
  under `old-labs`, deleting nothing, and the next start begins an empty
  lab whose first account is the admin. **Bring back a lab set aside**
  lists them and brings one back, setting the present lab aside in its
  place, so either step can be undone.
- **You edit what you own.** Your mice, cages and records are yours.
  **Shared cages and anything marked lab common belong to the whole lab.**
  A Breeder cage starts out shared; any other cage starts personal. Only a
  cage's owner or an admin shares it, makes it personal or gives it away.
  The same goes for everything with an owner, in every database: editing
  a shared breeder tank, a lab stock vial or a lab-common plasmid doesn't
  make it yours to give away (animal care may, for the animals, cages,
  tanks and vials they look after), and a new owner must be someone in
  the lab, picked from the list.
  Admins can change anything, and when a record isn't yours, BioManager
  says whose it is. **Settings → Racks & boxes** says
  who may change each rack, box and incubator.
- **Project groups.** Some of the lab working on one project can be a
  group (**Settings → People & access → Project groups**): an admin makes
  it, and an admin or the group's leads add and remove people; someone can
  be in several groups. Each person in a group is a **Lead**, a **Member**
  or **Can only view**, and the group's switches say what its members may
  do: edit what is shared with it, add and change records in its
  databases, edit each other's records there, edit its notebook pages,
  tick off its to-dos, and share their own things with it. They start as
  groups always worked. Wherever something can be shared with the lab, it can
  be shared with one of your groups instead: a cage, a breeder tank or a
  lab stock vial is then its members' to edit (as the group allows), as is a plasmid
  or reagent shared with it (everyone still sees them). A database made
  for a group is seen only by its members (and admins), a group's to-dos
  are on their calendars for any of them to tick off, and a notebook page
  or template can be shared with a group. The colony's **My groups** view
  shows the mice and cages of everyone in your groups. Deleting a group
  makes what was shared with it its owner's own again (a breeder tank or
  stock vial the lab's).
- **Roles for a facility** (Settings → People & access, the **···** beside someone): **Animal care**
  (technicians, vets) may change any lab's animals, cages, tanks and
  vials, but not other people's experiments, notebook pages or settings
  (their own they keep like a member); a **Facility
  manager** also runs the racks, rooms, incubators, water systems and
  databases' settings, but not accounts.
- **Sign in with your institution.** Besides Google and Microsoft, a
  server can offer the institution's own sign-in (any OpenID Connect
  provider: Okta, Keycloak, Azure AD, Shibboleth's OIDC plugin), or a
  university that only speaks SAML (InCommon, eduGAIN) through CILogon
  (deploy/README.md).
- **Everyone sees every lab database** — a census with holes is not a
  census. The **My colony / My groups / Shared / Everyone** switch filters
  the view without changing who may edit what.
- **The lab sees only what it uses.** On first sign-in the admin answers
  four questions: the lab's name, time zone and how dates are written;
  which databases it keeps; which functions it uses (the calendar, the
  notebook); and what members may do. Everyone then gets exactly those, in the sidebar and on their home
  page. **Settings → General** and **Databases** change it any time and
  switch things off (hidden, never deleted); **People & access** makes
  someone else an admin and says what members may do. Members see these
  panes too, read only.
- **Your own databases.** Anyone can add a database **just for them**, which
  only they and the admins see, or for one of their project groups, and
  share it with a group or the lab later. Admins add databases for the
  whole lab, and decide whether members may too.
- **Notifications.** The bell tells you when someone moves or gives you
  animals, picks from your breeders, records a genotype for yours, writes
  @you in a note or a notebook comment, or when an order you placed is
  ordered, received or cancelled; admins hear of each new order request.
  Once a day it also says how many animals may need a look (losing
  weight, not weighed in an experiment, notes with a welfare word): your
  own, or the lab's for animal care, facility managers and admins.
  Choose which kinds in **Settings → Notifications**. New members get a
  short welcome tour (**Help → Welcome tour** brings it back).
- **Guests.** An admin can let someone outside the lab in for a day to 30
  days with a **guest pass**: a one-time code instead of a password, an
  account (and any phone calendar link it made) that stops working when
  the pass ends, and nothing they can do
  to the lab's setup or other people's records. **New guest pass**, under
  Guests in **Settings → People & access**, makes one, and **End now**
  stops it early. From the internet, someone not signed in only ever sees
  the page for entering a code.
- **When someone leaves,** the admin hands their racks to someone else in
  **Settings → Racks & boxes**. **Set field → Owner** on
  each sheet puts their records in someone else's name, and **Disable the
  account** (the **···** beside them in **Settings → People & access**)
  closes it, with their apps, API tokens and AI assistant connections;
  their records and history stay. Resetting someone's password ends those
  too, and changing your own does unless you keep them. An AI assistant can write
  the handover first: everything in their name, by rack and box, with
  what is due on it in the next 30 days.
- **An API for scripts and instruments.** **Settings → AI**
  makes a token for R, a Python script, a balance or another tool; it
  reads the lab's records as JSON, or changes them, as you and with your
  permissions (*Read*, or *Read and change*; it can expire, and you or an
  admin can revoke it). Mice, cages, litters, strains, tanks and fish,
  plasmids, fly and worm vials, every inventory and every experiment can be
  read; a mouse's weights and fields, vials, inventory items and an
  experiment's readout can be written. A list refuses a filter it doesn't
  take, and names the ones it does. A plasmid comes with its box, position
  and the glycerol stocks that carry it, and its DNA sequence and map only
  when asked (`?sequence=1`); a litter names the cage its pups are in, and
  `/api/v1/litters?cage=88` lists a cage's litters. For tools that start from your
  own words, such as an AI assistant, it also finds the records a phrase
  means (`/api/v1/resolve`), lists what the lab calls things
  (`/api/v1/vocabulary`) and what is due (`/api/v1/due`), searches
  (`/api/v1/search`), reads a record's history and family tree, and works
  things out from the lab's own records, changing nothing: animals available,
  a breeding plan, random groups, animals per group, when stock runs out, the
  week's checks (with the animals that may need a look), an experiment's facts for its methods, a derived readout
  (a tumour volume, ΔΔCt, fold change) from raw measurements, a plate reader's or qPCR export read onto an
  experiment's plate layout (`/api/v1/experiments/<id>/plate`), the animals used
  per protocol over a year (`/api/v1/animal-use`) and everything one person
  looks after (`/api/v1/handover`: your own, or an admin's of anyone). A *Read and
  propose* token, meant for an AI assistant, changes nothing itself: it
  sends its changes as one proposal, which BioManager checks as its pages
  would and keeps under **Proposed changes** (in your account menu, with a notification) as one plain summary, with warnings
  for what else a change would do (a cage no longer shared with the lab, an
  item of that name already in stock). To fix what is there it changes it
  rather than adding another: a notebook page's title, kind, tags or text
  (all of it, or a few parts: a protocol's steps made a checklist for **Run**),
  with each change shown before and after and the old text kept in the
  page's **History**, never on a signed page or one someone has open; a
  protocol filed in a folder of **Protocols**; an inventory renumbered. It
  reads a page's current text first (`/api/v1/notebook/pages/<id>`). **Approve** makes every change at
  once, as one batch you can undo; **Discard** makes none; only you, signed
  in, can approve, or **Send back** with a reason for the assistant to
  correct: its corrected proposal takes the old one's place. **Connect an AI assistant**, at the top of the same
  pane, connects one (it is also under **Help**). Claude Code, Codex, Cursor,
  VS Code and Cherry Studio use BioManager's own MCP address (`/api/v1/mcp`),
  nothing to install: paste the page's message into the assistant and it sets
  itself up, or press **Add to Cursor**, **Add to VS Code** or **Add to Cherry
  Studio**, then you sign in in the browser (or use such a token); Claude
  Desktop runs `mcp/biomanager_mcp.py` from this repository
  (`mcp/README.md`). On a lab server that is on the internet, claude.ai,
  the Claude phone apps and ChatGPT add the same address as a custom
  connector and sign in with a one-time connection code. The **BioManager
  plugin** (`plugins/biomanager/`, added from the `gaspolymerase/biomanager`
  marketplace in Claude, Codex, VS Code or Qwen Code, or from each
  release's `BioManager-plugin-Kimi.zip` in Kimi Code) teaches an
  assistant how to work with BioManager, so nobody has to explain it first.
  Changes are in the change history
  under your name, marked with the token's name. The reference, with
  examples in curl, Python and R, is at `/api` on your BioManager
  (`/api/v1/openapi.json` for tools that read OpenAPI). **Members may make
  API tokens**, under **What members may do** in **Settings → People &
  access**, can keep them to admins.

  ```bash
  curl -H "Authorization: Bearer $BM_TOKEN" "https://your-server/api/v1/mice?alive=true"
  ```
- Passwords are at least 12 characters, repeated failed sign-ins are
  locked out, and changing a password (**Settings → Profile → Sign-in**)
  signs out every other session. A forgotten password is reset by an
  admin, from the **···** beside you in **Settings → People & access**.
- **Your data stays with you** — on your computer or your lab's server.
  None of it is sent anywhere unless you connect Google Calendar, put the
  calendar in your Mac's Calendar (which passes it to that account), Google
  or Microsoft sign-in, or reminder emails, or a tool you gave a token asks,
  or you leave **Also send this to BioManager's makers** ticked on a
  feedback note (then that note goes, with its page and version).
- **Anonymous counts, once a day.** BioManager is free; these counts are
  how its makers can show that labs rely on it and see which parts to
  improve first. Each installation sends one short message a day: the
  version, desktop app or server, the operating system and database, how
  many members and how many were active this week (as ranges: 1, 2–5,
  6–15, 16–50, 51+), which built-in functions are on and how many databases
  of each kind, and a random id for the installation. Never names, email
  addresses, anything anyone wrote, what your databases are called, or the
  computer's name or address. It goes to PostHog, which is asked not to
  work out where it came from. They are on unless an admin switches them
  off, in **Settings → General** (**Share anonymous counts with
  BioManager's makers**) or on the **Usage report** (**Help → Send
  feedback → Usage report**), which shows exactly what is sent; the setup
  survey says so. On a server, `BIOMANAGER_TELEMETRY=0` or
  `DO_NOT_TRACK=1` turns it off for good.

## 💾 Your data and backups

> [!WARNING]
> **Don't keep the database in a cloud-synced folder** (OneDrive, Dropbox,
> Google Drive, iCloud Drive). Syncing corrupts SQLite files. BioManager
> warns you at startup if it spots this.

**Save the whole lab** (**Settings → Backups & devices**, admins) puts every
record, account and uploaded file in one `.biomanager` file: a backup to
carry, and the way to bring the lab to another computer (a new desktop
app's first page: *Bring a lab file here*) or to a new server.

On a single computer, back up BioManager's data folder
(`~/Library/Application Support/Biomanager/` on a Mac,
`%APPDATA%\Biomanager\` on Windows, `~/.local/share/Biomanager/` on
Linux) with Time Machine or File History. To put a backup back, quit
BioManager, move `data/biomanager.db` aside and put the backup in its
place (the guide's
[*Restore a backup*](https://biomanager.org/guide/restore-a-backup.html)
says how). Running from source, `scripts/dbtool.py` does the same:

```bash
python scripts/dbtool.py check                      # where is it, is it healthy, is it at risk
python scripts/dbtool.py backup                     # a consistent snapshot; keeps the last 30
python scripts/dbtool.py relocate ~/BioManagerData  # move it somewhere safe
python scripts/dbtool.py restore <file>
```

**Upgrading is safe.** Before a new version changes a database an older
one made, it copies it (`backups/before-upgrade-….db` in the data folder;
the last ten are kept), and every release is tested opening a demo lab
made by each earlier release, with nothing lost. To go back, close
BioManager, put that copy in place of `data/biomanager.db` and open the
version it came from. A lab server takes a backup before every update.

A lab server backs itself up every night, checks every backup and
test-restores one every week, with an optional off-site copy and a nightly
copy on the admin's Mac. A desktop app that joins the lab keeps **a copy of
the lab** on that computer (**Settings → Backups & devices**; a computer that
shouldn't join can use a key from the server instead): checked when it
arrives, refreshed daily, the newest 14 kept, and loadable into a new server
if the old one is lost. Admins decide whether members may (guests never). An
admin's copy is the whole lab; a member's holds what they can see in the
app, without anyone's password, other people's private notebook pages,
personal databases, personal to-dos and events, or the Audit log.

**The lab's key** locks the server's backups, **Save the whole lab** files
and the copies on computers, so a file that leaks can't be read. The server
and its admins' desktop apps hold it and open these files for you. Its
**recovery key** (**Settings → Backups & devices → Lab key → Show the recovery key**,
admins) is the one way to open a backup if the server and every admin's
computer are lost: keep it on paper or in a password manager, away from the
backups. **Export my data**, on your profile at the top of Settings, downloads your own mice, cages,
weights, experiments, plasmids (each sequence as a GenBank file, with its
features), notebook pages and profile as a zip at any time.

---

## 📚 Documentation

| Document | For |
| --- | --- |
| [**User guide**](https://biomanager.org/guide.html) | Using BioManager, step by step: setting up a lab, every module, phones, backups. Also under **Help** in the app's sidebar |
| [`deploy/README.md`](deploy/README.md) | Setting up a lab server: HTTPS, Tailscale, Google/Microsoft sign-in, backups, updates |
| [`deploy/RUNBOOK.md`](deploy/RUNBOOK.md) | Running a lab server: alerts, outages, restores, people joining and leaving |
| [`docs/GOOGLE_CALENDAR_SETUP.md`](docs/GOOGLE_CALENDAR_SETUP.md) | Connecting Google Calendar |
| [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) | How BioManager is built: stack, styling, icons, the organism engine, access control, audit and undo, tests, security settings |
| [`docs/TESTING.md`](docs/TESTING.md) | How 1.0 was tested: six areas stress-tested like a lab and an attacker would, what was found and fixed, and the full reports |

Working on BioManager itself? Start with
[`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md). The test suite runs on SQLite
and PostgreSQL with `scripts/test.sh`, on every push. To refresh these
screenshots, see `scripts/screenshots.py`.

## 🙏 Licence and credits

BioManager is released under the [MITNC-1.0 licence](LICENSE). If you use it in
your research, **Cite this repository** on the GitHub page gives the
citation in APA or BibTeX (from [CITATION.cff](CITATION.cff)).

Built with Python, Flask, SQLAlchemy, PostgreSQL / SQLite and Tailwind CSS.
Icons from [Lucide](https://lucide.dev) (ISC licence); the fly, plasmid,
petri dish, cage, tank, culture-vial, organ and other lab icons were drawn
for this project in its style. Text is set in
[Geist](https://vercel.com/font) (SIL Open Font Licence). The people and records in
the screenshots are made up.
