# Notes on a red `verify`

## `approvals`

This part is red while a changed picture of the website has no approval or closed comment from the owner for exactly
these two pictures, before and after. It names the screens. It can also turn red without a change on the branch, when a
rebase brings new pictures from `main`.

- **Don't fix it in the code.** Nothing is broken. Don't change or restore a picture to get rid of it.
- **Don't write an approval.** Nothing in `docs/reviews/screens/` is edited by hand. Only the owner approves.
- Fix the other red parts and commit the fixes. Then end with `needs_user`. The question names every screen that
  the part lists, and says that they need `/review-screens`.
- The session that gets this answer runs `/review-screens` with the owner, and then `verify` again.

If it says instead that a file can't be read or that `git` failed, nobody has to review anything. That is fixed like any
other red part.
