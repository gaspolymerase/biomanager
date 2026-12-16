# An experiment is in one folder of a project

Labs asked to keep their data by project and by aim. A project
(`project_folders` with no parent, revision 0058) holds folders the lab
names as it likes, and folders hold folders: the app has no "aim" of its
own, because one lab's aims are another's pilots, figures or reviewer
requests, and a fixed second level would not fit either. Each experiment
is in exactly one of them, or in none (`experiments.folder_id`), and
everything else follows the experiment (its animals, readings, notebook
pages, analyses) rather than being filed again. An order can be filed in
one too (`inventory_items.folder_id`), so a folder can say what its work
cost. The lab's maintainer chose one folder per experiment over tags or a
main aim plus others, so a folder's totals never count an experiment
twice and moving one is one change.

## Consequences

- Projects are the lab's, as the protocol library's folders are: anyone
  but a guest makes one, and only its maker, its project's maker or an
  admin renames, moves or deletes it. Who may see a record is still its
  sharing (a project group is people, not a project).
- No foreign keys: deleting a folder moves its folders and experiments up
  into the one it was in, and deleting a project leaves its experiments
  and orders in no project, in one audit batch that Undo takes back.
- A folder's totals are counted when its page is drawn, from the
  experiments below it; nothing is stored twice.
- BioAnalyst places an analysis of a BioManager experiment where BioManager
  keeps it, in its sidebar's index only; its files stay where they were
  fetched, so moving an experiment never moves a run's data.
