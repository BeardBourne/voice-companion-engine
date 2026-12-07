I found two problems in [`api/handlers.go`](api/handlers.go).

First, `HandleUpload` reads the whole body into memory, so a 2 GB upload uses 2 GB of RAM. Second, the error on line 88 is logged but not returned: the client gets a `200 OK` with an empty body.

Compare `err != nil` before using `resp`. See https://pkg.go.dev/net/http#MaxBytesReader for the size limit.
