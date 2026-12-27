# A box belongs to one database and is lent to others

A lab keeps reagents, chemicals and antibodies in the same physical
freezer box, but every inventory box belonged to one database
(`inventory_racks.module_id_fk`), so each database needed a box of its own
for the same box (issue #267). Making boxes lab-wide would remove each
database's own list of boxes and change who may edit a box.

A box still belongs to the database it was made in, which alone edits,
shares and deletes it. Its **Also holds** names the other databases whose
entries may go in it too, kept as a JSON list of their ids in a new column,
`inventory_racks.also_holds` (revision 0065), rather than a table, so it
travels with the box through backups, lab copies and undo as any other
column does. Every placement path asks `inventory_service.may_hold`, and
every list of a database's boxes comes from `racks_for`.

A box's grid shows every entry in it. One of a database the viewer can't
see is drawn as a taken cell with nothing about it, so sharing a box shares
no records.

## Consequences

- Nothing existing moves: a box with an empty `also_holds` behaves as before.
- A database is taken off a box only once its entries are out of it, and
  deleting the box's own database unplaces the others' entries first.
- The admin's list of boxes still files each box under its own database;
  lent boxes are added only where an entry is placed or found.
