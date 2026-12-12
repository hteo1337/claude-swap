"""HTTP transport for requests carrying OAuth credentials."""

import urllib.request


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def http_error_302(self, req, fp, code, msg, headers):
        # Let urllib raise HTTPError without parsing the Location header.
        return None

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def urlopen(request: urllib.request.Request, *, timeout: float):
    """Open a credential-bearing request without following redirects."""
    opener = urllib.request.build_opener(_NoRedirect())
    return opener.open(request, timeout=timeout)
