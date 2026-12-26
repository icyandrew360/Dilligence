"""Compatibility CLI entrypoint forwarding to sw.cli.security_master."""

import sys

from sw.cli.security_master import main

if __name__ == "__main__":
    sys.exit(main())
