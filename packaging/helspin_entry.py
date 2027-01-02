"""Entry script for the frozen (PyInstaller) app.

helspin/__main__.py cannot be the entry script itself: PyInstaller runs the
entry script as a top-level ``__main__`` module, outside its package, so its
relative imports (``from . import __version__``) fail and the bundled app
died on launch with "attempted relative import with no known parent
package". Importing it as ``helspin.__main__`` keeps it inside the package.

It also tells OpenSSL where the system keeps its certificates. The Python in the
bundle looks where they were on the machine that built it, so on another Mac or
Linux every download (the ARTINA and DEEP Picker models) would be refused.
Windows asks its own certificate store.
"""

import os
import ssl
import sys

CERTIFICATES = (
    "/etc/ssl/cert.pem",                   # macOS, Alpine, newer Red Hat
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch
    "/etc/pki/tls/certs/ca-bundle.crt",    # Fedora, RHEL, Rocky, AlmaLinux
    "/etc/ssl/ca-bundle.pem",              # openSUSE
)


def find_certificates(places=CERTIFICATES) -> None:
    """Set SSL_CERT_FILE, unless the user did or Python finds a file by itself."""
    if sys.platform == "win32" or os.environ.get("SSL_CERT_FILE"):
        return
    if ssl.get_default_verify_paths().cafile is None:
        found = next((p for p in places if os.path.isfile(p)), None)
        if found:
            os.environ["SSL_CERT_FILE"] = found


if __name__ == "__main__":
    find_certificates()
    from helspin.__main__ import main

    sys.exit(main())
