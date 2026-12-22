# Next collection as JSON

## Problem Statement

The dashboard in the pi-trmnl repo is going to show the next bin collection in its header. The bin reminder already
reads that from the WasteWorks page every evening, but only uses it to send Reminders, so nothing else can ask for it.
A second scraper in pi-trmnl would duplicate this one and would need its own Firefox.

## Solution

The bin reminder answers `GET /collections.json` with the date of the next collection and the Services collected that
day. It answers from what it last read, so a request never opens the WasteWorks page. It reads the page once when it
starts, so a restart does not leave the dashboard without an answer until the evening. Reminders and Renewal notices
work as they do now, whatever happens to the endpoint.

## User Stories

1. As the dashboard, I want to fetch the next collection's date and Services as JSON, so that I can show them.
2. As the dashboard, I want every Service collected on that date in one answer, so that no bin is missed.
3. As the dashboard, I want today's collection to count as the next one until midnight, so that it is still shown on
   the morning the bins are emptied.
4. As the dashboard, I want the next collection worked out when I ask, so that a date that has passed is never
   returned as the next one.
5. As the dashboard, I want to know when the page was last read, so that an old answer can be recognised.
6. As the dashboard, I want an error status rather than an empty answer when the page has not been read yet, so that I
   keep the last good answer I have.
7. As the resident, I want the page read when the bin reminder starts, so that an update or a config change does not
   leave the dashboard without bin day until the evening.
8. As the resident, I want a failed read to leave the previous answer in place, so that one bad evening does not blank
   the dashboard.
9. As the resident, I want Reminders to be sent even if the endpoint cannot start or the read at start-up fails, so
   that the dashboard can never cost me a Reminder.
10. As the resident, I want the answer to hold only dates and Service names, so that nothing on my home network can
    learn my address or my WasteWorks link from it.
11. As the operator, I want the endpoint on a fixed port on the Pi, so that the dashboard has a stable URL.
12. As the operator, I want a config change to wait for a read or a Reminder run in progress, so that it neither
    leaves a copy of Firefox running nor costs me that evening's Reminder.

## Implementation Decisions

### The contract

`GET /collections.json` answers 200 with `Content-Type: application/json`:

```json
{
  "fetched_at": "2026-12-16T18:00:43+00:00",
  "next": {
    "date": "2026-12-17",
    "bins": ["Mixed Recycling (Cans, Plastics & Glass)", "Food Waste"]
  }
}
```

- **`fetched_at`** is when the page was last read successfully, as ISO 8601 with a UTC offset.
- **`next.date`** is the earliest collection date that is today or later, in the configured timezone.
- **`next.bins`** holds every Service collected on that date, in the page's order and with the page's own names.
  Shortening them is the dashboard's job.
- **`next.bins` can be incomplete** between a collection day passing and the next successful read. The page shows one date
  for each Service, so a Service whose date has passed is left out until its new date is read, even if it is collected
  on `next.date` too. This is accepted: the page is not read more often, and `fetched_at` lets a client recognise it.
- **`next` is null** when the page was read but holds no collection dated today or later.

| Request | Answer |
| --- | --- |
| `GET /collections.json`, page read at least once | 200 and the JSON above |
| `GET /collections.json`, page not read since the process started | 503 |
| `GET` of any other path | 404 |

There is no login. The endpoint is read-only, and the answer holds no address, URL or subscription detail.

### Modules

- **A new latest-collections module** wraps a `CollectionSource` and is one itself. It passes both calls through. After
  each successful `get_upcoming_collections` it keeps the collections and the time the read finished. An exception
  passes through and leaves what it holds unchanged. It also works out the next collection for a given moment. What it
  keeps is one immutable value replaced in a single assignment, because requests are answered on other threads.
- **A new endpoint module** serves the contract from the latest collections and the clock, using the standard
  library's threaded HTTP server on a daemon thread. No dependency is added. Connections have a timeout, so a stalled
  client cannot hold a thread for ever. Its request log goes to the application logger at debug level, not to stderr.
- **The reminder module** is given the wrapped source in place of the scraper, so every Reminder run refreshes the
  answer and `run_reminder` does not change.
- **The main module** wires these together in this order:
  1. Start the endpoint. If the port cannot be opened, log the error and carry on without it.
  2. Schedule the Reminder runs, as now.
  3. Read the page once. If that fails, log the error and carry on; the next Reminder run tries again.
  4. Enter the scheduler loop, as now.

The runs are scheduled before the read at start-up because the scheduler works out the next run from the moment it is
asked. Reading first could cross the reminder time and skip that evening's Reminder. A run that falls due during the
read is sent late, not skipped.

The read at start-up runs on the main thread, so two reads never overlap. It sends no messages. At
worst, with three attempts of about eight minutes each (two to load the page, five to wait for it to render, and the
browser's own start and stop), it holds the scheduler up for about 25 minutes.

### Restarts

The config poller replaces the process from its own thread, so today a config change during a read abandons that
Firefox and loses the Reminder. The poller and the main thread now share one lock:

- The main thread holds it for each pass over the due runs, and for the whole of start-up. Start-up ends by sending any
  Reminder that fell due during the read, before the lock is released.
- The poller takes it before replacing the process. When nothing is running, a config change applies at once, as now.
- The lock covers the whole run and not only the read. Otherwise the restart would come as soon as the read ended, just
  before the Reminder was sent.
- The cost is that a config change waits for the run: normally under a minute, and at worst about 25 minutes for each
  read of the page in it.
- Every wait inside a run therefore needs a limit, or a config change could never apply. The SMTP connection had none, so
  it gains a 60-second timeout. A server that accepts the email but ends the session badly counts as sent, so the retry does
  not send it twice.

A config change replaces the process in place. Python closes the listening socket when that happens, so the new
process can open the same port. What was read is not saved to disk: the endpoint answers 503 until a read
succeeds: normally the one at start-up, in under a minute, but if that fails, the next successful Reminder run.

### Container and deployment

- The server listens on port 8080 inside the container, as a named constant. The Dockerfile exposes it.
- `docker-compose.yml` publishes it as port 8090 on the host. The port is not a setting in `config.yml`.
- The stack that runs on the Pi is defined by a compose file in a different repo, `pi-desktop`. It needs the same
  `ports` entry, and the container recreated with `docker compose up -d`. Watchtower updates the image but does not
  add a port.
- The dashboard is in another Docker stack on the same Pi and uses the published port. Joining the two stacks' networks
  was rejected: the bin reminder could then fail to start when the dashboard's network is missing.

### Documentation

- The README describes the endpoint, its answers and its port, and says that anyone on the home network can read it.
- `.agent-docs/context.md` gains **Next collection** (the earliest date, today or later, with a Waste Collection, and
  the Services collected then) and **Collections endpoint**.

## Testing Decisions

Tests check what a client receives and what is sent, not how the answer is stored. They use no Firefox and make no
calls outside the machine.

- **The endpoint, over real HTTP.** The server is started on a spare local port with a fake scraper and a fixed clock,
  and asked with a real request:
  - several Services on the next date, with a later one left out, and in the page's order
  - a collection today is still next; one yesterday is not
  - the clock moving past a date changes the answer with no new read
  - no collection today or later gives a null `next`
  - 503 before the first read, and 404 for another path
  - a failed read after a good one leaves the earlier answer and its `fetched_at`
  - a Reminder run updates the answer
  - the body holds only the contract's fields
- **Start-up and the schedule**, extending the reminder schedule tests:
  - the runs are scheduled before the page is read
  - a failed read at start-up, or a port already in use, is logged and the runs are still scheduled
  - the read at start-up sends nothing
- **Restarts**, extending the config poller test, with the process replacement patched:
  - a config change during a Reminder run, or during start-up, restarts only once it has finished and sent
  - a config change with nothing running restarts at once
- **Prior art:** `FakeScraper`, `FailingScraper`, `RecordingChannel` and `a_collection` in the test support module, and
  the fixed clocks in the reminder run tests.

After deployment, one manual check from the dashboard's container confirms that it can fetch the URL.

The start-up steps need to be callable from a test, so they move out of `main` into a function that takes the
scheduler, source, channels, settings, clock, port and restart lock.

## Out of Scope

- The dashboard's side: fetching, shortening the names and showing them in the header (pi-trmnl issue 77).
- Collections after the next one, and the Garden Waste subscription, in the answer.
- Reading the page more often than the Reminder runs do, or on request.
- Keeping the last read across a restart.
- A health check for the container.
- HTTPS or a login.

## Further Notes

- **How fresh it is.** The page is read once an evening and at start-up. A change the council makes, such as a Christmas
  date, shows after the next read.
- **What the page shows on a collection day is not known.** If it still shows that day at the evening read, `next.bins` can
  be incomplete from midnight until the next evening's read. If so, a read just after midnight would fix it, as a separate
  change.
- **For pi-trmnl issue 77:**
  - `bins` can leave out a Service after a collection day, until the next read. When `fetched_at` is not later than the
    last collection date, the dashboard should not treat the list as complete.
  - The contract there does not mention the null `next` or the 503. The dashboard should treat 503 as a failed fetch and
    keep its last good answer.
  - The page's name is "Mixed Recycling (Cans, Plastics & Glass)", not "Mixed Recycling", so the table that shortens the
    names has to match the longer one.
  - pi-trmnl's ADR 0005 describes the bin reminder as running on a second Pi. Both run on pi-desktop, and pi-media is its
    disk. Its decision to use HTTP still holds, because the stacks stay independent.
- `bins` is the contract's field name. In this repo's own language these are Services.
