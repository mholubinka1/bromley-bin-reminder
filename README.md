# bromley-bin-reminder

This application checks the [Bromley Council waste website](https://recyclingservices.bromley.gov.uk/waste) on a daily basis and provides automatic notification of upcoming collections for the five types of regular, council-collected waste:

- Mixed Recycling (Cans, Plastics & Glass)
- Paper & Cardboard
- Non-Recyclable Refuse
- Food Waste
- Garden Waste

Note: Garden Waste is an [optional paid service](https://www.bromley.gov.uk/household-waste-recycling/green-garden-waste/2).

## Garden Waste Renewal Notice

If the page shows a Garden Waste subscription, the Sunday run also sends a renewal notice, by e-mail and (if configured) ntfy, even in a week with no collections:

- from 30 days before the renewal date, a notice that the subscription is due for renewal, with the date and the price shown on the page. If the page says the subscription renews automatically by direct debit, the notice says so;
- while the subscription is overdue (the council keeps showing it for about four weeks after the renewal date), an overdue notice asking you to check it has been renewed and paid.

No notice is sent for a household without Garden Waste, or while the page shows a cancellation or a pending subscription. If the renewal date cannot be read from the page, a warning is written to the log instead.

## Next Collection as JSON

`GET /collections.json` returns the next collection date and every Service collected that day, for example for a dashboard. With the provided `docker-compose.yml` it is served on port 8090 of the host (port 8080 in the container), at `http://<host>:8090/collections.json`:

```json
{
  "fetched_at": "2026-12-16T18:00:43+00:00",
  "next": {
    "date": "2026-12-17",
    "bins": ["Mixed Recycling (Cans, Plastics & Glass)", "Food Waste"]
  }
}
```

- `fetched_at` is when the WasteWorks page was last read successfully.
- `next.date` is the earliest collection date that is today or later, in the configured timezone.
- `next.bins` holds the Services collected on that date, named as on the page.
- `next.bins` can be incomplete after a collection day, until the page is next read: the page shows only one date for each Service, so a Service whose date has passed is left out until its new date is read. Compare `fetched_at` with the last collection date to recognise this.
- `next` is `null` if the page was read but shows no collection today or later.

The endpoint answers 503 if the page has not been read successfully since the application started, and 404 for any other path. A request never reads the page: the application reads it when it starts and on each scheduled reminder run, and answers from the last successful read, so the answer can be up to a day old, or older if reads have been failing. A failed read leaves the previous answer in place. After a restart the endpoint answers 503 until a read succeeds: normally the one at start-up, in under a minute, but if that fails, the next successful reminder run.

There is no login: anyone on your home network can read the answer. It holds no address or WasteWorks link.

## Application Setup

### Configuration Changes

Saving the config file restarts the application, so that the change applies. If a page read or a reminder run is in progress, the restart waits for it to finish: normally under a minute, but about 25 minutes or more if the WasteWorks page is not responding.

### Logging

Logs are written to stdout and to a rotating file, `bin-reminder.log` (5 MB per file, 5 backups), in the directory named by the `LOG_DIR` environment variable (default `/logs`). Mount a host directory there to keep the logs, for example `/mnt/media/pi-media/containers/bin-reminder/log:/logs` in `docker-compose.yml`. The directory must be writable by the container user (`sel_user`); if the log file cannot be opened, the app logs to stdout only and prints a warning to stderr.

## E-Mail Setup

## ntfy Setup

Push notifications through [ntfy](https://ntfy.sh) are optional. Add an `ntfy` block to the config file (see `config/config.yml.template`) with a `topic` and, if you self-host, a `server` (defaults to `https://ntfy.sh`). ntfy.sh limits topic names to 64 characters, and anyone who knows a public topic name can read it, so choose something unguessable. Do not put credentials in the server URL, as it can appear in logs.

Each bin gets its own notification, with an emoji for the bin type. The reminder the night before is sent as high priority, and the weekly reminder as default priority. E-mail reminders are unaffected and are sent as before.
