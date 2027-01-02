"""What's new: a short note, once, after BioManager is updated.

The first page someone opens after their lab's app or server moves to a new
version shows a small dialog: what is new in it, what works differently,
what was fixed, and a link to the full release notes. **Got it** keeps it
from showing again for that person (`users.whats_new_seen`); Help → What's
new opens it again.

The notes are written here, a few lines a version, alongside the release's
full notes in `docs/release-notes/<version>.md` (tests/test_whats_new.py
fails when the newest release has no entry). Someone who skipped a version
sees the notes of each one since the last they saw; someone who never saw
one sees only the current version's. A brand-new account sees the welcome
tour instead, and starts from the version it joined on.
"""
from __future__ import annotations

import re

from flask import Blueprint, g, has_request_context, jsonify
from markupsafe import Markup, escape

from .db import SessionLocal
from .models import UserAccount

bp = Blueprint("whats_new", __name__)

RELEASES_URL = "https://github.com/gaspolymerase/biomanager/releases/tag/v{version}"

# Newest first. Each line is plain text; **bold** names a button or a page.
# Each line's Chinese goes in app/translations/zh/whats_new.json (a test checks).
NOTES: dict[str, dict[str, list[str]]] = {
    "3.7.1": {
        "fixed": [
            "Saving one cell of a sheet row no longer undoes a colleague's edit to another, on every sheet.",
            "A notebook topic holding a signed page can't be deleted: move the page first.",
            "The offline screens show a mouse's status in your language.",
        ],
    },
    "3.7.0": {
        "new": [
            "Before planning an experiment, the AI looks up the lab's past ones and names the one each choice comes from.",
            "An experiment's **Conclusion**, with **Draft with AI**; and the AI remembers what you tell it to (**Settings → AI**).",
            "Deleting goes at once, with **Undo** in the message, instead of asking first.",
        ],
        "changed": [
            "**Settings** is laid out like a Mac's: **You** and **Lab**, and **Appearance** picks Light or Dark, then a style.",
            "**Batch history** is in the account menu; the colony's choices are under **Configure → Dropdown choices**.",
            "Fields look as on a Mac, an experiment's status waits for **Start**, and Home's **Daily brief** lists your to-dos first.",
        ],
    },
    "3.6.4": {
        "new": [
            "One freezer box for several databases: a box's **Also holds** lets antibodies, chemicals and others go in it too, and its **Box grid** shows them all.",
            "A glycerol stock's **Resistance** fills in from its plasmid and its strain; **Configure** sets what each strain resists.",
        ],
    },
    "3.6.3": {
        "changed": [
            "A new password, an admin's reset or disabling an account ends that person's apps and API tokens too.",
        ],
        "fixed": [
            "A guest's phone calendar link ends with the pass, and the desktop app answers only its own window.",
        ],
    },
    "3.6.2": {
        "changed": [
            "Backups keep each upload once, so a lab's PDFs no longer take space for every night kept.",
        ],
        "fixed": [
            "A calendar subscription reads calendars on the internet only. Admins of a lab server: change the server's keys after updating (see the release notes).",
        ],
    },
    "3.6.1": {
        "new": [
            "Delete a litter made by mistake on the **Litters** tab: its row's bin, or tick several and **Delete**.",
        ],
        "changed": [
            "A notebook link shows the record's name only; put the cursor on it to see what was typed.",
        ],
        "fixed": [
            "A link in a notebook table stays inside its cell.",
            "**@** lists the plasmid named what you typed first, before the plasmids built on it.",
        ],
    },
    "3.6.0": {
        "new": [
            "An experiment's page has **Analyse in BioAnalyst**, and **Get BioAnalyst for Mac**, now a free download.",
            "The AI panel reads your **Reading**: **Ask this paper**, **Papers about this**, and **Draft a protocol** from a paper's Methods.",
            "**Compare with a paper** sets a protocol beside the paper it cites, each difference with its quote and page.",
        ],
        "fixed": [
            "An experiment's title row fits on a laptop: some of its buttons show their icon only.",
        ],
    },
    "3.5.0": {
        "new": [
            "The phone apps can be a lab of their own, with no server: **Start a lab on this phone**, and **Export sheets** when it moves to a computer.",
        ],
    },
    "3.4.2": {
        "new": [
            "**Reading**'s search finds words inside the papers' PDFs, and opens the PDF at the page.",
        ],
        "changed": [
            "The AI panel's model is chosen in the box (**Auto · High ▾**), and **Auto** uses the model its provider suggests.",
        ],
        "fixed": [
            "A database's **Configure** page shows its name, description and words in your language, as the rest of the app does.",
        ],
    },
    "3.4.1": {
        "new": [
            "Send the AI panel photos and files: **+** beside the box, drag them in, or paste. A notebook page's photo becomes records.",
            "An experiment's page opens its newest analysis, and **BioAnalyst** opens it in BioAnalyst.",
        ],
    },
    "3.4.0": {
        "new": [
            "Zotero brings each paper's PDF into its note's **Paper** slot, and your highlights under **## Highlights**.",
        ],
        "changed": [
            "**Databases** shows one calm card per database, and **New database** asks how your lab does its schedule.",
            "**Settings → AI panel**: one list of your models, with where each one's data goes and its usage.",
        ],
        "fixed": [
            "Claude Code and the other CLIs answer in the AI panel of a desktop app joined to a lab server.",
        ],
    },
    "3.3.0": {
        "new": [
            "**Help → Year in review**: a year of the lab, or of you, in numbers, and a picture of them to share.",
            "A paper note keeps its PDF: **Add PDF** on a **Reading** page, and **With a PDF** narrows **Reading**.",
        ],
        "changed": [
            "The desktop app offers its update as soon as your lab's server has been updated past it.",
        ],
        "fixed": [
            "A desktop app older than the lab's server says so in **Settings → AI panel**, with both versions.",
        ],
    },
    "3.2.0": {
        "new": [
            "Your AI models live on your own computer: **Settings → AI panel** in the desktop app keeps your accounts, keys and usage, in order.",
            "When one model runs out of quota or reaches its monthly limit, the next in your list takes over.",
            "In a lab that allows only local models, ask an admin for cloud models from **Settings → AI panel**.",
        ],
        "changed": [
            "A lab server keeps no API keys: add yours in the desktop app.",
        ],
        "fixed": [
            "A desktop app joined to a lab server can use your subscriptions: Claude Code, Codex, Gemini CLI and Qwen Code.",
            "An all-day event keeps every one of its days.",
        ],
    },
    "3.1.0": {
        "new": [
            "The AI panel draws its answers: tables that sort and filter, record cards, checklists of what's due, numbers and bars.",
            "**Settings → AI panel** sets it up in a minute: choose a way, a provider, and press **Connect and check**.",
            "Choose the model and how hard it thinks from the model's name at the top of the panel.",
        ],
    },
    "3.0.1": {
        "fixed": [
            "Gemini CLI works in the AI panel: it gets BioManager's tools, and only those.",
        ],
    },
    "3.0.0": {
        # A release with a feature of its own opens on it: a video recorded in the app
        # (app/static/whats-new/<version>[.zh].mp4, by scripts/whats-new-video.py) with
        # chapters to jump to, a line or two, and three points. Its lines below are the rest.
        "hero": {
            "eyebrow": "New in 3.0",
            "title": "AI inside BioManager",
            "lede": "Cyto, the AI panel, works beside every page. Ask about what you see, or say what you did in "
                    "your own words: it reads your lab's records and proposes the changes, and nothing is saved "
                    "until you approve.",
            "video": "3.0.0",
            "caption": "Recorded in BioManager, answering on Claude Code. Waits for the model are sped up.",
            "chapters": [("Open it", 0, 0), ("Ask", 3.4, 3.4), ("Say what you did", 11.3, 10.9),
                         ("Approve", 19.6, 18.8), ("History", 23.0, 22.3)],
            "points": [
                ("sparkle", "Ask beside any page",
                 "Press ⌘J or the round button. It outlines each record it reads on the page."),
                ("check", "You approve every change",
                 "What you did comes back as a card: Approve, Ask for changes or Discard."),
                ("key", "On a model you choose",
                 "One in your lab, your own API key, or Claude Code, Codex, Gemini CLI or Qwen Code on your computer."),
            ],
        },
        "new": [
            "**History** in the panel keeps your conversations for 90 days, or for good if you **Keep** one.",
            "**Projects** keeps experiments in folders by the work they are for, with each folder's totals.",
        ],
        "changed": [
            "The AI panel is on unless an admin turns it off, and allows only models in the lab until an admin "
            "allows others, in **Settings → AI panel**.",
        ],
        "fixed": [
            "A reply's tables show as tables, and its steps in your language.",
            "The usage report counts a Sunday evening west of UTC in its own week.",
        ],
    },
    "2.15.1": {
        "new": [
            "**SDS-PAGE gel** in **Utilities** has **Your own recipe**, for your lab's own stocks: 40 % acrylamide, another Tris, a 4 % stack.",
        ],
    },
    "2.15.0": {
        "new": [
            "**New recipe** in **Recipes** can make a formulation **By mass**, and a page's **Formulation** block loads and saves the library's.",
            "A **Samples** block in a page stores what an experiment made in one of the lab's Samples databases.",
            "A new **Daily log** plans your day from your calendar and from what the last log left unticked.",
            "Typing **@** alone lists what you made or changed lately first.",
        ],
        "changed": [
            "The loading screen comes up after 0.8 s instead of half a second, and says one of fifty lab lines.",
        ],
    },
    "2.14.0": {
        "new": [
            "Typing a primer's sequence the lab already has names that primer under **Sequence**, with whose it is and its box.",
            "**New plasmid** names the lab's plasmids of the same name, and a DOI already in your **Reading** is named before a second note of it.",
        ],
        "fixed": [
            "A note that a change in an inventory's sheet brings, such as an order past the spending limit, now shows.",
        ],
    },
    "2.13.6": {
        "fixed": [
            "The tools above a notebook page stay on one line; where it is narrow they show only their icons, named when you point at them.",
            "The loading mouse keeps moving, instead of looking frozen after you pick a theme.",
        ],
    },
    "2.13.5": {
        "new": [
            "**Daily log** is a kind in the notebook's **New page**, and **Today's log** is on its home: both open today's log.",
        ],
        "changed": [
            "The notebook keeps BioManager's sidebar folded or open, as you left it, instead of folding it on every page.",
        ],
        "fixed": [
            "In the desktop app, a file attached to a notebook page is saved where you choose, instead of doing nothing.",
            "In the desktop app, **Export** and the other downloads save their file instead of showing its text in place of the page.",
        ],
    },
    "2.13.4": {
        "new": [
            "Hovering a sample's mouse ID in **Samples** shows that mouse: its sex, age, genotype, cage and more.",
        ],
        "fixed": [
            "A sample's mouse ID opens one menu, not two, in the Mac app and Safari, and typing narrows its IDs.",
        ],
    },
    "2.13.3": {
        "fixed": [
            "In the notebook, the button that shows the sidebar again works on its home, a topic and the libraries.",
            "**Settings** and **Batch history** open at once in a lab that has imported thousands of records.",
        ],
    },
    "2.13.2": {
        "fixed": [
            "The loading animation moves in the Mac app and Safari while a page loads, instead of standing still, and the well plate, the tenth, now shows too.",
        ],
    },
    "2.13.1": {
        "new": [
            "An AI assistant can give a sample type its prefix (*give tissue the prefix B*), saying the name the next one gets.",
        ],
    },
    "2.13.0": {
        "new": [
            "A black-and-white **Mono** theme in **Settings → Appearance & language**: no glass and no colour, black buttons, white in dark mode.",
        ],
        "changed": [
            "**Bench** is no longer a theme; if you chose it, your choices stay as they were.",
        ],
    },
    "2.12.0": {
        "new": [
            "**Samples** are numbered by type: give a type a prefix in **Configure** and a sample left without a Sample ID is named after it, tissue T1, T2…, blood BL1…",
            "A new **Samples** asks which types the lab keeps, each with its prefix, instead of starting with nine.",
        ],
    },
    "2.11.0": {
        "new": [
            "Cite a paper in a notebook page with `[@` or `/cite`: (Smith et al., 2024), linked to its note in Reading; **References** lists the papers a page cites.",
            "Choose a theme, app icon, light or dark, and how rows look in **Settings → Appearance & language**; the Mac app's Dock shows your icon.",
        ],
        "changed": [
            "BioManager's icon is a DNA helix in jade green.",
        ],
    },
    "2.10.6": {
        "changed": [
            "The loading animation comes sooner: a page or proposal that takes more than half a second shows it, not only one that takes more than a second.",
        ],
    },
    "2.10.5": {
        "changed": [
            "In an experiment, **Weigh** goes down the list from the keyboard: **Enter** moves to the next animal, in its dialog and in the sheet, and it is a full button beside **Record manipulation**.",
        ],
        "fixed": [
            "**Bench mode**'s QR code shows again, instead of a broken image.",
        ],
    },
    "2.10.4": {
        "new": [
            "Opening a page or approving a proposal that takes more than a second shows a small animation, so you can tell it is still loading.",
        ],
    },
    "2.10.3": {
        "fixed": [
            "**Reading** lists every paper, however many came from Zotero, and the picture view shows papers without pictures as cards.",
            "A received order can go into a list of the lab's own, such as **Consumables**: **Add it to stock?** offers it.",
        ],
    },
    "2.10.2": {
        "new": [
            "**Run mode** shows everything written for a step with it: its sub-bullets and notes, and the table, picture, callout or calculator under it.",
        ],
    },
    "2.10.1": {
        "new": [
            "**Run mode** shows the table written under a step, such as its master mix, with that step.",
        ],
    },
    "2.10.0": {
        "new": [
            "Searching **Plasmids** also lists the plasmids carrying what you typed on their map.",
            "An AI assistant can read what orders cost and the lab's vendors (plugin 1.8.0).",
            "A record's dialog shows its vendor's website, customer number and contact, with **Open in Vendors**.",
        ],
        "changed": [
            "**Spending** counts an order in the month it was ordered; admins are told when someone passes a limit.",
        ],
    },
    "2.9.2": {
        "new": [
            "A new mouse's form has **Add another after this**: save, and the form stays open for the next mouse with its strain and cage kept.",
            "Numbers line up on the right in every sheet: an age, a count, a quantity.",
        ],
        "fixed": [
            "Picking one of **Set field**'s choices no longer closes its panel.",
        ],
    },
    "2.9.1": {
        "fixed": [
            "**Set field** lists a column's choices again (a sample's Fixation…), and a list of suggestions stays inside the window.",
        ],
    },
    "2.9.0": {
        "new": [
            "A new look: the wallpaper fills the window and sheets are glass. **Settings → Appearance & language → Look → Solid** for no glass.",
            "The **Inspector** beside a sheet: the record's labels, **Open**, ↑ ↓ to the next row, and its **History**.",
            "A mouse's form slides in at the right: Sex as buttons, the rack drawn to click a place, **⌘/Ctrl ↵** to save.",
            "**Utilities** answers a sum typed in its search (10 mM to 50 µM in 1 mL), and keeps each tool's **Recent sums**.",
            "Experiments: plants' own readouts, each animal's **Age on day 1**, **Randomize** into groups, and a log-rank test for survival.",
        ],
    },
    "2.8.0": {
        "new": [
            "**Spending** on the orders page: what the orders cost, month by month, by person, project group, vendor or category, with **Download CSV**.",
            "Spending limits for the lab, a person or a project group, per year or per month: an admin sets them in **Limits and settings**.",
            "**Vendors**: one list of the lab's vendors, with their details; an admin can rename or **Merge** spellings everywhere.",
            "A plasmid's **Backbone** and **Insert** can name one of the lab's plasmids (pick it, or type @): it is listed under **Made from**.",
        ],
    },
    "2.7.1": {
        "changed": [
            "**Home** counts the active mice only, and how many are yours; **Due this week** and **Overdue** are apart.",
            "A big lab opens faster: long sheets of plants, plasmids and reagents, **Orders** (its **Board** comes when you open it) and **Home**.",
            "A zebrafish tank of the lab's breeding stock is now a *breeder* tank, shared with the lab, as a **Breeder** cage is.",
        ],
        "fixed": [
            "**Already on order** no longer counts an order again of #1 as one for #12.",
            "A facility manager can change an inventory's, a fly database's or a worm database's settings.",
        ],
    },
    "2.7.0": {
        "new": [
            "An AI assistant can **Design an experiment** with you, then set it up in one proposal: the experiment, the **Breeding** cages, the to-dos and the calendar.",
        ],
        "changed": [
            "A big colony opens faster: the **Breeders** tab shows 100 cages at a time, with **Show 100 more**, and **Home** and long vial sheets come up sooner.",
        ],
        "fixed": [
            "On a long sheet of vials, **Show them** lists the vials that ended long ago on every page.",
        ],
    },
    "2.6.0": {
        "new": [
            "Change a plasmid on its **Sequence** tab: pick bases, then **Edit…** to type over them, insert, delete, or add a feature. **Undo** takes it back.",
            "**Mutagenesis…** on picked bases designs the two primers for a point change, says what it does to the protein, and **Make it** adds the new plasmid.",
            "**Assemble a plasmid** gains **In-Fusion** and **Gateway** (BP and LR).",
            "**Compare with…** on a plasmid's **Overview** lists every base that differs from another plasmid, with the feature and the protein change.",
            "**New plasmid** takes an Addgene number or a GenBank accession under **From Addgene or NCBI**.",
        ],
        "changed": [
            "BioManager draws and edits plasmids on its own now: the borrowed editor is gone, and each plasmid page loads about 9 MB less.",
            "The search palette (**⌘K**) is a sheet of glass, with a larger field and **Ask the guide** on its own card.",
            "**Settings** says each thing once: how you sign in is part of **Profile**, and the welcome tour is under **Help**.",
        ],
    },
    "2.5.0": {
        "new": [
            "Plasmids are drawn by the app: the map, a **Digest** gel, clones checked against their traces under **Verify**, and **Primers** that bind.",
            "Every sheet can **Save view**, and **Set a field…** works on every column.",
            "Share a notebook topic with lab mates; ⌘K (Ctrl+K) searches from anywhere.",
        ],
        "changed": [
            "A new look across the app; **Home** opens on a **Daily brief**.",
            "Meetings live in the calendar, and its **Board** keeps to-dos.",
        ],
        "fixed": [
            "A lab server reached over Tailscale keeps HTTPS working after Tailscale restarts.",
        ],
    },
    "2.4.0": {
        "new": [
            "A notebook topic's icon can be any emoji, or an SVG of your own: **Name and icon** → **Emoji** or **SVG**.",
        ],
        "changed": [
            "The notebook has one sidebar, the full height of the window: your notebook's name opens **Home**, **+** makes a page, and **Find a page…** searches.",
            "Your round badge shows your **Short name** (up to 5 letters), set in **Settings**.",
            "Grey and coloured text is easier to read, in light and dark mode.",
        ],
        "fixed": [
            "On Linux, a computer without working graphics opens BioManager's window instead of stopping.",
        ],
    },
    "2.3.1": {
        "fixed": [
            "On macOS 14, an event in the **Mac Calendar** that runs across the night the clocks go back no longer shows ending an hour late.",
            "The **Mac Calendar** calls the Mac's own account **On My Mac**.",
            "On Linux, when the window can't open, BioManager opens in your web browser instead.",
        ],
    },
    "2.3.0": {
        "new": [
            "A new look, the same everywhere: every dialog has **Cancel** beside one main button, and on a phone it slides up from the bottom.",
            "A field's suggestions open in the app's own list: type to narrow it, ↓ and Enter to pick (Alt+↓ in a sheet).",
            "Notebook topics hold other topics, each has its own page, and the notebook opens on **Home** with your **Favorites**.",
            "In the Mac app, **Calendar → Mac Calendar** keeps the calendar in your Mac's Calendar, and so on your phone, with no server.",
            "**Send feedback** can also send your note to BioManager's makers.",
        ],
        "changed": [
            "Home's views are **Overview**, **Timeline** and **By place** (they were Classic, Tracks and Freezer), as tabs under the greeting.",
            "The cage sheet fits a laptop: Card ID and Note start hidden; tick them under **Columns**.",
        ],
        "fixed": [
            "Only a Breeding cage takes a **Litter born** date, and only a record's owner, an admin or animal care can give it away.",
        ],
    },
    "2.2.0": {
        "new": [
            "Notebook pages can be **Reading** pages: a paper's authors, journal, year, DOI and **Zotero** link, filled in from a DOI or from Zotero.",
            "**Zotero** on the **Reading** page: each paper you add to a Zotero collection becomes a paper note by itself.",
            "**Reading** lists your papers and talks as cards with covers, or as every picture in them; **Add cover** puts a picture on any page.",
        ],
        "changed": [
            "The notebook's sidebar hides (Ctrl+\\ or ⌘\\), topics are made and renamed in place, and **New page** asks for the title, topic, kind and what to start from.",
        ],
    },
    "2.1.1": {
        "changed": [
            "**Litter born** asks for the father too, and **Genotyping** fills in both parents from it. Nothing in either is required.",
            "**Genotyping** with **Pups** left empty makes the litter now: add its pups once they are counted.",
        ],
    },
    "2.1.0": {
        "new": [
            "**Add database** offers **Plants** and **Field crops**: sown and harvested, no sexes, plant stages, growth rooms, greenhouses, nurseries and fields.",
            "A plant database's **Seeds** tab: harvest seed from a plant, a sowing or a cross into a lot a generation on, and **Sow** from it; each lot shows its descent and a T2's fit to 3:1.",
            "A column of your own can be a **Plasmid**, linked to the Plasmids database: a line's construct.",
        ],
        "changed": [
            "Any organism database can name its own dates, stages and kinds of place, leave out the Sex column, and colour the dot before an ID by age (**Configure**).",
        ],
    },
    "2.0.15": {
        "changed": [
            "A large lab's **Cages** tab comes from the server a quarter to a third sooner.",
        ],
    },
    "2.0.14": {
        "changed": [
            "In a large lab the server answers the **Mice**, **Litters**, **Cages** and **Breeders** tabs two to six times sooner: **Mice** in under a fifth of a second.",
            "The zebrafish **Tanks** sheet opens with its first page and brings each other page as you turn to it, as the mouse sheets do; the **Fish** tab comes sooner too.",
            "Inventories such as **Samples** and **Reagents** come about twice as fast; a sample's source box suggests IDs the first time you type in it.",
            "The **Cages** tab's **Rack grid** loads its cages when you switch to it.",
        ],
    },
    "2.0.13": {
        "changed": [
            "Sheets are ready to use sooner once they arrive: the browser styles each cell about once as a sheet opens, not several times over.",
            "**Cages** and **Cage cards** read only the cages the chosen view lists, so a large lab's cages come sooner.",
        ],
    },
    "2.0.12": {
        "changed": [
            "A **Cages** sheet of more than 500 cages opens with its first page and brings each other page as you turn to it, as the mice and litters do; **Cards** loads the cages when you switch to it.",
            "A long **Litters** sheet opens about three times sooner.",
            "On **Mice**, the server reads only the mice the chosen view lists, so a large lab's sheet comes sooner.",
        ],
        "fixed": [
            "A cage whose purpose was written in capitals (BREEDER) shows it in its **Purpose** menu, not “–”.",
        ],
    },
    "2.0.11": {
        "changed": [
            "On **Cages → Rack grid**, **Unplaced** lists only the cages with living mice that have no position yet; empty cages stay in the sheet.",
        ],
    },
    "2.0.10": {
        "changed": [
            "Every sheet's cells are drawn as text until you click, tap or Tab to them, as an inventory's are, so **Mice**, **Cages**, **Litters**, tanks, vials and **Plasmids** open sooner in Chrome, Edge, the Windows app and on Android.",
            "A mouse, litter, tank or vial sheet of more than 500 entries opens with its first page and brings each other page as you turn to it; search, sorting, **Export** and **Print** still go by every entry.",
            "An inventory's **Box grid** comes when you switch to it, and **Export** of a long inventory takes about half the time.",
        ],
        "fixed": [
            "On **Mice**, a cell changed and then changed back to what it was when the page opened is saved, not left as it was.",
        ],
    },
    "2.0.9": {
        "new": [
            "Changing a rack's rows, columns or position names asks first what happens to the cages in it: **Keep each position name** (they move to the cell called that now) or **Keep each in the same cell** (their names change). Fish racks, fly and worm racks and boxes ask the same.",
        ],
    },
    "2.0.8": {
        "new": [
            "A rack position can hold more than one cage: the **Rack grid** shows the one put there last and marks the position **!** while two or more there have living mice; hover over or tap it to list them all.",
        ],
        "changed": [
            "Numbers sort as numbers in every list: cage 2 comes before cage 10, and A2 before A10.",
            "On **Proposed changes**, each change is one line with its database's icon, and a chip on the right says what it came from (what you said, or the photo and the line it read).",
        ],
    },
    "2.0.7": {
        "new": [
            "Ticked mice can be given a strain, sex, litter or date of birth at once: **Set** on **Mice** offers them, and the value box offers each field's own choices.",
        ],
    },
    "2.0.6": {
        "changed": [
            "An inventory's cells are drawn as text until you click, tap or Tab to them, so it opens a fifth to a third sooner in Chrome, Edge, the Windows app and on Android.",
        ],
        "fixed": [
            "A menu the app changed while saving (a status turned to low) shows its new value at once, not blank.",
        ],
    },
    "2.0.5": {
        "changed": [
            "A sheet of more than 300 rows opens faster in Chrome, Edge and the Windows app: the rows you haven't turned to wait off the page (it was 1,000 rows).",
        ],
    },
    "2.0.4": {
        "changed": [
            "Picking a purpose above the cages (**Breeder**, **Breeding**, **Experiment**) shows only its cages with living mice; **All** still shows the old ones.",
        ],
    },
    "2.0.3": {
        "changed": [
            "The desktop app keeps its connection to your lab's server open, so each page and each save no longer waits for a new one.",
        ],
    },
    "2.0.2": {
        "changed": [
            "A long inventory opens with its first page, and each other page comes as you turn to it; search, sorting and the chips still cover every entry.",
            "Turning the pages of a long sheet stays quick: the pages you've left no longer slow down the next search or sort.",
        ],
    },
    "2.0.1": {
        "changed": [
            "The inventory sheets open about twice as fast: each menu's list comes when you open it.",
            "The **Breeders** tab opens in seconds: Breeder cages empty for over 90 days, and mice that ended that long ago, wait behind **Show them**.",
        ],
    },
    "2.0.0": {
        "changed": [
            "Sheets open much faster: the page you see is drawn first, the rest as you turn to it.",
            "The fish sheet loads its **Tank** list when you open the menu, not on every row.",
            "Searching a long sheet keeps up with your typing, and the calendar fills faster.",
        ],
    },
    "1.16.0": {
        "new": [
            "**Verify sequencing** shows the trace around each difference, and says when a read looks like a mix of two clones.",
        ],
        "changed": [
            "An AI assistant's breeding plan counts every litter a mating has time for, the pairs already mating, and up to five genes.",
            "The animal-use report counts your own organisms, and pups under their parents' protocol.",
        ],
    },
    "1.15.0": {
        "new": [
            "A **Stimulation** in the regimen keeps its **Frequency**, **Intensity**, **Pulse width** and **Duration**.",
            "**New experiment** offers ΔCt, ΔΔCt and fold change as the readout, with the **Control group**.",
        ],
        "changed": [
            "A measure's **•••** changes its **Kind** too; its readings are worked out again.",
        ],
    },
    "1.14.2": {
        "new": [
            "**Set field** offers **Pack size**, to give many items theirs at once.",
        ],
        "changed": [
            "**Not weighed in their experiment** covers every animal weighed in an experiment, not only mice.",
        ],
        "fixed": [
            "A picture added while someone else has the page open shows for them at once, not after it saves.",
            "One of an item is written in the singular: **1 ampoule used**.",
            "An AI assistant no longer offers an admin other people's mice as theirs to use.",
        ],
    },
    "1.14.1": {
        "new": [
            "Kimi Code takes the BioManager plugin too; the guide's **Connect an AI assistant** has the one command that adds it.",
        ],
    },
    "1.14.0": {
        "new": [
            "A measure can be ΔCt, ΔΔCt or fold change, chosen under **Kind** in **Another measure…**.",
            "Rename or delete a measure from the **•••** beside it on the sheet; **Undo** brings a deleted one back with its readings.",
            "**Bench mode** records other measures too.",
        ],
        "changed": [
            "The notebook's experiment block is in Chinese on a Chinese page, and can show any of the experiment's measures.",
            "Reading a qPCR plate, a housekeeping gene such as Gapdh starts as the reference gene.",
        ],
    },
    "1.13.0": {
        "new": [
            "Samples has a tab for each type (tissue, DNA, RNA…), each with its own columns, such as **Fixation** for tissue and **260/280** for DNA; **+** adds a type.",
            "**Split notes** moves each *Column: value* in the ticked samples' notes into that column.",
            "Hovering the arrow after a sample's source ID shows that mouse's sex, age, genotype, status, owner and cage; the notebook's **@mouse** card shows the age too.",
        ],
    },
    "1.12.0": {
        "new": [
            "A plate can fill another measure beside the main readout, chosen under **Readout** in **Plate layout**; each measure has its own button on the sheet and its own sheet in **Export**.",
            "Standard curves can be Linear, Log–log or 4PL, chosen under **Curve**, with the curve drawn beside the plate.",
        ],
        "changed": [
            "Saving a plate's readings is one **Undo** in **Batch history**.",
            "The notebook's experiment block shows each day's reagent lot.",
        ],
    },
    "1.11.0": {
        "new": [
            "**Plate layout** on an experiment: put its animals in a plate's wells, then **Read a plate →** turns a plate reader's or qPCR export into each animal's readout.",
        ],
        "changed": [
            "Every injection keeps the lot of the reagent it used, however it is recorded; **Take what they got off the inventory** takes the amounts off the bottle.",
        ],
        "fixed": [
            "Deleting an experiment from the colony's list also removes its readings.",
        ],
    },
    "1.10.2": {
        "changed": [
            "The anonymous counts sent to BioManager's makers once a day are switched in **Settings → General**, and a new lab's setup no longer asks: they are on until an admin switches them off.",
        ],
    },
    "1.10.1": {
        "fixed": [
            "Working offline, the phone lists each litter of a Breeding cage, and **Genotyping** and **Wean** ask **Which litter**.",
        ],
    },
    "1.10.0": {
        "new": [
            "**Strain** after **Custom tag** on every mouse: C57BL/6J, BALB/cJ and the other common strains are offered, and the list is on the colony's **Dropdowns** tab.",
        ],
        "changed": [
            "Importing mice, a column called Strain or Background goes into **Strain**, not the genotype.",
            "The mouse sheet shows every column again: untick under **Columns** any you had hidden.",
        ],
        "fixed": [
            "The ••• menu in a sheet's toolbar opens over the bar below it and the sidebar.",
        ],
    },
    "1.9.1": {
        "fixed": [
            "The desktop app joined to a lab server shows its pages styled again on a Mac.",
        ],
    },
    "1.9.0": {
        "new": [
            "A Breeding cage can have more than one litter: **Litter born** asks **Another litter** or **Correct the date**, and **Genotyping** and **Wean** ask which litter.",
            "**Animals that may need a look** on **Home**: weight loss, welfare words in notes, missed weighing and status that disagrees with the experiment. Set the threshold in **Settings → General → Weight loss to flag**.",
        ],
        "fixed": [
            "Uploaded files open only for people who may see a record they belong to.",
        ],
    },
    "1.8.3": {
        "changed": [
            "The calendar follows light and dark as you switch, without reloading.",
        ],
    },
    "1.8.2": {
        "new": [
            "**Weaning day** in **Settings → General**, beside the genotyping day: P21 unless your lab chooses another, and every weaning date follows it.",
        ],
        "changed": [
            "Setting up a lab server, the **Setup code** field says how to see the code.",
        ],
    },
    "1.8.1": {
        "fixed": [
            "The animal-use report counts today's animals wherever the lab is, not only in UTC.",
        ],
    },
    "1.8.0": {
        "new": [
            "**Verify sequencing** on a plasmid's **Sequence** tab checks Sanger reads against its map: every difference, what it does to a protein, and a verdict for the clone.",
            "An experiment's readout can be worked out by BioManager from what you measure: tumour volume from calipers, ΔCt, ΔΔCt and fold change, % of a baseline.",
            "A reagent kept in ampoules or vials can say what one holds, so using 2 mL takes the right part of one off.",
            "For AI assistants: an animal-use report for the annual review, a handover for someone leaving, and sequencing checks from reads uploaded as **Captures**.",
            "The plugin for Claude and ChatGPT is on the website's Download page.",
        ],
        "changed": [
            "For scripts: a plasmid's API answer leaves out its sequence unless asked with sequence=1.",
        ],
    },
    "1.7.5": {
        "changed": [
            "**Settings → Version** is a pane of its own: which BioManager this is, What's new, and on a lab server **Update now**, which moved here from Devices & copies.",
        ],
    },
    "1.7.4": {
        "new": [
            "The BioManager plugin for Claude and for ChatGPT is a download on every release and on the Download page.",
        ],
        "fixed": [
            "**Allow** on an assistant app's sign-in page now goes back to the app and connects it.",
            "**Help → What's new** shows the newest notes on a lab server built from its source code.",
        ],
    },
    "1.7.3": {
        "new": [
            "A box, shelf or drawer can say which fridge or cabinet it is **Kept in**; an item's place reads Fridge 2 › Box A · B3, and searching a cabinet finds what is in it.",
        ],
        "fixed": [
            "Searching a sheet no longer matches rows whose dropdowns merely offer the word.",
        ],
    },
    "1.7.2": {
        "new": [
            "Work in the animal facility without a signal: the Android and desktop apps keep a copy, record what you do, and send it to the lab once you're back.",
            "**Needs your decision** in the account menu: a change made offline that clashes with one made meanwhile waits there for **Keep mine** or **Keep theirs**.",
            "**Your devices** under **Settings → Devices & copies**: every computer, phone and browser you're signed in on, each with **Sign out**.",
            "Backups, lab files and the copies on your computers are locked with the lab's own key. Admins: keep its recovery key from **Settings → Your data → Lab key**.",
        ],
        "changed": [
            "**Open your lab** joins the lab as one of your devices: sign in once, and the desktop app works on the lab without opening the server's page.",
            "Litter born, Genotyping and Wean are refused on a cage that isn't a Breeding cage, by the server too. Weights are in History, with undo.",
        ],
    },
    "1.6.0": {
        "new": [
            "The BioManager plugin for AI assistants: add it once, and \"I want to change something in BioManager\" is all you need to say. **Help → Connect an AI assistant** has the steps for each app.",
            "**Captures**: at the rack, write it down, dictate or take a photo now; your assistant turns it into records later.",
            "Each proposed change shows where it came from, and **Send back** returns a proposal with a line saying what to correct.",
            "Assistants can propose inventory items, orders received, plasmids, primers, notebook pages and calendar events too.",
            "Assistants plan with BioManager's own numbers: animals available, breeding plans, animals per group, random groups, the week's checks and an experiment's methods.",
            "**Planned** experiments: nothing is due until **Start**; after that, changes to the plan ask why and are listed under **Changes from the plan**.",
        ],
        "changed": [
            "**Add to Cursor**, **Add to VS Code** and **Add to Cherry Studio** on the Connect page; ChatGPT stays connected.",
            "A member's lab copy leaves out other people's personal to-dos and events.",
        ],
    },
    "1.5.8": {
        "new": [
            "In the Mac app, beside the window's buttons: hide the sidebar, search everything, and go back and forward.",
        ],
        "changed": [
            "A collapsed sidebar shows each place's name under its icon, and keeps **Settings** and **Help** at its foot.",
        ],
    },
    "1.5.7": {
        "fixed": [
            "On macOS 26, the window's close, minimise and zoom buttons are the size other apps' are, and the app has the system's current look.",
            "With the sidebar collapsed, the window's buttons sit at the left of the top row, before your tabs, instead of hanging over the sidebar.",
        ],
    },
    "1.5.6": {
        "new": [
            "**Import from Excel** reads Chinese sheets: Chinese headers, 公/母 and 种鼠/处死, and a CSV saved on a Chinese Windows.",
        ],
        "changed": [
            "A cage, rack, box or tank written once with blank cells below: the match page offers **Its blank cells take the value above them**.",
            "On a Mac, the window's buttons sit square in its corner, and the welcome page's name on their line.",
        ],
        "fixed": [
            "A plasmid's concentration written with its unit (152.6 ng/µl) is read as the concentration, not put in the notes.",
        ],
    },
    "1.5.5": {
        "new": [
            "A reagent, chemical, antibody, virus or primer can have a **Low at** level: when its quantity falls to it, the status turns low and its owner is told; at 0 it is empty.",
            "Drag a sheet's column headers into the order you need; **Configure** sets the order the lab starts with.",
            "A plasmid's **Primers** card can **Find saved primers**: every primer the lab already has that binds it, where and which way, and **Show on map**.",
        ],
        "fixed": [
            "A lab server taking in a lab from the desktop app could stop with “app_settings: 12 read, 13 written” and change nothing.",
        ],
    },
    "1.5.4": {
        "fixed": [
            "In the desktop app, **Open the lab** opens your lab's server in the window; it did nothing, and a second press went back.",
        ],
    },
    "1.5.3": {
        "fixed": [
            "On a Mac, **Open your lab** finds a lab server at an https address; it said no BioManager answered there.",
        ],
    },
    "1.5.2": {
        "new": [
            "A chemical or reagent can have several hazards, including the controlled classes: drug precursor, explosive precursor, highly toxic (**Hazard**, ticked in a small menu).",
        ],
        "fixed": [
            "The notebook's **/** menu, **Insert** menu and toolbar are in Chinese, and find things by their Chinese names.",
            "Plasmid editor: **Export** and **Import** have the right icons, and on a Mac the sequence lines up with the ruler.",
        ],
    },
    "1.5.1": {
        "changed": [
            "In Chinese, a cage's purposes read alike: 种鼠笼 · 配种笼 · 实验笼 (Breeder, Breeding, Experiment).",
        ],
    },
    "1.5.0": {
        "changed": [
            "A mouse cage's purpose: **Breeding** is a mating cage, the only one with **Litter born**, **Genotyping** and **Wean**; **Breeder** is the lab's breeding stock, shared, listed under **Breeders**.",
            "No Stock or Retired any more: Stock cages are now Breeder cages, and a cage is **Active** while it holds living mice.",
            "Above the cages: **All**, **Active**, then a button for each purpose, which an admin sets under **Configure → Cage purposes**.",
        ],
    },
    "1.4.1": {
        "fixed": [
            "A lab server built from the source code sends its anonymous daily counts again; the **Usage report** shows what they hold.",
        ],
    },
    "1.4.0": {
        "new": [
            "A new look after Apple's Liquid Glass: the sidebar, tabs and page buttons float as glass over the page, and the selection slides to what you pick.",
            "On a Mac the window has no title bar: its buttons sit at the top of the sidebar, beside your tabs.",
            "Text is in Inter, which tells I, l and 1 apart; **Settings → Appearance & language** has **Font** and, in the Mac app, **Text size**.",
            "On a phone, a tab bar at the bottom: **Home**, **Calendar**, **Databases**, **Notebook** and **Scan**.",
            "The front page is the sign-in to your lab; **Remember me on this computer** offers your account by name next time.",
            "**Save the whole lab** makes one file a new server can take; the desktop app can **Move this lab to a server**.",
        ],
        "changed": [
            "The calendar's month is its title, its steering in the row at the top; a notebook page is a sheet of paper with its tools above it.",
            "A sheet's toolbar keeps to one line: **Print** and **Import from Excel** are under **•••**.",
        ],
        "fixed": [
            "The desktop app's **Go** menu lists your databases again.",
        ],
    },
    "1.3.0": {
        "new": [
            "**/page** in a notebook page makes a new page inside it; **Link to page** or typing **[[** links one that exists, and the sidebar nests them.",
            "Under a page's title, **Linked from** lists the pages that link to it.",
        ],
        "changed": [
            "Topics are folders: a new page goes in the topic it was made from or the one open, whatever its kind, and changing the kind never moves it.",
            "The top of a page reads like a path: click its topic to move it. The icon beside the title is its kind; click it to change the kind.",
            "Links to the app's own pages open in a BioManager tab.",
        ],
    },
    "1.2.9": {
        "fixed": [
            "**中文** works in the desktop app: the download was missing its Chinese, so every page stayed English whatever was chosen.",
        ],
    },
    "1.2.8": {
        "new": [
            "Notebook pages write as in Notion: type **/** for headings, **callouts**, **toggles**, **2 or 3 columns**, colours, a table of contents and **reminders**.",
            "**@** a colleague and hover their name to see who they are: their job, email and project groups.",
            "**Utilities** has a search that knows the bench's words, pinned tools, seven groups by task and new calculators; **Make a tool** adds the lab's own.",
        ],
        "changed": [
            "The notebook's toolbar fits in one row: **Style** and **Lists** each open a menu, and one button adds a picture or a file.",
        ],
        "fixed": [
            "A BCA standard curve averages replicate readings and flags ones more than 10 % apart.",
        ],
    },
    "1.2.7": {
        "new": [
            "**Protocols**, **Recipes** and **Meetings** in the notebook's sidebar open as pages of their own: search them, open one to change it, or add one.",
            "Sort protocols and recipes into the lab's folders, each with an icon you pick; **/protocol** in a page and **Load from library** list them by folder.",
        ],
        "changed": [
            "Icons that were cut off on the right, such as the people and cart icons, now show whole and centred.",
        ],
    },
    "1.2.6": {
        "new": [
            "A lab server tells its admins when a new BioManager is out, in a notification and in **Settings → Devices & copies → Updates**.",
            "**Update now** there backs up, installs the new version and restarts the lab's server; the page follows it and comes back on the new version.",
        ],
    },
    "1.2.5": {
        "new": [
            "**Start a new lab** on the desktop app's sign-in page sets aside a lab nobody can sign in to, deleting nothing, and starts an empty one whose first account is the admin.",
        ],
    },
    "1.2.4": {
        "new": [
            "A lab server can run on a NAS such as fnOS: when the NAS's own pages already use ports 80 and 443, BioManager takes free ones and gives its address with the port.",
            "**Set up a lab server** can sign in with a password instead of an SSH key, and asks for the password **sudo** needs when the account has one.",
        ],
    },
    "1.2.3": {
        "new": [
            "**Settings** is laid out like the Mac's: a list of panes beside the one you pick, each change saved as you make it, and a search box.",
            "The lab's pages are panes in Settings: **Statistics**, **General**, **Databases**, **People & access** and **History**. Everyone sees them; admins change them.",
            "In a project group, each person is a **Lead**, a **Member** or **Can only view**, and the group's switches say what its members may do.",
            "Home has a card for each of the lab's databases, in the sidebar's order.",
        ],
        "changed": [
            "The sidebar's **More** menu is gone: its pages are in **Settings**.",
            "The **Genotyping** dialog says what to type, and the rack position column is headed **Pos**.",
        ],
    },
    "1.2.2": {
        "fixed": [
            "The language picked on the sign-in page stays when you sign in, and on a Mac set to Chinese the desktop app shows Chinese.",
        ],
        "changed": [
            "**Settings → Language** changes as soon as you pick a language.",
        ],
    },
    "1.2.1": {
        "new": [
            "**Samples** show the source mouse's **Custom tag** as a column after **Source**; hide it on the **Mice** tab and it goes from Samples too.",
        ],
    },
    "1.2.0": {
        "new": [
            "**Chemicals**: a database for the lab's chemical list, by abbreviation, CAS number and molecular weight. Add it from **Add database**.",
            "**Formulation** in the notebook (type /formulation in a page): pick chemicals, type what you weigh and get the moles, or give equivalents and get the mass to weigh.",
            "**Columns of your own** now in the mouse colony, zebrafish and plasmids too, as in the other databases: **Configure → Your own columns**.",
            "**Custom tag** on every mouse (an ear tag, ear punch or tail tattoo; hide it under **Columns** if you don't use it), and **Card ID** on cages.",
            "Drag the databases in the sidebar into the order your lab works in (admins).",
            "A sample's **Source** is edited in the sheet, and **Set field** sets it on many samples at once.",
        ],
        "changed": [
            "A log pasted into a data sheet (time down the first column) is drawn as a line over time.",
            "A cage's mice show the same transgene columns as the **Mice** tab.",
        ],
    },
    "1.1.0": {
        "new": [
            "**AI assistants**: tell Claude, ChatGPT or Cursor what you did and it proposes the records; they wait "
            "for you on **Proposed changes**. **Help → Connect an AI assistant** sets it up.",
            "**Plasmids**: **Versions** you can restore, **Made from** and a family tree, a **Feature library** "
            "that marks elements on any map, **Assemble a plasmid**, and **Files** for reads and gel photos.",
            "**Glycerol stocks**: a database for the bacteria carrying each plasmid.",
            "The rest of BioManager is in Chinese: the other databases, experiments, the notebook and the messages.",
        ],
        "changed": [
            "**Primers**, **Glycerol stocks** and **Viruses** are tabs at the top of **Plasmids**, not separate "
            "entries in the sidebar.",
        ],
    },
    "1.0.6": {
        "new": [
            "**BioManager in Chinese (中文)**: choose it in **Settings → Language**, or 中文 / English on the sign-in "
            "page. The colony, sheets, calendar, Home and Settings are translated so far.",
        ],
        "fixed": [
            "On a Windows PC set to Chinese, Japanese or Korean, the desktop app starts again.",
        ],
    },
    "1.0.5": {
        "changed": [
            "BioManager's website is now **biomanager.org**: **Help → User guide** and the app's other links go "
            "there. The old address still works.",
        ],
    },
    "1.0.4": {
        "new": [
            "**What's new**: this note, once after each update. **Help → What's new** opens it again.",
        ],
        "changed": [
            "**Litter born** asks for the date of birth (today unless you change it) before recording the litter.",
            "Any shared cage now says **Shared**, not only breeder cages.",
        ],
        "fixed": [
            "In an open cage, the mouse table's header no longer covers the first mouse.",
            "On a Windows 10 PC without Microsoft Edge WebView2, the desktop app offers to download it and opens in the web browser meanwhile, instead of a blank window.",
        ],
    },
    "1.0.3": {
        "new": [
            "**Project groups** (More → Project groups): share cages, stock, databases, to-dos and notebook "
            "pages with the people on your project.",
            "**Who sees it** on calendar events and to-dos: only you, everyone in the lab, or one of your groups.",
            "**Any cage can be shared**, not only breeder cages, and the Cages tab has a chip for each purpose.",
            "**Settings → Devices**: open the lab's server in the desktop app, or share a desktop's lab on the "
            "lab's network.",
        ],
        "changed": [
            "Your own to-dos and events are yours alone, admins included. A shared event is changed only by "
            "whoever added it and admins.",
        ],
        "fixed": [
            "A sample from a mouse number too big for the database no longer stops the samples sheet opening.",
        ],
    },
}
HEADINGS = (("new", "New"), ("changed", "Works differently"), ("fixed", "Fixed"))


def parse(version: str | None) -> tuple[int, ...] | None:
    """(1, 0, 3) for "1.0.3", "v1.0.3", "1.0.3+dev" or "1.0.3-rc.1"; None for
    anything that names no release ("server", "")."""
    match = re.match(r"v?(\d+)\.(\d+)\.(\d+)", (version or "").strip())
    return tuple(int(part) for part in match.groups()) if match else None


def running() -> tuple[int, ...] | None:
    from .feedback import app_version
    return parse(app_version())


def _label(version: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in version)


def due(seen: str | None, now: tuple[int, ...] | None = None) -> list[dict]:
    """The notes someone who last saw `seen` has not seen yet, newest
    first: every version after it up to the running one, or only the running
    one when they have never seen any."""
    now = now if now is not None else running()
    if now is None:
        return []
    last = parse(seen)
    out = []
    for version, note in NOTES.items():
        v = parse(version)
        if v is None or v > now:
            continue
        if (last is None and v == now) or (last is not None and v > last):
            out.append({"version": version, "url": RELEASES_URL.format(version=version), "hero": note.get("hero"),
                        "sections": [(title, note.get(key, [])) for key, title in HEADINGS if note.get(key)]})
    return sorted(out, key=lambda n: parse(n["version"]), reverse=True)


def current_note(now: tuple[int, ...] | None = None) -> list[dict]:
    """The running version's note (for Help → What's new), or the newest one
    before it. A server built from a checkout doesn't know its version
    ("server"): its code is the newest note it carries."""
    now = now if now is not None else running()
    if now is None:
        known = [parse(v) for v in NOTES if parse(v) is not None]
        if not known:
            return []
        now = max(known)
    earlier = [v for v in NOTES if parse(v) is not None and parse(v) <= now]
    if not earlier:
        return []
    newest = max(earlier, key=parse)
    return [n for n in due(None, parse(newest)) if n["version"] == newest]


def version_info() -> dict:
    """What Settings → Software update says: the version, whether it is the desktop
    app, and whether it is a server built from the source code (which
    doesn't know its version, "server", and is updated by hand)."""
    from flask import current_app
    from .server_updates import current
    raw = current()
    now = parse(raw)
    source = now is None or "+dev" in raw
    if now is None:
        known = [parse(v) for v in NOTES if parse(v) is not None]
        now = max(known) if known else None
    number = _label(now) if now else ""
    return {"number": number, "source": source, "desktop": bool(current_app.config.get("LOCAL_SETUP")),
            "notes": RELEASES_URL.format(version=number) if number and not source else ""}


def stamp(user) -> None:
    """Mark the running version as seen by this person (a new account, or
    Got it)."""
    now = running()
    if now is not None and user is not None:
        user.whats_new_seen = _label(now)


def rich(text: str) -> Markup:
    """A note line in the page's language (its Chinese is in
    app/translations/zh/whats_new.json): escaped, with **bold** made bold."""
    from .i18n import translate_value
    return Markup(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", str(escape(translate_value(text)))))


@bp.app_context_processor
def inject():
    if not has_request_context():
        return {}
    user = g.get("user")
    # A new account sees the welcome tour first, and is stamped when it ends.
    notes = due(user.whats_new_seen) if user is not None and user.welcomed_at is not None else []
    return {"whats_new_due": notes, "whats_new_rich": rich,
            "whats_new_current": (lambda: current_note()) if user is not None else (lambda: [])}


@bp.post("/whats-new/seen")
def seen():
    """Got it: this person has read the notes up to the running version."""
    if g.get("user") is None:
        return jsonify({"ok": False}), 401
    with SessionLocal() as s:
        user = s.get(UserAccount, g.user.id)
        stamp(user)
        s.commit()
    return jsonify({"ok": True})
