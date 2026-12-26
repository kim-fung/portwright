import sys

if sys.version_info < (3, 11):
    sys.exit("Portwright needs Python 3.11 or newer. This is Python %d.%d." % sys.version_info[:2])

from .cli import main

raise SystemExit(main())
