# Calendar subscriptions read calendars on the internet, nothing else

A calendar subscription (**Connected calendars**, `app/calendar_feeds.py`)
is an address the server fetches for whoever added it, and anyone signed
in may add one, a guest pass included. It was passed to `urlopen` as typed,
so it could name a file on the server (`file:///proc/self/environ`), an FTP
address, or a service inside the lab's network or on the server itself; and
the error the person was shown quoted what had been read.

What was decided:

- **Only `http` and `https`** (`webcal://` is kept as `https://`), checked
  when a subscription is saved and again each time it is fetched, so one
  saved before the check is not read. The fetch has no file, FTP or data
  handler at all.
- **Only addresses on the public internet.** Loopback, private, link-local
  (cloud metadata), shared (100.64/10, Tailscale), multicast and reserved
  addresses are refused, checked on the address actually connected to, so
  a redirect or a name that resolves differently the second time can't get
  in. Through a proxy the server's admin set, the calendar's own name is
  checked instead.
- **No setting lets a lab subscribe to a calendar on its own network.**
  Nobody asked for one, and the server already shows the lab's own
  calendar; a lab that needs it can publish that calendar where the
  server reaches it from the internet.
- **At most 10 MB, within a minute**, and the person is told what went
  wrong in a sentence of their own language; the server's error text goes
  to the log only.

## Consequences

- A lab whose calendar server is only on its own network can't subscribe
  to it from BioManager.
- A subscription that was a file or an inside address keeps its row but
  reads nothing, and the events it had cached are dropped.
