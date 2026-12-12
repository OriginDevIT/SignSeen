## What changed

<!-- State the change and the issue it resolves. One pull request per issue. -->

Fixes #

## How verified

<!-- Tests run, manual checks, evidence. -->

## Checklist

- [ ] One issue per pull request; `Fixes #N` references an issue this change fully resolves
- [ ] New behavior has tests; a bug fix has a test that fails without the fix
- [ ] Wire-format changes (request or response fields) are asserted at the wire level in the client test
- [ ] Backend tests pass (`python -m pytest` in `backend/`)
- [ ] Frontend tests and build pass (`npm test`, `npm run build` in `frontend/`)
- [ ] Documentation updated where behavior or settings changed
