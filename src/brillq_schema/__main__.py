"""`python -m brillq_schema` runs the same command line tool as `brillq-schema`."""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
