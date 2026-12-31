> Work complete — PR ready to merge.

# Issues: feature/serve-next-collection-as-json

## Serve the next collection as JSON from the last read

**GitHub issue**: #346

**Blocked by**: None

**User stories**: 1, 2, 3, 4, 5, 6, 8, 9, 10, 11

### What to build

The bin reminder answers `GET /collections.json` with the next collection's date and Services, worked out when asked from what the last Reminder run read. A latest-collections module wraps the Scraper and remembers its last successful read; an endpoint module serves it over HTTP on a daemon thread. The start-up steps move out of `main` into a function that starts the endpoint, then schedules the Reminder runs. The container exposes port 8080, published as 8090 on the host, and the README and glossary describe the endpoint.

### Acceptance criteria

- [x] Given a read with several Services on the next date and one later, when the endpoint is asked, then it answers 200 with `fetched_at`, the date and all of that date's Services in the page's order, and no other fields.
- [x] Given a read with a collection dated today and one dated yesterday, when the endpoint is asked, then today's is the next collection.
- [x] Given a read with collections on two dates, when the clock passes the first date and the endpoint is asked again, then it answers with the second date without a new read.
- [x] Given a read with no collection dated today or later, when the endpoint is asked, then `next` is null.
- [x] Given the page has not been read, when the endpoint is asked, then it answers 503.
- [x] Given a running endpoint, when any other path is asked for, then it answers 404.
- [x] Given a good read followed by a failed one, when the endpoint is asked, then it answers with the earlier collections and `fetched_at`.
- [x] Given a scheduled Reminder run, when it reads the page, then the endpoint answers with what it read.
- [x] Given the port is already in use, when the bin reminder starts, then the error is logged and the Reminder runs are still scheduled.
- [x] Given the container is started from the compose file, when the host's port 8090 is asked, then the endpoint in the container answers.

The container criterion was checked on the Pi after deployment on 2026-12-22, using the `pi-desktop` repo's compose file: port 8090 answered 200.

---

## Read the page once at start-up

**GitHub issue**: #347

**Blocked by**: #346

**User stories**: 7, 9

### What to build

After the endpoint is started and the Reminder runs are scheduled, start-up reads the page once on the main thread, so a restart does not leave the dashboard without an answer until the evening. A failed read is logged and never stops the bin reminder.

### Acceptance criteria

- [x] Given the page can be read, when the bin reminder has started and no Reminder run has happened, then the endpoint answers 200 with the next collection.
- [x] Given the bin reminder is starting, when the page is read, then the Reminder runs are already scheduled.
- [x] Given the page cannot be read, when the bin reminder starts, then the error is logged and the Reminder runs are still scheduled.
- [x] Given a collection is due tomorrow, when the bin reminder reads the page at start-up, then nothing is sent.

---

## Make a config change wait for a read or Reminder run in progress

**GitHub issue**: #348

**Blocked by**: #347

**User stories**: 9, 12

### What to build

A config change replaces the process from the poller's thread, which abandons a running Firefox and loses the Reminder being prepared. The poller and the main thread share a lock, so the restart waits until the start-up read or Reminder run has finished, including any Reminder that fell due during the start-up read.

### Acceptance criteria

- [x] Given a Reminder run in progress, when the config file changes, then the process is replaced only after the Reminder has been sent.
- [x] Given the start-up read in progress and a Reminder falling due during it, when the config file changes, then the process is replaced only after the read has finished and that Reminder has been sent.
- [x] Given nothing is running, when the config file changes, then the process is replaced straight away.

---
