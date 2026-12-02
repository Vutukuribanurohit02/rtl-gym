# prio_enc

Combinational 8-input priority encoder.

| Port | Dir | Width | Meaning |
|---|---|---|---|
| `en` | in | 1 | enable; when 0, `idx = 0` and `valid = 0` |
| `req` | in | 8 | request bits |
| `idx` | out | 3 | index of the **highest** set bit of `req` (0 when none) |
| `valid` | out | 1 | 1 when `en` and at least one `req` bit is set |
