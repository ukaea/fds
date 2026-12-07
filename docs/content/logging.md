# Logging and Auditing

FDS writes a log line when something goes wrong, when someone changes the catalogue, and when
someone sees restricted metadata or downloads data.

This page says what FDS logs, what it never logs, and how to route and configure the output. It
applies to any FDS instance. Whoever runs the instance decides where the lines are kept and for
how long.

## What FDS logs

### Errors

When a request fails, FDS logs the endpoint, the error and a full stack trace. These lines are
for whoever fixes the bug, and nobody needs them once it is fixed.

### Changes

FDS logs every create, update and delete, with who made it, which record it changed and which
fields.

For most fields the line names the field and leaves out its value: changing a description logs
that the description changed, not what it now says. Two kinds of field are logged with their old
and new values:

- the access policy fields, so you can find who opened a record up and when;
- `name`, so you can trace a renamed dataset or collection from a name it no longer has.

FDS logs a change only once it is saved. A change that fails partway and is rolled back logs
nothing.

### Who saw restricted metadata

A restricted record is one whose metadata only people with permission can see. When a request
shows someone a restricted record, FDS names the record on that request's line, in a field that
says how the request showed it:

| Field | The request | For example |
| --- | --- | --- |
| `restricted_read` | fetched the record on its own | `GET /v1/datasets/31` |
| `restricted_listed` | returned the record in a listing or search | `GET /v1/datasets` |
| `restricted_summarised` | counted the record in a property summary | `GET /v1/facilities/mast/experiments/properties` |

FDS does not name public or embargoed records in these fields. Anyone can see their metadata, so
seeing it needs no permission.

When FDS issues credentials to download a dataset's files, it writes a `data.access` line,
whatever the dataset's access level. That includes public datasets, because a download is where
someone reaches the data rather than its description, and embargoed ones, whose metadata anyone
can see but whose files are still protected.

## How people are identified

FDS never logs your name, email address or username.

When you sign in, your identity provider tells FDS who you are. FDS hashes that into a
fixed-length code and logs only the code, as `actor_id`:

```text
actor_id=f7052ccfe8d443e523a549a36784e518c1162be037602208855df13b2a62d4bc
```

The same person always gets the same code, so you can see that one person made a series of
changes, but nobody reading the logs can turn the code back into an identity. A request made
without signing in is logged as `anonymous`.

## What FDS never logs

- Descriptions, titles and scientific metadata values.
- The contents of any data file.
- Passwords, tokens, keys and credentials. FDS replaces any field whose name suggests a secret
  with `[redacted]` before it writes the line, in messages from the libraries it uses as well as
  its own.

## For operators

### One stream

FDS writes everything to standard output, one JSON object per line. There is no second stream,
no error channel and no file. Lines from FDS, from the web server and from the database layer
share one format, so a collector parses one shape.

FDS does not write, rotate or delete log files. Whatever runs FDS captures the output, and you
decide where it goes.

**Lines do not interleave.** Python serialises writes to the stream, so two requests handled at
once cannot mangle each other's lines, even when one of them writes a stack trace several
kilobytes long. Every line is a complete JSON object.

That holds within one process, and FDS ships as one process per container. If you run several
worker processes sharing one output, two things change: the operating system no longer keeps very
long lines whole, and the supervisor process prints a few plain-text lines at startup and
shutdown, before any worker has set up logging:

```text
INFO:     Started parent process [65514]
```

Set your collector to skip a line that is not JSON rather than fail on it, or run one process per
container.

### What a line looks like

Every line has `timestamp`, `level`, `logger` and `event`, then the fields that kind of line
needs. `event` names what happened, and `logger` names the part of FDS, or the library, that
wrote the line.

A change to a record:

```json
{"actor_id": "f7052ccf...2d4bc", "resource_type": "facility", "operation": "update", "id": 1,
 "name": "mast", "changed_fields": ["access_level"], "access_level_before": "restricted",
 "access_level_after": "public", "event": "facility.update", "level": "info",
 "logger": "fds.audit", "timestamp": "2026-09-11T11:07:36.032770Z"}
```

A request, naming the restricted records it showed:

```json
{"method": "GET", "route": "/v1/datasets", "status": 200, "duration_ms": 41.3,
 "db_queries": 3, "db_duration_ms": 12.8, "returned": 12,
 "restricted_listed": {"dataset": [31]}, "actor_id": "f7052ccf...2d4bc",
 "event": "request", "level": "info", "logger": "fds.audit",
 "trace_id": "9360d49cd07c6578aa9e7d3bc5d53a2a", "timestamp": "..."}
```

Each `restricted_` field groups records by type and names them by id: `"dataset": [31]`. An experiment
has no id of its own, so FDS names it by facility and experiment number: `"experiment": ["mast/30420"]`.

A property summary returns no records, so `restricted_summarised` gives a count per type instead:
`"restricted_summarised": {"experiment": 1520}`.

A dataset listing filtered with `experiment_property` picks datasets by their experiments' metadata. Its
`restricted_listed` names the restricted experiments of the datasets it returns, as well as the
datasets.

`duration_ms` is how long FDS took to answer, in milliseconds, from receiving the request until it
handed the last of the response to the web server. `db_queries` is how many database queries the
request ran, and `db_duration_ms` the time they took in total. When `db_duration_ms` is most of
`duration_ms`, the request was waiting on the database; when it is a small part, FDS spent the
time on its own work. Grouping request lines by `route` shows which endpoints are slow, and how
that changes as traffic grows.

A line from the web server, in the same format:

```json
{"event": "Application startup complete.", "level": "info", "logger": "uvicorn.error",
 "timestamp": "..."}
```

### Sending audit lines somewhere separate

You keep audit lines for years and diagnostic lines for weeks, so they usually go to different
places.

**Route on the `logger` field.** Every audit line, and no other line, has:

```text
"logger": "fds.audit"
```

Every other line names the component that wrote it, such as `fds.api.exception_handlers` or
`uvicorn.error`. So one comparison splits them:

| Destination | Condition |
| --- | --- |
| Audit store, kept for years | `logger == "fds.audit"` |
| Diagnostics, kept for weeks | everything else |

To read them by hand on one machine:

```bash
docker logs fds | jq -c 'select(.logger == "fds.audit")'      # the audit trail
docker logs fds | jq -c 'select(.logger != "fds.audit")'      # everything else
```

In a deployment, give your log collector the same condition. For example, with Vector:

```yaml
transforms:
  parsed:
    type: remap
    inputs: ["fds"]
    source: '. = parse_json!(.message)'
  split:
    type: route
    inputs: ["parsed"]
    route:
      audit: '.logger == "fds.audit"'

sinks:
  audit_store:                 # long retention, restricted access
    type: console
    inputs: ["split.audit"]
    encoding: { codec: json }
  diagnostics:                 # short retention
    type: console
    inputs: ["split._unmatched"]
    encoding: { codec: json }
```

Replace the two `console` sinks with the real destinations. Fluent Bit, Logstash, Alloy and cloud
providers' log filters take the same rule.

Send audit lines somewhere the people they record cannot edit, or the trail proves nothing. The
lines identify individuals, if only by a code, so how long you keep them is a privacy decision:
make it on purpose rather than leave your collector's default.

### Settings

| Setting | Effect |
| --- | --- |
| `FDS_LOG_FORMAT` | `json` for machines, `console` for a readable local terminal. Defaults from `FDS_ENVIRONMENT`. |
| `FDS_LOG_LEVEL` | Lowest level to log. Defaults to `INFO`. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Where to send traces. If unset, FDS exports no traces; everything else works. |

Every line from one request has the same `trace_id`, so you can follow one request through
everything FDS did to answer it.

The repository's compose stack has an optional overlay that runs a trace collector and Grafana, as
an example. It turns on trace export and JSON output. It does not collect logs: FDS writes them to
standard output, and whatever gathers container output in your deployment collects them.

```bash
docker compose -f compose.yaml -f dev/compose.observability.yaml up -d
```
