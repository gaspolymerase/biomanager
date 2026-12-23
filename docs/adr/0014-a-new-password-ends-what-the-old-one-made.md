# A new password ends what the old one made

Changing or resetting a password ended the account's browser sessions
(`security.session_stamp`), and the pages said "Any other signed-in
sessions have been signed out". But with the password, or a session for a
moment, someone can also join a phone or desktop app (a device token),
make an API token, connect an AI assistant, or make a lab-copy key. None
of those was tied to the password, so the documented remedy for a stolen
password left them working; an admin's device token even hands out the
lab key. Disabling an account cut them off only while it stayed disabled.

What was decided:

- **An admin's reset and disabling end them all** (`security.end_app_access`):
  app devices, API tokens (an assistant connection's access token is one,
  and its refresh stops with it) and lab-copy keys. Enabling an account
  again brings none of them back.
- **Changing your own password ends them too, unless you untick the box**
  (**Sign out my apps, API tokens and AI assistant connections too**,
  ticked by default). A token an instrument or a script uses would
  otherwise stop on every routine change; the person changing their own
  password knows whether it was stolen.
- Browsers are not on that list: their sessions already end with the
  password's stamp, and the browser the person is using stays signed in.

## Consequences

- After a reset, the person joins their phone and desktop apps again, and
  makes new API tokens. The messages after a change or a reset say so.
